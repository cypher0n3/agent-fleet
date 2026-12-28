"""Agent identities: `name@fleet` for input and display, records for storage.

Satisfies R-FMT-018 (one stored address form), R-FMT-019 (bare names resolved on input, `resolve`),
R-FMT-020 (reserved names from a closed list), R-FMT-032 (operator, monitor, and lanes use the same
form), R-FMT-033 (identity records), R-FMT-034 (the agent type list has one source),
R-FMT-028 (the type comes from the agent definitions).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from collections.abc import Callable, Iterable
from pathlib import Path

from . import yaml_subset
from .address import check_name, format_address, parse_address
from .closed_lists import BUILTIN_TYPES, RESERVED_NAMES
from .errors import FleetError, UsageError
from .file_repair import repair_document
from .input_repair import fold
from .records import note

RECORD_KEYS = ("name", "fleet", "type", "tui")
TUI_PATTERN = re.compile(r"[a-z][a-z0-9_-]{0,31}")
# The schema of a stored identity record; a stored `kind` is a synonym of `tui` (owner ruling Q-KIND).
RECORD_SCHEMA = {"type": "object", "required": ["name", "fleet", "type"], "additionalProperties": False,
                 "properties": {"name": {"type": "string"}, "fleet": {"type": "string"}, "type": {"type": "string"},
                                "tui": {"type": "string"}}, "x-key-aliases": {"kind": "tui"}}
DEFAULT_SOURCE_FOLDER = "agent_sources"

TypeSource = Callable[[], Iterable[str]]


def definitions_folder(skills_root: Path, configured: str | None = None) -> Path:
    """Return the folder of agent definitions: `agent_types.source` if set,
    else `agent_sources` beside the skills root."""
    return Path(configured) if configured else skills_root.parent / DEFAULT_SOURCE_FOLDER


def _front_matter(path: Path) -> dict | None:
    """Return the YAML front matter between the `---` lines at the top of a file, or None when it has none."""
    lines = path.read_text(encoding="utf-8").splitlines()
    if not lines or lines[0].strip() != "---":
        return None
    for end, line in enumerate(lines[1:], 1):
        if line.strip() == "---":
            try:
                block = yaml_subset.loads("\n".join(lines[1:end]) + "\n")
            except yaml_subset.YamlError:
                return None
            return block if isinstance(block, dict) else None
    return None


def definitions_source(folder: Path, notes: list[dict] | None = None) -> TypeSource:
    """Return a source that lists the agent types defined in `folder`.

    A type is a `<type>.md` file whose YAML front matter has `name` equal to the file stem (owner ruling Q-TYPESRC).
    A file with no front matter, such as `README.md`, is ignored. A file whose `name` differs from its stem is
    skipped, with a `source_ignored` note appended to `notes`.
    """

    def read() -> list[str]:
        if not folder.is_dir():
            raise FleetError("agent_types_unavailable", f"the agent definitions folder {folder} does not exist",
                             subject=str(folder))
        types = []
        for path in sorted(folder.glob("*.md")):
            matter = _front_matter(path)
            if matter is None:
                continue
            if matter.get("name") == path.stem:
                types.append(path.stem)
            elif notes is not None:
                notes.append({**note("source_ignored", file=str(path)),
                              "what": f"its name {matter.get('name')!r} is not its file stem"})
        return types

    return read


def agent_types(source: TypeSource) -> frozenset[str]:
    """Return the closed list of types an identity may hold: the agent types from `source` and the built-in
    types `human`, `lane`, `captain`, `admiral`, and `watcher`.

    Tests pass a fake source; tools pass `definitions_source(definitions_folder(...))`.
    """
    return frozenset(source()) | BUILTIN_TYPES


def is_reserved(name: str) -> bool:
    """Return whether a sender name is reserved: `fleet-monitor`, `operator`, or any name beginning `operator`.

    The comparison is after `input_repair.fold`, so `Fleet_Monitor` and `fleet monitor` are reserved too.
    """
    folded = fold(name)
    return folded in {fold(reserved) for reserved in RESERVED_NAMES} or folded.startswith("operator")


def check_agent_name(name: str) -> str:
    """Return `name` when an ordinary agent may take it; a reserved name is refused with `reserved_name`."""
    check_name(name)
    if is_reserved(name):
        raise FleetError("reserved_name", f"the agent name {name!r} is reserved", subject=name)
    return name


def resolve(text: str, fleet: str | None) -> str:
    """Return the `name@fleet` form of text, adding `fleet` to a bare name (R-FMT-019); no fleet is a usage error."""
    if "@" in text:
        return format_address(*parse_address(text))
    if not fleet:
        raise UsageError(f"{text!r} has no fleet; write it as name@fleet", subject=text)
    return format_address(text, fleet)


@dataclass(frozen=True)
class Identity:
    """One agent: its name, fleet, agent type, and, when known, the TUI name."""

    name: str
    fleet: str
    type: str
    tui: str | None = None

    @property
    def address(self) -> str:
        """The `name@fleet` string, for input and display only."""
        return format_address(self.name, self.fleet)

    def record(self) -> dict:
        """Return the stored record: name, fleet, type, and tui when known."""
        result = {"name": self.name, "fleet": self.fleet, "type": self.type}
        if self.tui is not None:
            result["tui"] = self.tui
        return result


def make_identity(name: str, fleet: str, agent_type: str, types: frozenset[str], tui: str | None = None) -> Identity:
    """Build an identity, refusing a type outside `types` (from `agent_types`) and a malformed name or tui."""
    check_name(name)
    check_name(fleet, "fleet")
    if agent_type not in types:
        raise FleetError("agent_type_unknown", f"{agent_type!r} is not an agent type", subject=agent_type,
                         candidates=sorted(types))
    if tui is not None and not TUI_PATTERN.fullmatch(tui):
        raise FleetError("identity_invalid", f"tui {tui!r} must match {TUI_PATTERN.pattern}", subject=tui)
    return Identity(name, fleet, agent_type, tui)


def from_record(record: object, types: frozenset[str], notes: list[dict] | None = None) -> Identity:
    """Read a stored identity record, refusing a missing, extra, or invalid field.

    A stored `kind` is read as `tui` (Q-KIND); the repair is appended to `notes`. The caller's record is not changed.
    """
    if isinstance(record, dict):
        record = dict(record)
        (notes if notes is not None else []).extend(repair_document(RECORD_SCHEMA, record))
    if not isinstance(record, dict) or not {"name", "fleet", "type"} <= record.keys() <= set(RECORD_KEYS):
        raise FleetError("identity_invalid", f"an identity record holds name, fleet, type, optional tui: {record!r}",
                         subject=record)
    return make_identity(record["name"], record["fleet"], record["type"], types, record.get("tui"))
