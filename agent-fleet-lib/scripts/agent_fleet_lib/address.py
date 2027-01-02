"""Stored addresses and agent types.

Satisfies R-LIB-013 (one stored form, ``name@fleet``) and the agent-type rule of R-LIB-015 (a name or a harness
is never stored as a type). Spec: docs/specs/agent-fleet-lib.md, File Envelope (Addresses and identities).
Input is case-insensitive. A stored address and a stored type are lowercase.
"""

from __future__ import annotations

import re
from pathlib import Path

from . import yaml_subset
from .closed_lists import AGENT_TYPES, RESERVED_NAMES
from .errors import FleetError
from .records import note

NAME_PATTERN = re.compile(r"[a-z][a-z0-9_-]{0,31}")
_NAME_ROLES = frozenset({"name", "fleet", "harness"})
_RESERVED = frozenset(item.casefold() for item in RESERVED_NAMES)


def check_name(name: object, what: object = "name") -> str:
    """Return `name` in lowercase when it is a stored name.

    pre: True
    post: isinstance(__return__, str) and __return__ == __return__.casefold()
    raises: FleetError
    raises: ValueError
    """
    if what not in _NAME_ROLES:
        raise ValueError("a name check says what it checks")
    folded = name.casefold() if isinstance(name, str) else ""
    if NAME_PATTERN.fullmatch(folded) is None:
        subject = name if isinstance(name, str) and name else what
        raise FleetError("identity_invalid", f"The {what} is not a stored name.", subject=subject)
    return folded


def format_address(name: object, fleet: object) -> str:
    """Return the stored ``name@fleet`` form.

    pre: True
    post: __return__.count("@") == 1 and __return__ == __return__.casefold()
    raises: FleetError
    """
    return f"{check_name(name)}@{check_name(fleet, 'fleet')}"


def parse_address(text: object) -> tuple[str, str]:
    """Split a ``name@fleet`` address into its lowercase name and fleet.

    pre: True
    post: isinstance(__return__, tuple) and len(__return__) == 2
    post: __return__[0] == __return__[0].casefold() and __return__[1] == __return__[1].casefold()
    raises: FleetError
    """
    if not isinstance(text, str):
        raise FleetError("identity_invalid", "The address is not a stored name.", subject="address")
    name, mark, fleet = text.partition("@")
    if mark != "@" or "@" in fleet or not name or not fleet:
        raise FleetError("identity_invalid", "The address is not a stored name.", subject=text or "address")
    return check_name(name), check_name(fleet, "fleet")


def resolve_address(name: object, fleet: object) -> str:
    """Resolve a bare name and a fleet to the stored address. A missing fleet is a usage error.

    pre: True
    post: "@" in __return__ and __return__ == __return__.casefold()
    raises: FleetError
    """
    if not isinstance(fleet, str) or not fleet:
        subject = name if isinstance(name, str) and name else "fleet"
        raise FleetError("identity_invalid", "A bare name needs a resolvable fleet.", subject=subject)
    return format_address(name, fleet)


def is_reserved(name: object) -> bool:
    """Return whether `name` is a reserved sender: ``operator*`` or ``fleet-monitor``, ignoring case.

    pre: True
    post: isinstance(__return__, bool)
    raises: FleetError
    """
    folded = check_name(name)
    if folded.startswith("operator"):
        return True
    return folded in _RESERVED


def _string_set(values: object) -> set[str]:
    """Return `values` folded, or raise ValueError when it is not a set of non-empty strings."""
    if not isinstance(values, frozenset) or any(not isinstance(item, str) or not item for item in values):
        raise ValueError("types are compared with sets of strings")
    return {item.casefold() for item in values}


def store_agent_type(agent_type: object, *, harnesses: object = frozenset(), names: object = frozenset(),
                     defined: object = frozenset()) -> str:
    """Return the lowercase agent type, refusing a harness, a name, or an unknown type.

    Built-ins come from the closed list. `defined` holds the stems of agent definitions that count.
    A harness is refused before a name, and a name is refused before a built-in or a defined type.

    pre: True
    post: isinstance(__return__, str) and __return__ == __return__.casefold()
    raises: FleetError
    raises: ValueError
    """
    harness_set = _string_set(harnesses)
    name_set = _string_set(names)
    defined_set = _string_set(defined)
    if not isinstance(agent_type, str) or not agent_type:
        raise FleetError("agent_type_unknown", subject="type")
    folded = agent_type.casefold()
    if folded in harness_set:
        raise FleetError("agent_type_unknown", "A harness is never an agent type.", subject=folded)
    if folded in name_set:
        raise FleetError("agent_type_unknown", "A name is never an agent type.", subject=folded)
    if folded in AGENT_TYPES or folded in defined_set:
        return folded
    raise FleetError("agent_type_unknown", subject=folded)


