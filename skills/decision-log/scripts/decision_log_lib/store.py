"""Where the log is, and reading and writing it.

Satisfies R-FLEET-074 (the file is `--file`, `DECISION_LOG_FILE`, `{root}/_data/decisions.yaml` under the work
root, or the per-user log under `XDG_DATA_HOME`), R-FLEET-094 to R-FLEET-096 (a hand-edited file is repaired
on a change, copied first, and only viewed repaired on a read), R-FMT-024 and R-FMT-025 (the header and schema
are checked on every load and before every write), R-COMPAT-001 to R-COMPAT-005 (an old file is refused by its
header and never written), R-FMT-022 (`meta.updated` is rewritten on every write), R-STATE-026 (state is read
from the file), R-FLEET-020 (one writer at a time, under the file's lock).

The work root is found here with the default root folder name `agents`. The shared `fleet_config` module
(`--config`, `AGENT_FLEET_CONFIG`, discovery, the configured root) replaces `_work_root` when it lands; this
function is the one seam.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path

from agent_fleet_lib import envelope, file_check, schema_lite, yaml_subset
from agent_fleet_lib.errors import FleetError, remedy
from agent_fleet_lib.fileio import read_text
from agent_fleet_lib.locked_file import locked
from agent_fleet_lib.records import note

from . import checks, repair
from .cards import ordered
from .fixes import refuse
from .session import Session

KIND = "agent-fleet-decision-log"
SCHEMA = schema_lite.load_schema(Path(__file__).resolve().parents[2] / "assets" / "decision-log-schema.yaml")
ROOT_NAME = "agents"
DATA_FOLDER = "_data"
FILE_NAME = "decisions.yaml"
PER_USER_LOG_ID = "quartermaster"
_LOG_ID = re.compile(r"[a-z0-9][a-z0-9._-]*")


@dataclass(frozen=True)
class Location:
    """The log's path, and how it was found: the work root it sits in, or None for a named or per-user file."""

    path: Path
    work_root: Path | None = None
    per_user: bool = False


def _work_root(environ: Mapping[str, str], cwd: Path) -> Path | None:
    named = environ.get("AGENT_WORK_ROOT")
    if named:
        if not (Path(named) / ROOT_NAME).is_dir():
            raise FleetError("no_work_root", f"AGENT_WORK_ROOT {named} holds no {ROOT_NAME}/ folder",
                             subject=named)
        return Path(named)
    return next((folder for folder in (cwd, *cwd.parents) if (folder / ROOT_NAME).is_dir()), None)


def locate(file: str | None, environ: Mapping[str, str], cwd: Path, strict: bool) -> Location:
    """Return where the log is: `--file`, `DECISION_LOG_FILE`, the fleet's log, or the per-user log.

    `strict` (`--fleet` or `DECISION_LOG_FLEET`) refuses the per-user log when no work root is found.
    """
    named = file or environ.get("DECISION_LOG_FILE")
    if named:
        return Location(Path(named))
    root = _work_root(environ, cwd)
    if root is not None:
        return Location(root / ROOT_NAME / DATA_FOLDER / FILE_NAME, root)
    if strict or environ.get("DECISION_LOG_FLEET"):
        raise FleetError("no_work_root", "no work root was found, so no fleet log applies", subject=str(cwd),
                         remedies=[remedy("name the file", ["--file", "PATH"])])
    base = environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    return Location(Path(base) / "decision-log" / FILE_NAME, per_user=True)


def derive_log_id(location: Location, environ: Mapping[str, str]) -> str:
    """Return the identifier a new log takes: the per-user name, the fleet name, or the folder's name, cleaned."""
    if location.per_user:
        return PER_USER_LOG_ID
    source = environ.get("FLEET_MONITOR_FLEET") or (location.work_root or location.path.resolve().parent).name
    cleaned = re.sub(r"[^a-z0-9._-]+", "-", source.lower()).strip("-._")
    if not cleaned:
        raise refuse(f"no log id can be made from {source!r}", source, [remedy("give the id", ["--log-id", "ID"])])
    return cleaned


def check_log_id(value: str) -> str:
    """Return a log identifier when it is lowercase letters, digits, `.`, `_`, `-` starting with a letter or digit."""
    if not _LOG_ID.fullmatch(value):
        raise refuse(f"--log-id {value!r} must be lowercase letters, digits, '.', '_', and '-', starting with a "
                     "letter or digit", value)
    return value


def parse(text: str, path: Path) -> tuple[dict, list[str]]:
    """Return the checked body of a log's text and what was repaired; refuse an old file, or a body left invalid."""
    file_check.check_text(text, path, KIND)
    try:
        data = yaml_subset.loads(text)
    except yaml_subset.YamlError as error:
        raise FleetError("yaml_invalid", f"{path}: {error}", subject=str(path), line=error.line) from error
    body, repairs = repair.repair({key: value for key, value in data.items() if key not in ("schema", "kind")})
    schema_lite.validate(SCHEMA, body, str(path), "file_invalid")
    checks.validate(body, str(path), "file_invalid")
    return body, repairs


def _read(path: Path) -> str:
    try:
        return read_text(path)
    except FleetError as error:
        if error.code == "file_missing":
            error.remedies.append(remedy("create the log", ["decision_log.py", "init", "--file", str(path)]))
        raise


def view(session: Session) -> dict:
    """Return the log as it would be after repair, leaving the file alone (a read never rewrites its input)."""
    body, _ = parse(_read(session.path), session.path)
    session.log_id = body["meta"]["id"]
    return body


def _write(session: Session, body: dict) -> None:
    body["meta"]["updated"] = session.stamp()
    body["cards"] = [ordered(card) for card in body["cards"]]
    checks.validate(body, str(session.path))
    envelope.save(session.path, SCHEMA, body)


def mutate(session: Session, change: Callable[[dict], None]) -> dict:
    """Read the log under its lock, repair it, apply `change`, validate, and write it; return the new body.

    A repair makes a copy of the original first and is noted. A failed check writes nothing.
    """
    with locked(session.path):
        text = _read(session.path)
        body, repairs = parse(text, session.path)
        session.log_id = body["meta"]["id"]
        change(body)
        if repairs:
            copy = repair.save_copy(text, session.path.name, session.now())
            session.notes.extend(note("repaired", file=str(session.path), new=what) for what in repairs)
            session.notes.append(note("created", file=str(copy)))
        _write(session, body)
    return body


def create(session: Session, log_id: str, title: str | None) -> dict:
    """Create the log with its parent folders; refuse when it exists, checked under the lock."""
    session.path.parent.mkdir(parents=True, exist_ok=True)
    with locked(session.path):
        if session.path.exists():
            raise FleetError("file_exists", f"{session.path} already exists", subject=str(session.path))
        stamp = session.stamp()
        meta = {"id": log_id, **({"title": title} if title else {}), "created": stamp, "updated": stamp,
                "last_ruling": 0}
        body = {"meta": meta, "cards": []}
        session.log_id = log_id
        _write(session, body)
    return body
