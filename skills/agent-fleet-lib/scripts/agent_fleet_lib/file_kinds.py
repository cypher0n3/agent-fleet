"""The file kinds: one closed list, one kind per tool-maintained file type.

Satisfies R-FMT-025 and R-FMT-026 (each kind is prefixed `agent-fleet-`; the list is closed), R-FMT-024
(the schema index gives each kind's current schema version).
"""

from __future__ import annotations

from .assets import load_asset
from .closed_lists import ALL

PREFIX = "agent-fleet-"
KINDS = frozenset(ALL["kinds"])
SCHEMA_VERSIONS: dict[str, int] = load_asset("schemas.yaml")["schemas"]


def check_kind(kind: str) -> str:
    """Return kind when it is in the closed list; else raise ValueError, since a tool names its own kind."""
    if kind not in KINDS:
        raise ValueError(f"{kind!r} is not in the closed list of kinds")
    return kind
