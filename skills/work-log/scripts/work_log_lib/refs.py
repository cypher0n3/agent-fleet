"""The kinds a reference can have: the built-in ones and the user's own (R-FMT-029)."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

from agent_fleet_lib import assets, fileio, records, yaml_subset
from agent_fleet_lib.errors import FleetError, remedy

SETTINGS = "todos-config.yaml"  # in the user's fleet configuration folder, shared with the task tool


def known_kinds(folder: Path, notes: list[dict]) -> list[str]:
    """Return the built-in kinds and the ref_kinds of the user's settings; an unusable settings file is a note."""
    path, own = folder / SETTINGS, []
    if path.is_file():
        try:
            settings = yaml_subset.loads(fileio.read_text(path)) or {}
            own = settings.get("ref_kinds") or []
        except (OSError, UnicodeError, AttributeError, FleetError, yaml_subset.YamlError):
            own = None
        if not isinstance(own, list) or not all(isinstance(kind, str) for kind in own):
            notes.append(records.note("source_ignored", file=str(path)))
            own = []
    return list(dict.fromkeys([*assets.load_asset("closed-lists")["ref_kinds"], *own]))


def known_kind(text: str, kinds: Sequence[str]) -> str:
    """Return the kind that text names, whatever its case and separators; an unknown one is refused."""
    if text in kinds:
        return text
    found = [kind for kind in kinds if _folded(kind) == _folded(text)]
    if len(found) != 1:
        raise FleetError("unknown_ref_kind", f"{text!r} is not a kind of reference.", text, remedies=[
            remedy("add the kind to your settings", ["todos.py", "config", "--user", "--ref-kind", text]),
            remedy("use the kind other")], candidates=found or list(kinds[:5]))
    return found[0]


def _folded(text: str) -> str:
    return text.casefold().replace("-", "_")
