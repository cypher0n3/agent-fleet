"""Store a pool's meter readings in the monitor state `readings` map, and tell whether a pool's reading is usable.

Satisfies R-FLEET-106 (every stored reading carries its window's `drift` and `early_reset`), R-FLEET-107 (a pool
whose newest reading is unreadable, or whose last readable one is older than `meter.max_age_seconds`, is
`unknown` or `stale` and never taken as zero), R-STATE-026 (the slots `latest`, `latest_ok`, `latest_live`,
`latest_settled`, `last_no_drift`, `day_start`, and `recent` are stored, and nothing is read from the event log),
R-FLEET-113 (a balance meter's reading is turned into the amount spent), R-STATE-015 (the `READING` states).

A reading is stored when its value differs from the stored `latest`, or when it is the first readable one of the
local day, or when the caller forces it, so the file is not written for every tick. Two window times that differ
by no more than the window tolerance are the same time.
"""

from __future__ import annotations

from datetime import datetime, timedelta

from agent_fleet_lib import time_forms
from agent_fleet_lib.machine_tables import READING

from . import budget_windows, owned_state

DAY = timedelta(hours=24)
_PLAIN = ("result", "type", "used", "error", "free_resets", "applicable", "free_expires")


def same_value(left: dict, right: dict, within: timedelta) -> bool:
    """Whether two readings say the same: equal fields, and window times within the tolerance."""
    if any(left.get(name) != right.get(name) for name in _PLAIN):
        return False
    if left["result"] == "unreadable":
        return True
    return all(budget_windows.same_time(left[name], right[name], within) for name in ("start", "resets"))


def _local_day(reading: dict) -> object:
    return time_forms.parse(reading["read_at"]).astimezone().date()


def _first_of_day(record: dict, reading: dict) -> bool:
    return record["day_start"] is None or _local_day(record["day_start"]) != _local_day(reading)


def store(readings: dict, pool: str, reading: dict, window_hours: float | None,
          force: bool = False) -> tuple[dict, bool]:
    """Store the reading in the pool's record of the `readings` map; return it as stored and whether it was.

    A readable reading is first given its window's `drift` and `early_reset` against the pool's
    `latest_settled` reading. It is stored when forced, when it differs from `latest`, or when it is the first
    readable one of the local day. `recent` keeps the stored readable readings of the last 24 hours.
    """
    record = readings.setdefault(pool, owned_state.empty_pool_readings())
    ok = reading["result"] == "ok"
    if ok:
        reading = budget_windows.annotate(reading, record["latest_settled"], window_hours)
        length = (time_forms.parse(reading["resets"]) - time_forms.parse(reading["start"])).total_seconds() / 3600
        within = budget_windows.tolerance(window_hours, length)
    else:
        within = budget_windows.HOUR
    latest = record["latest"]
    changed = latest is None or not same_value(latest, reading, within)
    first = ok and _first_of_day(record, reading)
    if not (force or changed or first):
        return reading, False
    record["latest"] = reading
    if not reading["dry_run"]:
        record["latest_live"] = reading
    if ok:
        record["latest_ok"] = reading
        if budget_windows.state(reading["used"], reading["start"], reading["read_at"]) == "started":
            record["latest_settled"] = reading
        if reading["drift"] == "none":
            record["last_no_drift"] = reading
        if first:
            record["day_start"] = reading
        cutoff = time_forms.parse(reading["read_at"]) - DAY
        record["recent"] = [item for item in record["recent"] if time_forms.parse(item["read_at"]) >= cutoff]
        record["recent"].append(reading)
    return reading, True


def spent(reading: dict, recent: list[dict]) -> float:
    """Return the amount a pool has spent: the reading's `used`, or for a balance the window's first balance less it."""
    if reading["type"] != "balance_amount":
        return reading["used"]
    within = budget_windows.HOUR
    same = [item for item in recent if item["type"] == "balance_amount"
            and budget_windows.same_time(item["start"], reading["start"], within)]
    return max(same[0]["used"] - reading["used"], 0) if same else 0


def status(record: dict | None, sample: dict | None, max_age_seconds: int, now: datetime) -> dict:
    """Return the pool's usability: `status` (`ok`, `stale`, or `unknown`), and when known its last `used` and age.

    The last readable reading is the newer of the record's `latest_ok` and the watch's `last_sample`, since a
    live watch tick moves the sample while it stores no reading for an unchanged value.
    """
    candidates = [item for item in ((record or {}).get("latest_ok"), sample) if item is not None]
    if not candidates:
        return {"status": READING.require_known("unknown"), "reason": "no reading"}
    last = max(candidates, key=lambda item: time_forms.parse(item["read_at"]))
    age = int((now - time_forms.parse(last["read_at"])).total_seconds())
    shown = {"used": last["used"], "age_seconds": age}
    newest = (record or {}).get("latest")
    if newest is not None and newest["result"] == "unreadable":
        return {"status": READING.require_known("unknown"), **shown, "reason": newest["error"]}
    if age > max_age_seconds:
        return {"status": READING.require_known("stale"), **shown,
                "reason": f"the last reading is older than {max_age_seconds} seconds"}
    return {"status": READING.require_known("ok"), **shown}
