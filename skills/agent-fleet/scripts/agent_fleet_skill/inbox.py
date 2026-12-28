"""An agent's inbox on disk: its paths, the message file format, and the items in it.

Satisfies R-MAIL-003 (missing agent folder, inbox, `read/`, and `.gitignore` are created in that order, each with a
`created` note, or a `would_create` note on a dry run), R-MAIL-004 (only an `agents` map key has an inbox; a lane is
not an address), R-MAIL-002 (a name matches a key without regard to case), R-MAIL-005 and R-FMT-010 to R-FMT-013
(a message file is front matter and a body, its id is the file stem, and it is never changed after it is written;
its read state is the folder that holds it), OQ-11 (every inbox file has the kind `agent-fleet-message` and a
`message_kind` of `message`, `wake`, or `alert`), OQ-17e (the id is the compact local time, the sender's name, and
the slug of the title, with `-2`, `-3` after a clash).

The paths come from the shared fleet configuration reader (`fleet_config.FleetConfig.resolve_path`); this module has
no path code of its own beyond the checks that every path it creates stays inside the work root.
"""

from __future__ import annotations

import contextlib
import os
import re
import secrets
from collections.abc import Container, Iterator
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from agent_fleet_lib import file_check, time_forms, yaml_subset
from agent_fleet_lib.errors import FleetError
from agent_fleet_lib.fileio import read_text
from agent_fleet_lib.fleet_config import FleetConfig
from agent_fleet_lib.input_repair import MAX_CANDIDATES
from agent_fleet_lib.locked_file import locked
from agent_fleet_lib.records import note
from agent_fleet_lib.schema_lite import check, schema_for

KIND = "agent-fleet-message"
MESSAGE_KINDS = ("message", "wake", "alert")
READ_FOLDER = "read"
IGNORE_FILE = ".gitignore"
LOCK_NAME = ".mail"
SLUG_LIMIT = 40
_STR = {"type": "string"}
SCHEMA = schema_for(KIND, {
    "properties": {
        "message_kind": {"enum": list(MESSAGE_KINDS)}, "id": _STR, "from": {**_STR, "x-format": "address"},
        "to": {**_STR, "x-format": "address"}, "sent": {**_STR, "x-format": "instant"}, "subject": _STR,
        "in_reply_to": _STR, "pane": _STR, "expires": {**_STR, "x-format": "instant"}, "reasons": {},
        "state": _STR, "key": _STR, "class": _STR, "closed_at": {"type": ["string", "null"]}},
    "required": ["message_kind", "id", "from", "to", "sent"], "additionalProperties": False})


@dataclass(frozen=True)
class Paths:
    """The folders of one agent's inbox."""

    home: Path
    inbox: Path

    @property
    def read(self) -> Path:
        """The folder of read items."""
        return self.inbox / READ_FOLDER


@dataclass(frozen=True)
class Item:
    """One file of an inbox: its path, front matter, body, and whether it is unread."""

    path: Path
    front: dict
    body: str
    unread: bool

    @property
    def id(self) -> str:
        """The message id, which is the file stem."""
        return self.path.stem

    def fields(self) -> dict:
        """Return the fields `list` prints: id, kind, sender, time, subject when given, state, and path."""
        shown = {"id": self.id, "message_kind": self.front["message_kind"], "from": self.front["from"],
                 "sent": self.front["sent"]}
        if "subject" in self.front:
            shown["subject"] = self.front["subject"]
        shown.update(state="unread" if self.unread else "read", path=str(self.path))
        return shown


def slug(title: str | None) -> str:
    """Return the slug of a title: lowercase, runs outside `a-z0-9` as one `-`, at most 40 long, else `message`."""
    text = re.sub(r"[^a-z0-9]+", "-", (title or "").lower()).strip("-")[:SLUG_LIMIT].rstrip("-")
    return text or "message"


def message_id(moment: datetime, sender: str, title: str | None) -> str:
    """Return the id before any clash suffix: compact local time, the sender's name, and the slug (OQ-17e)."""
    return f"{time_forms.compact_local(moment)}-{sender}-{slug(title)}"


