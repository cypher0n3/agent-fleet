"""One pool as the check-in, the watch, and the `day_target` check see it: its status, window, lines, and pace.

Satisfies R-FLEET-111 (one function computes a pool's lines for every reader), R-FLEET-188 and R-FLEET-189 (the
effective target, its due time, and the window in force when a drift lasts), R-FLEET-205 (a pool that is unknown or
stale is still listed, with its marker and its last usage), and docs/specs/fleet-budget.md#check-in (the pool entry,
its flags, and the amount-pool rules).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from agent_fleet_lib import time_forms

from . import budget_lines, budget_readings, budget_records, budget_windows
from .budget_policy import Budget, Pool


@dataclass(frozen=True)
class Inputs:
    """What a pool's lines are computed from: the stored readings, the watch sample, the records, and the fleet."""

    budget: Budget
    records: list[dict]
    readings: dict | None
    sample: dict | None
    fleet: str


@dataclass(frozen=True)
class View:
    """A pool's lines at one time: `entry` is its check-in entry and the rest feeds the watch."""

    pool: Pool
    entry: dict
    used: float | None = None
    target: float | None = None
    cap: float | None = None
    line: budget_lines.DayLine | None = None
    window: tuple[datetime, datetime] | None = None


def _samples(readings: dict) -> list[budget_lines.Sample]:
    recent = readings["recent"]
    return [budget_lines.Sample(time_forms.parse(item["read_at"]), budget_readings.spent(item, recent))
            for item in recent]


def _day_start(readings: dict) -> budget_lines.DayStart | None:
    first = readings["day_start"]
    if first is None:
        return None
    return budget_lines.DayStart(budget_readings.spent(first, readings["recent"]), time_forms.parse(first["read_at"]))


def _day_target(records: list[dict], pool: str, fleet: str, now: datetime) -> float | None:
    today = now.astimezone().date().isoformat()
    for record in budget_records.active(records, now):
        if (record["pool"], record["type"], record.get("day")) == (pool, "day_target", today) and \
                budget_records.scope_matches(record, fleet=fleet):
            return record["value"]
    return None


def _flags(view_pool: Pool, used: float, mark: float, target: float, inputs: Inputs, ceiling: bool) -> list[str]:
    tuning = inputs.budget.tuning
    scale = 1.0 if view_pool.unit == "percent" else target / 100
    return budget_lines.pace_flags(used, mark, inputs.budget.over_pace_percent, tuning.behind_pace_percent, ceiling,
                                   scale)


def _paced(pool: Pool, inputs: Inputs, now: datetime, used: float, window: tuple[str, str],
           target: float) -> tuple[budget_lines.DayLine, dict]:
    """Return the day line and the pace fields of the entry for a pool that has a target."""
    stored = inputs.readings
    record = budget_records.effective_target(inputs.records, pool, inputs.fleet, now)[1]
    start, resets = time_forms.parse(window[0]), time_forms.parse(window[1])
    aim = budget_lines.aim_time(None if record is None else record.get("due"), start, resets)
    quiet = budget_lines.Quiet(inputs.budget.quiet_hours, inputs.budget.tuning.quiet_days)
    day = _day_target(inputs.records, pool.name, inputs.fleet, now)
    line = budget_lines.day_line(target, now, (start, resets), _day_start(stored), aim, quiet, day)
    mark = line.mark_at(now)
    cap = budget_records.pick(inputs.records, pool.name, "cap", now, inputs.fleet)
    limit = 100 if cap is None and pool.unit == "percent" else (target if cap is None else cap["value"])
    entry = {"due": None if record is None else record.get("due"), "day_target": round(line.target, 2),
             "mark": round(mark, 2), "pace": budget_lines.pace_word(used, mark),
             "flags": _flags(pool, used, mark, target, inputs, bool(record and record["type"] == "ceiling"))}
    if line.late_start:
        entry["late_start"] = True
    entry.update(budget_lines.projection(_samples(stored), used, now, pool.meter.step,
                                         (line.end, resets), (line.target, target), line.begin, limit))
    return line, entry


def view(pool: Pool, inputs: Inputs, now: datetime) -> View:
    """Return the pool's view: `entry` has the status, the window, and when there is a target, its lines."""
    status = budget_readings.status(inputs.readings, inputs.sample, pool.meter.max_age_seconds, now)
    entry: dict = {"pool": pool.name, **status}
    if pool.shared:
        entry.update(shared=True, note="usage includes use outside the fleet")
    stored = inputs.readings or {}
    reading = stored.get("latest_ok")
    if status["status"] != "ok" or reading is None:
        entry["flags"] = [status["status"]]
        return View(pool, entry, status.get("used"))
    used = budget_readings.spent(reading, stored["recent"])
    entry["used"] = used
    start, resets = budget_windows.in_force(reading, stored["last_no_drift"], pool.window_hours, now)
    window = budget_windows.window_object(pool.name, reading, pool.window_hours)
    entry["window"] = {"state": window["state"], "start": start, "resets_at": resets, "drift": window["drift"]}
    flags = ["early_reset"] if window["early_reset"] else []
    if window["drift"] == "mismatch":
        flags.append("reset_mismatch")
    target = budget_records.effective_target(inputs.records, pool, inputs.fleet, now)[0]
    cap = budget_records.pick(inputs.records, pool.name, "cap", now, inputs.fleet)
    entry["target"] = target
    line = None
    if target is not None:
        line, paced = _paced(pool, inputs, now, used, (start, resets), target)
        entry.update({**paced, "flags": [*paced["flags"], *flags]})
    else:
        entry["flags"] = flags
    if any(name in reading for name in ("free_resets", "applicable", "free_expires")):
        entry["free_resets"] = {"available": reading.get("free_resets"), "applicable": reading.get("applicable"),
                                "expires_at": reading.get("free_expires")}
    return View(pool, entry, used, target, None if cap is None else cap["value"], line,
                (time_forms.parse(start), time_forms.parse(resets)))
