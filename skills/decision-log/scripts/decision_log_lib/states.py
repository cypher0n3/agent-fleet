"""The decision card's state machine, and the one reading of whether a card is open.

Satisfies R-STATE-011 and R-STATE-022 (one `status` field says open or resolved, read by `is_open` and
`is_resolved` only), R-STATE-023 and R-STATE-024 (seven statuses; `answered` is final, and a new card supersedes
it through the guarded answered-to-superseded move, owner ruling OQ-13), R-STATE-001 to R-STATE-004 and R-STATE-015 (the
table is closed and checked), R-STATE-007 (the table is the published `states.CARD`), R-STATE-025 and OQ-07 (the
result `check` gives for each status).

Other tools reach this module through `require_skill("decision-log")`.
"""

from __future__ import annotations

from agent_fleet_lib import machine_tables

CARD = machine_tables.PUBLISHED["states.CARD"]
STATUSES = CARD.states
RESOLVED = frozenset(CARD.final)
SUPERSEDE = "superseded"
OPEN, INTERIM, DEFERRED, ANSWERED, SUPERSEDED = "open", "interim", "deferred", "answered", "superseded"


def is_resolved(card: dict) -> bool:
    """Return whether the card's status is final: answered, withdrawn, superseded, or duplicate."""
    return card["status"] in RESOLVED


def is_open(card: dict) -> bool:
    """Return whether the card is not resolved: open, interim, or deferred."""
    return not is_resolved(card)


def set_status(card: dict, requested: str, *, at: str, actor: dict | None, note: str | None = None,
               guard: str | None = None) -> None:
    """Move the card to `requested` as the table allows, drop `revisit_at`, and append one history entry.

    A refusal changes nothing.
    """
    CARD.transition(card, requested, field="status", subject=card["letter"], guard=guard)
    card.pop("revisit_at", None)
    entry: dict = {"status": requested, "at": at, "actor": actor}
    if note:
        entry["note"] = note
    card["history"].append(entry)