def _inside(config: FleetConfig, path: Path) -> Path:
    if not path.resolve().is_relative_to(config.work_root.resolve()):
        raise FleetError("config_invalid", f"{path} is outside the work root {config.work_root}", subject=str(path))
    return path


def locate(config: FleetConfig, key: str) -> Paths:
    """Return the home and inbox of the agents map key `key`, every path checked to stay inside the work root."""
    home = _inside(config, config.resolve_path(config.agents_file, key).parent)
    paths = Paths(home, _inside(config, config.resolve_path(config.inbox, key)))
    _inside(config, paths.read)
    return paths


def _folder(path: Path, dry_run: bool, notes: list[dict]) -> None:
    if path.is_dir():
        return
    if path.exists():
        raise FleetError("config_invalid", f"{path} is a file where a folder belongs", subject=str(path))
    notes.append(note("would_create" if dry_run else "created", file=str(path)))
    if not dry_run:
        path.mkdir(parents=True, exist_ok=True)


def ensure(config: FleetConfig, key: str, dry_run: bool, notes: list[dict]) -> Paths:
    """Create what is missing of the agent's folder, inbox, `read/`, and `.gitignore`, in that order (R-MAIL-003).

    A dry run creates nothing and notes `would_create`. Existing files, `.gitignore` included, stay as they are.
    """
    paths = locate(config, key)
    for folder in (paths.home, paths.inbox, paths.read):
        _folder(folder, dry_run, notes)
    ignore = _inside(config, paths.inbox / IGNORE_FILE)
    if not ignore.exists():
        notes.append(note("would_create" if dry_run else "created", file=str(ignore)))
        if not dry_run:
            with contextlib.suppress(FileExistsError), open(ignore, "x", encoding="utf-8") as handle:
                handle.write("*\n")
    return paths


def agent_key(config: FleetConfig, given: str, notes: list[dict]) -> str:
    """Return the `agents` map key `given` names in any case, noting a changed spelling; refuse any other name.

    A lane name is refused with a message that says so, and the lane's agents are the candidates (R-MAIL-004).
    """
    key = config.entry_key(given)
    if key is not None:
        if key != given:
            notes.append(note("normalized", switch="agent", old=given, new=key, step="case_fold"))
        return key
    peers = sorted(name for name, entry in config.agents.items() if str(entry.get("lane", "")).lower() == given.lower())
    if peers:
        raise FleetError("lane_not_address", f"{given!r} is a lane, not an agent; address one of its agents",
                         subject=given, candidates=peers[:MAX_CANDIDATES])
    known = sorted(config.agents)
    raise FleetError("agent_not_found", f"{given!r} is not in the agents map", subject=given,
                     candidates=known[:MAX_CANDIDATES], candidates_total=len(known))


def split(text: str, path: Path) -> tuple[dict, str]:
    """Return the front matter and the body of a message file's text; an old format is refused first."""
    file_check.check_text(text, path, KIND)
    head, _, body = text.removeprefix("\ufeff").partition("\n---\n")
    try:
        front = yaml_subset.loads(head.removeprefix("---\n"))
    except yaml_subset.YamlError as error:
        raise FleetError("yaml_invalid", f"{path}: {error}", subject=str(path), line=error.line) from error
    check(SCHEMA, front, str(path), "file_invalid")
    return front, body


def render(front: dict, body: str) -> str:
    """Return the file text of a message: the front matter between `---` lines, then the body."""
    document = {"schema": SCHEMA.version, "kind": KIND, **front}
    check(SCHEMA, document, "the message")
    return f"---\n{yaml_subset.dumps(document)}---\n{body}"


def read_item(path: Path, unread: bool) -> Item:
    """Read one inbox file."""
    front, body = split(read_text(path), path)
    return Item(path, front, body, unread)


