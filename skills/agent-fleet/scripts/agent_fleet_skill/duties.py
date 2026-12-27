"""The routine-duties wake: when it is due, when it is delayed, and when the delay bound sends it.

Satisfies R-STATE-060 (one combined wake per cadence period), R-STATE-062 and R-STATE-069 (a working captain delays
the wake, up to `prompting.check_in_delay_bound_seconds`, after which it is sent whatever the captain's state with the
reason `delay_bound` whose subject is the original due time), and R-STATE-070 (the wake is never skipped).

The record is the `routine_duties` sub-record of the captain's entry in the monitor state file: `state` and
`last_wake_at`. The due time is derived, `last_wake_at` plus the cadence, or the time the monitor first saw the captain
before any wake was delivered, so no second field is stored (R-STATE-040).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

from agent_fleet_lib import time_forms
from agent_fleet_lib.machine_tables import ROUTINE_DUTIES

DEFAULT_CADENCE_SECONDS = 14400


@dataclass(frozen=True)
class Decision:
    """What the tick does: `none`, `delay` with the `wake_delayed` event data, or `send` with the reasons."""

    action: str
    reasons: list[dict]
    delayed: dict | None


def due_at(record: dict, cadence_seconds: int, since: datetime) -> datetime:
    """Return when the wake falls due: the last delivered wake plus the cadence, else `since`."""
    last = record.get("last_wake_at")
    return time_forms.parse(last) + timedelta(seconds=cadence_seconds) if last else since


def tick(record: dict, moment: datetime, since: datetime, captain: str, working: bool,
         cadence_seconds: int = DEFAULT_CADENCE_SECONDS, bound_seconds: int | None = None) -> Decision:
    """Decide the routine-duties wake of one captain for this tick and move the record's state.

    `bound_seconds` defaults to the cadence. An idle captain gets the wake at once; a working one gets a delay
    record until the bound passes, then the wake with a `delay_bound` reason.
    """
    record.setdefault("state", "idle")
    due = due_at(record, cadence_seconds, since)
    if record["state"] == "idle" and moment >= due:
        ROUTINE_DUTIES.transition(record, "due", subject=captain)
    if record["state"] != "due":
        return Decision("none", [], None)
    reasons = [{"code": "routine_duties", "subject": captain}]
    if not working:
        return Decision("send", reasons, None)
    if moment - due < timedelta(seconds=cadence_seconds if bound_seconds is None else bound_seconds):
        data = {"wake": "routine_duties", "reason": "captain_working", "due_at": time_forms.format_instant(due)}
        return Decision("delay", [], data)
    return Decision("send", reasons + [{"code": "delay_bound", "subject": time_forms.format_instant(due)}], None)


def delivered(record: dict, moment: datetime, captain: str) -> None:
    """Stamp a delivered routine-duties wake: record its time and return to `idle` until the next period."""
    ROUTINE_DUTIES.transition(record, "delivered", subject=captain)
    record["last_wake_at"] = time_forms.format_instant(moment)
    ROUTINE_DUTIES.transition(record, "idle", subject=captain)
