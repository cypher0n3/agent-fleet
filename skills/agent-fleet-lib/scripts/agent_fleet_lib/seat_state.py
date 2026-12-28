"""The state of one agent seat, read from a herdr agent row.

Satisfies R-STATE-032 to R-STATE-035 and docs/specs/state-machines.md#seat-state (`state`, `blocked_cause` and
`unknown_cause` come from the mapping of the herdr status in its fixed order; a status outside the list is read as
`unknown` and not refused, because herdr is outside the suite, R-STATE-033).

Steps 1 to 6 need only the row. The caller supplies the inputs of steps 7 to 9 in `overrides`, because nothing here
reads herdr or the board: `pane_process` (`shell` or `other`), `screen` (the visible screen text) and
`in_progress_tasks` (the count of `in_progress` tasks assigned to the seat). A key the caller leaves out skips its
step. Step 7 replaces the result of steps 1 to 6, because a pane with no agent still has a herdr status of its own.
"""

from __future__ import annotations

from collections.abc import Mapping

# Herdr's own status strings; `unknown` is one of them and a string outside the list is another case.
KNOWN_STATUSES = ("working", "idle", "done", "blocked", "unknown")


def raw_status(row: Mapping) -> str | None:
    """Return the herdr status string of a row, or None when the row has none."""
    status = row.get("agent_status")
    return status if isinstance(status, str) else None


def _from_status(status: str | None) -> tuple[str, str | None, str | None]:
    if status == "working":
        return "working", None, None
    if status in ("idle", "done"):
        return "ready", None, None
    if status == "blocked":
        return "blocked", "dialog", None
    if status is None:
        return "unknown", None, "missing_field"
    return "unknown", None, "unclassified"


def normalize(row: Mapping, kind: object = None,
              overrides: Mapping | None = None) -> tuple[str, str | None, str | None]:
    """Return `(state, blocked_cause, unknown_cause)` of a herdr row; a cause is None when it does not apply.

    `kind` is anything with a `blocked` regular expression, or None, for step 8.
    """
    given = overrides or {}
    state, blocked, unknown = _from_status(raw_status(row))
    if given.get("pane_process") == "other" and not row.get("agent"):
        return "unknown", None, "pane_without_agent"
    if state != "ready":
        return state, blocked, unknown
    pattern = getattr(kind, "blocked", None)
    if pattern is not None and isinstance(given.get("screen"), str) and pattern.search(given["screen"]):
        return "blocked", "screen_pattern", None
    if given.get("in_progress_tasks"):
        return "blocked", "idle_with_work", None
    return state, blocked, unknown