def files(folder: Path) -> Iterator[Path]:
    """Return the visible files of a folder in name order; a hidden file, a folder, or no folder gives none."""
    if folder.is_dir():
        yield from (path for path in sorted(folder.iterdir()) if not path.name.startswith(".") and path.is_file())


def items(paths: Paths, include_read: bool = False) -> list[Item]:
    """Return the items of an inbox, oldest first; `include_read` adds the files of `read/`.

    A hidden file and a folder are not items. A file in an old format is refused with `old_format`.
    """
    found = [read_item(path, True) for path in files(paths.inbox)]
    if include_read:
        found += [read_item(path, False) for path in files(paths.read)]
    return sorted(found, key=lambda item: (item.front["sent"], item.id))


def lock(paths: Paths) -> contextlib.AbstractContextManager:
    """Return the inbox lock, or a no-op when the inbox does not exist yet (a dry run creates nothing)."""
    return locked(paths.inbox / LOCK_NAME) if paths.inbox.is_dir() else contextlib.nullcontext()


def _free(paths: Paths, base: str, taken: Container[str] = ()) -> tuple[str, Path]:
    """Return the first id from `base`, then `base-2`, `base-3`, ..., that no inbox or `read/` file or `taken` holds."""
    number = 1
    while True:
        found = base if number == 1 else f"{base}-{number}"
        target = paths.inbox / f"{found}.md"
        if found not in taken and not target.exists() and not (paths.read / f"{found}.md").exists():
            return found, target
        number += 1


def would_write(paths: Paths, moment: datetime, sender: str, title: str | None) -> Path:
    """Return the path the next message with this id would get, without writing it."""
    return _free(paths, message_id(moment, sender, title))[1]


def _stage(paths: Paths, found: str, front: dict, body: str) -> Path:
    """Write the text of message `found` to a hidden synced temporary file in the inbox and return its path."""
    temporary = paths.inbox / f".{found}.{os.getpid()}-{secrets.token_hex(4)}.tmp"
    with open(temporary, "w", encoding="utf-8", newline="") as handle:
        handle.write(render({**front, "id": found}, body))
        handle.flush()
        os.fsync(handle.fileno())
    return temporary


def write_new(paths: Paths, moment: datetime, sender: str, title: str | None, front: dict, body: str) -> Path:
    """Write a message file and return its path; no existing file is replaced, and a file is never changed after.

    The text takes its name by a hard link, which fails rather than replace a file; a clash with a file written at
    the same moment takes the next `-<n>` (OQ-17e).
    """
    base = message_id(moment, sender, title)
    while True:
        found, target = _free(paths, base)
        temporary = _stage(paths, found, front, body)
        try:
            os.link(temporary, target)
        except FileExistsError:
            continue
        finally:
            temporary.unlink(missing_ok=True)
        return target


def allocate(paths: Paths, moment: datetime, sender: str, title: str | None, taken: Container[str] = ()) -> str:
    """Return a message id that no inbox file and no member of `taken` holds, before any file is written."""
    return _free(paths, message_id(moment, sender, title), taken)[0]


def write_with_id(paths: Paths, found: str, front: dict, body: str) -> Path:
    """Write the message file of the already allocated id `found`; a file that appeared since is a conflict."""
    target = paths.inbox / f"{found}.md"
    temporary = _stage(paths, found, front, body)
    try:
        os.link(temporary, target)
    except FileExistsError as error:
        raise FleetError("config_conflict", f"{target} was written by another process", subject=str(target)) from error
    finally:
        temporary.unlink(missing_ok=True)
    return target


def target_name(folder: Path, name: str) -> Path:
    """Return `name` in `folder`, or with a numeric suffix `-2`, `-3`, ... on the stem when the name is taken."""
    path, number = folder / name, 1
    while path.exists():
        number += 1
        path = folder / f"{Path(name).stem}-{number}{Path(name).suffix}"
    return path


def mark_read(item: Item, target: Path) -> None:
    """Move an unread item to `target` in `read/`; the file is not changed, its folder is its read state (R-FMT-013)."""
    os.rename(item.path, target)
