"""The state of one agent seat, read from a herdr agent row.

Satisfies R-STATE-032 to R-STATE-035 and docs/specs/state-machines.md#seat-state (`state`, `blocked_cause` and
`unknown_cause` come from the mapping of the herdr status in its fixed order; a status outside the list is read as
`unknown` and not refused, because herdr is outside the suite, R-STATE-033).

Only steps 1 to 6 of the mapping are here: they need nothing but the row. Step 7 (a pane with no agent) has no agent
row, and steps 8 and 9 read the visible screen and the task board, which belong to the daemon.
"""

from __future__ import annotations

from collections.abc import Mapping

# Herdr's own status strings; `unknown` is one of them and a string outside the list is another case.
KNOWN_STATUSES = ("working", "idle", "done", "blocked", "unknown")


def raw_status(row: Mapping) -> str | None:
    """Return the herdr status string of a row, or None when the row has none."""
    status = row.get("agent_status")
    return status if isinstance(status, str) else None


def normalize(row: Mapping) -> tuple[str, str | None, str | None]:
    """Return `(state, blocked_cause, unknown_cause)` of a herdr agent row; a cause is None when it does not apply."""
    status = raw_status(row)
    if status == "working":
        return "working", None, None
    if status in ("idle", "done"):
        return "ready", None, None
    if status == "blocked":
        return "blocked", "dialog", None
    if status is None:
        return "unknown", None, "missing_field"
    return "unknown", None, "unclassified"
