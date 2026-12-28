"""The file kinds: one closed list, one kind per tool-maintained file type.

Satisfies R-FMT-025 and R-FMT-026 (each kind is prefixed `agent-fleet-`; the list is closed), R-FMT-024
(the schema index gives each kind's current schema version and, under `schema_files`, its schema file).
"""

from __future__ import annotations

from pathlib import Path

from .assets import ASSETS_DIR, load_asset
from .closed_lists import ALL

PREFIX = "agent-fleet-"
KINDS = frozenset(ALL["kinds"])
_INDEX = load_asset("schemas.yaml")
SCHEMA_VERSIONS: dict[str, int] = _INDEX["schemas"]
SCHEMA_FILES: dict[str, str] = _INDEX["schema_files"]
REPOSITORY_ROOT = ASSETS_DIR.parents[2]


def schema_file(kind: str, files: dict[str, str] | None = None) -> Path | None:
    """Return the path of the schema file of `kind`, or None when its owning unit has not written one.

    The index key is `schema_files` in `assets/schemas.yaml`, a path relative to the repository root; `files`
    replaces the index in a test.
    """
    path = (SCHEMA_FILES if files is None else files).get(check_kind(kind))
    return REPOSITORY_ROOT / path if path else None


def check_kind(kind: str) -> str:
    """Return kind when it is in the closed list; else raise ValueError, since a tool names its own kind."""
    if kind not in KINDS:
        raise ValueError(f"{kind!r} is not in the closed list of kinds")
    return kind
