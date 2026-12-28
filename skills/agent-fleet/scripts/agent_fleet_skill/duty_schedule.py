"""When a scheduled duty is due, and which role holds it.

Satisfies docs/specs/agent-fleet.md#fleet-monitor-daemon (a duty with `every_minutes` is due that long after its last
wake; a duty with `at` times is due when the most recent occurrence of any of them at or before now, on whatever day
it falls, came after its last wake, so a duty missed across midnight still fires; an `at` time is local wall-clock
time, so a time the spring change skips fires just after the gap and a time the autumn change repeats fires on its
first pass only) and docs/specs/agent-fleet.md#optional-hierarchy-and-role-resolution (the `status-note` duty goes to
the admiral, other duties to the quartermaster when one is configured, else to the admiral).

A duty that was never woken is due at once when it has `every_minutes`, and after its first occurrence since `since`
(the time the state file was created) when it has `at` times.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from pathlib import Path

STATUS_NOTE = "status-note"


@dataclass(frozen=True)
class Duty:
    """One scheduled duty: its name, cadence, result file, and the age past which the file is stale."""

    name: str
    result_file: Path
    max_age_minutes: int
    every_minutes: int | None = None
    at: tuple[str, ...] = ()


def clock_time(text: str) -> time:
    """Return the time of an `HH:MM` text; a text that is not one raises `ValueError`."""
    hour, separator, minute = text.partition(":")
    if separator != ":" or len(hour) != 2 or len(minute) != 2 or not (hour + minute).isdigit():
        raise ValueError(f"{text!r} is not HH:MM")
    return time(int(hour), int(minute))


def _occurrence(day: date, text: str) -> datetime:
    """Return the instant of the local wall-clock `text` on `day`: the first pass of a repeated time, and the instant
    just after the gap for a time the spring change skips."""
    naive = datetime.combine(day, clock_time(text))
    first = naive.astimezone()
    if first.replace(tzinfo=None) == naive:
        return first
    return max(first, naive.replace(fold=1).astimezone())


def latest_at(duty: Duty, now: datetime) -> datetime | None:
    """Return the most recent occurrence of the duty's `at` times at or before `now`, if any."""
    today = now.astimezone().date()
    found = [moment for day in (today, today - timedelta(days=1)) for text in duty.at
             if (moment := _occurrence(day, text)) <= now]
    return max(found, default=None)


def due(duty: Duty, last: datetime | None, since: datetime, now: datetime) -> bool:
    """Return True when the duty is due: `last` is its last wake, `since` the floor for one never woken."""
    if duty.every_minutes is not None:
        return now >= (since if last is None else last + timedelta(minutes=duty.every_minutes))
    latest = latest_at(duty, now)
    return latest is not None and latest > (since if last is None else last)


def in_quiet(quiet: tuple[str, str] | None, now: datetime) -> bool:
    """Return True when the local time of `now` is inside the quiet hours; an overnight span wraps midnight."""
    if quiet is None:
        return False
    start, end = clock_time(quiet[0]), clock_time(quiet[1])
    moment = now.astimezone().time().replace(second=0, microsecond=0)
    return start <= moment < end if start <= end else moment >= start or moment < end


def scope_of(duty: Duty, holders: dict) -> tuple[str, str] | None:
    """Return the `(scope, holder name)` that holds the duty, or None when no role is configured for it.

    `scope` is `admiral_duty` for the `status-note` duty and `duty` for the resource duties.
    """
    if duty.name == STATUS_NOTE:
        return ("admiral_duty", holders["admiral"].name) if "admiral" in holders else None
    holder = holders.get("quartermaster") or holders.get("admiral")
    return None if holder is None else ("duty", holder.name)
