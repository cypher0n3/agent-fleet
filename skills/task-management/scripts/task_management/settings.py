"""Ref kinds and trackers: the built-in ones, the user's settings file, and the board's `config` section.

Satisfies R-TODOS-089 (kinds come from a closed list that settings may extend), R-TODOS-091 (an unknown kind is
refused with the three places that can add it), R-TODOS-095 and R-TODOS-097 and R-TODOS-098 (trackers, their
inference from the id form, an ambiguous one refused), R-TODOS-096 (links are computed, never stored), R-TODOS-099
to R-TODOS-101 (the board's settings, the user's file, and their precedence), R-TODOS-102 (the `config` command's
data). Case and separator slips of a kind or tracker name are read by input repair's folding, never by a guess.
"""

from __future__ import annotations

import difflib
import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from agent_fleet_lib import file_repair, input_repair, schema_lite, yaml_subset
from agent_fleet_lib.file_kinds import SCHEMA_VERSIONS
from agent_fleet_lib.errors import remedy

from .problems import refuse
from .session import Session
from .store import SCHEMA
from .vocabulary import BUILT_IN_KINDS

NAME = re.compile(r"[a-z][a-z0-9_-]{0,31}")
FORGE_ID = re.compile(r"(?P<repo>[^/#\s]+(?:/[^/#\s]+)+)#(?P<number>\d+)")
JIRA_ID = re.compile(r"[A-Z][A-Z0-9]*-\d+")
BUILT_IN_TRACKERS = {
    "github": {"type": "github", "url": "https://github.com/{repo}/issues/{number}"},
    "gitlab": {"type": "gitlab", "url": "https://gitlab.com/{repo}/-/issues/{number}"},
    "jira": {"type": "jira"},
}
USER_KIND = "agent-fleet-todo-settings"
USER_SCHEMA = yaml_subset.loads(
    (Path(__file__).resolve().parents[2] / "assets" / "todos-settings-schema.yaml").read_text(encoding="utf-8"))
CONFIG_SCHEMA = {"$schema": SCHEMA["$schema"], "$defs": SCHEMA["$defs"], **SCHEMA["properties"]["config"]}
MAX_CANDIDATES = 8


def user_file(environment: Mapping[str, str]) -> Path:
    """Return the user's settings file: `${XDG_CONFIG_HOME:-~/.config}/agent-fleet/todos-config.yaml`."""
    base = environment.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(base) / "agent-fleet" / "todos-config.yaml"


def header() -> dict:
    """Return the `schema` and `kind` keys that open the user's settings file (R-FMT-025)."""
    return {"schema": SCHEMA_VERSIONS[USER_KIND], "kind": USER_KIND}


def repair_user(data: object, session: Session) -> None:
    """Repair the user's settings in memory, with a note for each repair: an old key, a case, a time form."""
    session.notes.extend(file_repair.repair_document(USER_SCHEMA, data))


def read_user(path: Path, session: Session) -> dict:
    """Return the user's settings, or an empty mapping with a note when the file is unreadable or invalid."""
    if not path.exists():
        return {}
    try:
        data = yaml_subset.loads(path.read_text(encoding="utf-8"))
        repair_user(data, session)
        schema_lite.validate(data, USER_SCHEMA)
    except (OSError, UnicodeDecodeError, yaml_subset.YamlError, schema_lite.SchemaValidationError):
        session.note("source_ignored", file=str(path))
        return {}
    return data


def _folded(names: Mapping[str, object]) -> dict[str, str]:
    return {input_repair.fold(name).replace("_", "-"): name for name in names}


@dataclass
class Settings:
    """The effective kinds and trackers, each with the layer it comes from."""

    kinds: dict[str, str]
    trackers: dict[str, dict]
    user_path: Path

    def defined_trackers(self) -> dict[str, dict]:
        """The trackers that the board or the user defines; the built-in ones are not candidates for inference."""
        return {name: item for name, item in self.trackers.items() if item["from"] != "built-in"}

    def resolve_kind(self, value: str, session: Session) -> str:
        """Return the known kind that value names by case or separator, else refuse with where to add it."""
        found = _folded(self.kinds).get(input_repair.fold(value).replace("_", "-"))
        if found is None:
            raise refuse(
                "ref_invalid", f"{value!r} is not a ref kind; add it with config, in the board settings or the user "
                f"settings file {self.user_path}, or use other", subject=value,
                candidates=_candidates(value, self.kinds),
                remedies=[remedy("add the kind to the board", ["todos.py", "config", "--ref-type", value]),
                          remedy("use the kind other")])
        if found != value:
            session.note("repaired", file=None, old=value, new=found)
        return found

    def resolve_tracker(self, value: str, session: Session) -> str:
        """Return the known tracker that value names by case or separator, else refuse."""
        found = _folded(self.trackers).get(input_repair.fold(value).replace("_", "-"))
        if found is None:
            raise refuse("ref_invalid", f"{value!r} is not a tracker; add it with config --tracker NAME --type TYPE",
                         subject=value, candidates=_candidates(value, self.trackers),
                         remedies=[remedy("define the tracker", ["todos.py", "config", "--tracker", value, "--type",
                                                                 "other"])])
        if found != value:
            session.note("repaired", file=None, old=value, new=found)
        return found

    def infer_tracker(self, kind: str, ref_id: str) -> str | None:
        """Return the one defined tracker that fits the id's form, None when none does, and refuse when several do."""
        wanted = ("github", "gitlab") if FORGE_ID.fullmatch(ref_id) else ("jira",) if JIRA_ID.fullmatch(ref_id) else ()
        fits = sorted(name for name, item in self.defined_trackers().items() if item["type"] in wanted)
        if len(fits) > 1:
            raise refuse("ref_ambiguous", f"{kind}:{ref_id} fits the trackers {', '.join(fits)}; "
                         f"write it as {kind}@TRACKER:{ref_id}", subject=ref_id, candidates=fits)
        return fits[0] if fits else None

    def link(self, ref: dict) -> str | None:
        """Return the ref's own url, else the tracker's template filled from the id, else None (R-TODOS-096)."""
        if "url" in ref:
            return ref["url"]
        template = self.trackers.get(ref.get("tracker", ""), {}).get("url")
        if template is None:
            return None
        forge = FORGE_ID.fullmatch(ref["id"])
        values = {"id": ref["id"], **(forge.groupdict() if forge else {})}
        try:
            return template.format(**values)
        except KeyError:
            return None


def _candidates(value: str, names: Mapping[str, object]) -> list[str]:
    close = difflib.get_close_matches(value, list(names), n=MAX_CANDIDATES, cutoff=0.6)
    return close or sorted(names)[:MAX_CANDIDATES]


def layers(body: dict, user: dict) -> Settings:
    """Combine the built-in, user, and board settings; the most specific layer names each tracker (R-TODOS-101)."""
    board = body.get("config", {})
    kinds = {name: "built_in" for name in BUILT_IN_KINDS}
    for layer, source in (("user", user), ("board", board)):
        kinds.update({name: kinds.get(name, layer) for name in source.get("ref_types", [])})
    trackers = {name: {**item, "from": "built-in"} for name, item in BUILT_IN_TRACKERS.items()}
    for layer, source in (("user", user), ("board", board)):
        trackers.update({name: {**item, "from": layer} for name, item in source.get("trackers", {}).items()})
    return Settings(kinds, trackers, Path())


def load(body: dict, session: Session) -> Settings:
    """Read the effective settings for a board body; only commands that resolve or print refs call this."""
    path = user_file(session.environment)
    result = layers(body, read_user(path, session))
    result.user_path = path
    return result