def identity_record(name: object, fleet: object, agent_type: object, harness: object = None, *,
                    harnesses: object = frozenset(), names: object = frozenset(),
                    defined: object = frozenset()) -> dict:
    """Return an identity record ``{name, fleet, type, harness?}``. An absent harness is left out.

    pre: True
    post: set(__return__) <= {"name", "fleet", "type", "harness"} and "kind" not in __return__
    raises: FleetError
    raises: ValueError
    """
    record = {
        "name": check_name(name),
        "fleet": check_name(fleet, "fleet"),
        "type": store_agent_type(agent_type, harnesses=harnesses, names=names, defined=defined),
    }
    if harness is not None:
        record["harness"] = check_name(harness, "harness")
    return record


def _definition_name(text: str) -> str | None:
    """Return the front-matter name, or None when the file does not count."""
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return None
    end = None
    for index, line in enumerate(lines[1:], start=1):
        if line.strip() == "---":
            end = index
            break
    if end is None:
        return None
    try:
        loaded = yaml_subset.load("\n".join(lines[1:end]) + "\n")
    except yaml_subset.YamlLiteError:
        return None
    if not isinstance(loaded, dict):
        return None
    found = loaded.get("name")
    if not isinstance(found, str):
        return None
    return found


def _take_definition(item: object, found: set[str], notes: list[dict]) -> None:
    """Record one definition file, or a skip note when it does not count."""
    if not isinstance(item, tuple) or len(item) != 2 or not isinstance(item[0], str) or not item[0]:
        raise ValueError("a definition is a filename and its text")
    filename, text = item
    if not filename.casefold().endswith(".md"):
        raise ValueError("a definition is a markdown file")
    stem = Path(filename).stem
    if stem.casefold() == "readme":
        notes.append(note("source_ignored", path=filename, old="readme"))
        return
    if not isinstance(text, str):
        notes.append(note("source_ignored", path=filename, old="unreadable"))
        return
    found_name = _definition_name(text)
    if found_name is None or found_name.casefold() != stem.casefold():
        notes.append(note("source_ignored", path=filename, old="name_mismatch"))
        return
    found.add(stem.casefold())


def defined_types(files: object) -> tuple[frozenset[str], tuple[dict, ...]]:
    """Return the definition stems that count, and a ``source_ignored`` note for each file that does not.

    `files` is `(filename, text)` for the markdown files in the agent-sources folder. `text` is None when
    the file could not be read. ``README.md`` is skipped. A file counts when its front matter `name` equals
    its stem, compared ignoring case. The stored stem is lowercase.

    pre: True
    post: isinstance(__return__[0], frozenset) and isinstance(__return__[1], tuple)
    raises: ValueError
    """
    if not isinstance(files, list):
        raise ValueError("definitions are a list of files")
    found: set[str] = set()
    notes: list[dict] = []
    for item in files:
        _take_definition(item, found, notes)
    notes.sort(key=lambda item: item["file"])
    return frozenset(found), tuple(notes)


def _read_definition(path: Path) -> str | None:
    """Return the file text, or None when it is not UTF-8 text."""
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None


def load_definitions(folder: object) -> list[tuple[str, str | None]]:
    """Return `(name, text)` for each markdown file directly in `folder`.

    `text` is None when the file cannot be read as UTF-8. A missing folder has no definitions.

    pre: True
    post: isinstance(__return__, list)
    raises: ValueError
    """
    if not isinstance(folder, Path):
        raise ValueError("agent types are read from a folder")
    if not folder.exists():
        return []
    if not folder.is_dir():
        raise ValueError("agent types are read from a folder")
    return [(path.name, _read_definition(path)) for path in sorted(folder.glob("*.md"))]
