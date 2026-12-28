"""A pool's window: its state, drift, early reset, the window in force, and the window mark.

Satisfies R-FLEET-106 (the window carries the vendor's reset: `start`, `resets_at`, the expected and reported
length, `drift` from the closed list `none`, `moved`, `mismatch`, and `early_reset` as its own field), R-FLEET-189
(a drift never leaves a pool without a line: the window in force is the last drift-free one, then the pool's own
length), R-FLEET-204 (a window that has just started is `pending-start`), and the window mark of the gate
(docs/specs/fleet-budget.md#window-mark-for-the-gate). Every function here is pure: it takes readings and times and
returns values, and reads no file.
"""

from __future__ import annotations

from datetime import datetime, timedelta

from agent_fleet_lib import time_forms

HOUR = timedelta(hours=1)
PENDING_START = timedelta(minutes=15)


def _hours(span: timedelta) -> float:
    return span.total_seconds() / 3600


def tolerance(window_hours: float | None, length_hours: float) -> timedelta:
    """Return one hour, or a tenth of `window_hours` when that is less, or of the reported length without one."""
    basis = window_hours if window_hours is not None else length_hours
    return min(HOUR, timedelta(hours=basis / 10))


def same_time(left: str, right: str, within: timedelta) -> bool:
    """Whether two stored times differ by no more than `within`, so a vendor that computes them anew is steady."""
    return abs(time_forms.parse(left) - time_forms.parse(right)) <= within


def state(used: float, start: str, read_at: str) -> str:
    """Return `pending-start` when usage is 0 and the start is at most 15 minutes before the read, else `started`."""
    age = time_forms.parse(read_at) - time_forms.parse(start)
    return "pending-start" if used <= 0 and age <= PENDING_START else "started"


def early_reset(reading: dict, previous: dict | None, within: timedelta) -> bool:
    """Whether the window started later than the previous one by more than `within` while the read was early."""
    if previous is None:
        return False
    later = time_forms.parse(reading["start"]) - time_forms.parse(previous["start"]) > within
    early = time_forms.parse(previous["resets"]) - time_forms.parse(reading["read_at"]) > within
    return later and early


def drift(reading: dict, previous: dict | None, window_hours: float | None, within: timedelta) -> str:
    """Return `mismatch`, `moved`, or `none`: the first that holds, and `none` for a pending window."""
    if state(reading["used"], reading["start"], reading["read_at"]) == "pending-start":
        return "none"
    start, resets = time_forms.parse(reading["start"]), time_forms.parse(reading["resets"])
    if window_hours is not None and abs(_hours(resets - start) - window_hours) > _hours(within):
        return "mismatch"
    if previous is not None and not same_time(reading["resets"], previous["resets"], within) \
            and same_time(reading["start"], previous["start"], within):
        return "moved"
    return "none"


def annotate(reading: dict, previous: dict | None, window_hours: float | None) -> dict:
    """Return the reading with its `drift` and `early_reset` set against the previous settled reading."""
    length = _hours(time_forms.parse(reading["resets"]) - time_forms.parse(reading["start"]))
    within = tolerance(window_hours, length)
    return {**reading, "drift": drift(reading, previous, window_hours, within),
            "early_reset": early_reset(reading, previous, within)}


def window_object(pool: str, reading: dict, window_hours: float | None) -> dict:
    """Return the window object `window POOL` prints, from a readable reading that carries its drift."""
    start, resets = time_forms.parse(reading["start"]), time_forms.parse(reading["resets"])
    return {"pool": pool, "state": state(reading["used"], reading["start"], reading["read_at"]),
            "start": reading["start"], "resets_at": reading["resets"], "length_hours": _hours(resets - start),
            "expected_hours": window_hours, "read_at": reading["read_at"], "drift": reading["drift"],
            "early_reset": reading["early_reset"]}


def in_force(reading: dict, last_no_drift: dict | None, window_hours: float | None,
             now: datetime) -> tuple[str, str]:
    """Return the `(start, resets)` of the window in force: the reported one, or while it drifts the last good one."""
    if reading["drift"] == "none":
        return reading["start"], reading["resets"]
    if last_no_drift is not None and time_forms.parse(last_no_drift["resets"]) > now:
        return last_no_drift["start"], last_no_drift["resets"]
    if window_hours is None:
        return reading["start"], reading["resets"]
    resets = time_forms.parse(reading["resets"])
    return time_forms.format_instant(resets - timedelta(hours=window_hours)), reading["resets"]


def mark(target: float, start: str, resets: str, now: datetime) -> float:
    """Return the window mark, `target * (now - start) / (resets - start)` limited to 0 through `target`."""
    span = (time_forms.parse(resets) - time_forms.parse(start)).total_seconds()
    done = (now - time_forms.parse(start)).total_seconds()
    return min(max(target * done / span, 0.0), target)


def record(reading: dict) -> dict:
    """Return the window record `{start, resets, read_at, drift, early_reset}` of a readable reading (P-09)."""
    return {"start": reading["start"], "resets": reading["resets"], "read_at": reading["read_at"],
            "drift": reading["drift"], "early_reset": reading["early_reset"]}
