"""The event writer the budget and notifier tools write their history through.

Satisfies R-STATE-026 (events are history and are never read back) and R-FMT-004 (every event goes through the event
log writer, which checks its name and its `data` keys against the closed list).
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from datetime import datetime

from . import event_writer

Audit = Callable[..., None]
SUBJECT_KEYS = ("pool", "id", "key", "recipient", "component", "backend")


def subject_of(event: str, data: Mapping) -> str:
    """Return the entry's subject: the first of the pool, id, key, recipient, or component, else the event name."""
    for key in SUBJECT_KEYS:
        if isinstance(data.get(key), str):
            return data[key]
    return event


def writer(environ: Mapping[str, str], fleet: str, clock: Callable[[], datetime], actor: str | None = None) -> Audit:
    """Return a function `audit(event, data, detail=None)` that appends one event to the fleet's log."""
    def audit(event: str, data: dict, detail: str | None = None) -> None:
        event_writer.record(environ, fleet, clock(), (event, subject_of(event, data), actor), data, detail)

    return audit
