"""The types a reference can have: the built-in ones and the user's own (R-FMT-029)."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

from agent_fleet_lib import closed_lists, fileio, records, yaml_subset
from agent_fleet_lib.errors import FleetError, remedy

SETTINGS = "todos-config.yaml"  # in the user's fleet configuration folder, shared with the task tool
_OLD_KEY = "ref_kinds"  # the settings key before OQ-11


def known_types(folder: Path, notes: list[dict]) -> list[str]:
    """Return the built-in types and the ref_types of the user's settings; an unusable settings file is a note."""
    path, own = folder / SETTINGS, []
    if path.is_file():
        try:
            settings = yaml_subset.loads(fileio.read_text(path)) or {}
            if _OLD_KEY in settings:
                code, step = ("source_ignored", None) if "ref_types" in settings else ("repaired", "key_synonym")
                notes.append(records.note(code, old=_OLD_KEY, new="ref_types", file=str(path), step=step))
            own = settings.get("ref_types", settings.get(_OLD_KEY)) or []
        except (OSError, UnicodeError, AttributeError, FleetError, yaml_subset.YamlError):
            own = None
        if not isinstance(own, list) or not all(isinstance(name, str) for name in own):
            notes.append(records.note("source_ignored", file=str(path)))
            own = []
    return list(dict.fromkeys([*closed_lists.ALL["ref_types"], *own]))


def known_type(text: str, types: Sequence[str]) -> str:
    """Return the type that text names, whatever its case and separators; an unknown one is refused."""
    if text in types:
        return text
    found = [name for name in types if _folded(name) == _folded(text)]
    if len(found) != 1:
        raise FleetError("unknown_ref_type", f"{text!r} is not a type of reference.", text, remedies=[
            remedy("add the type to your settings", ["todos.py", "config", "--user", "--ref-type", text]),
            remedy("use the type other")], candidates=found or list(types[:5]))
    return found[0]


def _folded(text: str) -> str:
    return text.casefold().replace("-", "_")
