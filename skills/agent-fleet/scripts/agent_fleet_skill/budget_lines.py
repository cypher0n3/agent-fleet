"""The lines a pool is paced by: the day's target, the mark, the pace flags, and the projections.

Satisfies R-FLEET-188 and R-FLEET-191 (a due time and a `day_target` shape the line), R-FLEET-111 (one module computes
the lines for the watch, the check-in, and the gate, so no two of them can disagree), and
docs/specs/fleet-budget.md#lines-and-projections (day lines, the midnight rebase, quiet hours and quiet days as
zero-weight time, the pace words and flags, the three-hour projection range).

Every function is pure: it is given the numbers, the times, and the quiet hours, and reads nothing else.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

from agent_fleet_lib import time_forms

LATE_START = timedelta(minutes=15)
PROJECTION_HOURS = 3
HOUR = timedelta(hours=1)


@dataclass(frozen=True)
class Quiet:
    """The hours and dates the pool is not expected to spend in: a daily window and whole dates."""

    hours: tuple[str, str] | None = None
    days: tuple[str, ...] = ()


def _clock(text: str) -> time:
    return time(int(text[:2]), int(text[3:]))


def _overlap(first: tuple[datetime, datetime], second: tuple[datetime, datetime]) -> float:
    start, end = max(first[0], second[0]), min(first[1], second[1])
    return max((end - start).total_seconds(), 0.0)


def _quiet_spans(day: date, quiet: Quiet) -> list[tuple[datetime, datetime]]:
    """Return the quiet-hours spans of one local date as naive datetimes; a window past midnight is two spans."""
    if quiet.hours is None:
        return []
    start, end = (datetime.combine(day, _clock(item)) for item in quiet.hours)
    midnight = datetime.combine(day, time())
    if start <= end:
        return [(start, end)]
    return [(midnight, end), (start, midnight + timedelta(days=1))]


def waking_hours(begin: datetime, end: datetime, quiet: Quiet, plain: bool = False) -> float:
    """Return the hours from `begin` to `end` less the quiet hours and whole quiet days; 0 for an empty interval.

    `plain` returns the plain length, for a span that has no waking time at all.
    """
    if end <= begin:
        return 0.0
    first, last = begin.astimezone().replace(tzinfo=None), end.astimezone().replace(tzinfo=None)
    if plain:
        return (last - first).total_seconds() / 3600
    seconds, day = 0.0, first.date()
    while day <= last.date():
        span = (max(first, datetime.combine(day, time())), min(last, datetime.combine(day, time()) + timedelta(days=1)))
        if day.isoformat() not in quiet.days:
            length = max((span[1] - span[0]).total_seconds(), 0.0)
            seconds += length - sum(_overlap(span, item) for item in _quiet_spans(day, quiet))
        day += timedelta(days=1)
    return seconds / 3600


def _midnight(moment: datetime, days: int = 0) -> datetime:
    local = moment.astimezone()
    return datetime.combine(local.date() + timedelta(days=days), time(), tzinfo=local.tzinfo)


@dataclass(frozen=True)
class DayStart:
    """The pool's first reading of the local day: its usage and when it was read."""

    used: float
    read_at: datetime


@dataclass(frozen=True)
class DayLine:
    """One day's line: the day's start value S, target D, bounds B, E, and the aim P, and how it was reached."""

    span: tuple[datetime, datetime]
    aim: datetime
    start_value: float
    target: float
    late_start: bool
    quiet: Quiet
    plain: bool

    @property
    def begin(self) -> datetime:
        """The start of the day or of the window, whichever is later."""
        return self.span[0]

    @property
    def end(self) -> datetime:
        """The end of the day or of the window, whichever is earlier."""
        return self.span[1]

    def mark_at(self, now: datetime) -> float:
        """Return the usage the pool should have reached by `now`, limited to the day's target."""
        if self.begin >= self.aim:
            return self.target
        length = waking_hours(self.begin, min(self.end, self.aim), self.quiet, self.plain)
        if length <= 0:
            return self.target
        done = waking_hours(self.begin, now, self.quiet, self.plain)
        return min(self.start_value + (self.target - self.start_value) * done / length, self.target)


def aim_time(due: str | None, start: datetime, resets: datetime) -> datetime:
    """Return the time the target should be reached: the due time, or `resets` when there is none or it is later."""
    if due is None:
        return resets
    given = start + timedelta(hours=int(due[len("start+"):-1])) if due.startswith("start+") else time_forms.parse(due)
    return min(given, resets)


def day_line(target: float, now: datetime, window: tuple[datetime, datetime], first: DayStart | None,
             aim: datetime, quiet: Quiet, day_target: float | None = None) -> DayLine:
    """Compute the day's line for a pool with the effective target `target` and the window in force `window`.

    `first` is the pool's `day_start` reading, `aim` its aim (`aim_time`), and `day_target` an active record's value.
    """
    start, resets = window
    begin = max(_midnight(now), start)
    end = min(_midnight(now, 1), resets)
    at_start = begin == start
    value = 0.0 if at_start else (first.used if first else 0.0)
    late = not at_start and first is not None and first.read_at - begin > LATE_START
    plain = waking_hours(begin, aim, quiet) <= 0
    whole = waking_hours(begin, aim, quiet, plain)
    if begin >= aim or value >= target or whole <= 0:
        goal = target
    else:
        goal = value + (target - value) * waking_hours(begin, min(end, aim), quiet, plain) / whole
    return DayLine((begin, end), aim, value, goal if day_target is None else day_target, late, quiet, plain)


def pace_word(used: float, mark: float) -> str:
    """Return `on the mark` within 1 point, `over` above it, `behind` below it."""
    if abs(used - mark) <= 1:
        return "on the mark"
    return "over" if used > mark else "behind"


def pace_flags(used: float, mark: float, over: float, behind: float, ceiling: bool = False,
               scale: float = 1.0) -> list[str]:
    """Return `over_pace` and `behind_pace` against the thresholds, which take `scale` for a share of a target.

    An active ceiling never raises `behind_pace`.
    """
    flags = []
    if used - mark > over * scale:
        flags.append("over_pace")
    if not ceiling and mark - used > behind * scale:
        flags.append("behind_pace")
    return flags


@dataclass(frozen=True)
class Sample:
    """A stored reading's time and the usage it showed."""

    read_at: datetime
    used: float


def _baseline(recent: list[Sample], now: datetime, day_begin: datetime) -> Sample | None:
    ago = now - timedelta(hours=PROJECTION_HOURS)
    old = [item for item in recent if item.read_at <= ago]
    if old:
        return max(old, key=lambda item: item.read_at)
    today = [item for item in recent if day_begin <= item.read_at < now]
    return min(today, key=lambda item: item.read_at, default=None)


def projection(recent: list[Sample], used: float, now: datetime, step: float,
               frame: tuple[datetime, datetime, datetime], lines: tuple[float, float], limit: float = 100) -> dict:
    """Return the usage range at the day's end and at `resets_at`, from the rate over the last three hours.

    `frame` is the day's start, E, and `resets_at`, `lines` is D and T, and `limit` is where the pool is
    exhausted (100, or the cap).
    A baseline under three hours long states `baseline_hours`, and one under one hour gives
    `projection: unknown`.
    """
    day_begin, *ends = frame
    base = _baseline(recent, now, day_begin)
    hours = 0.0 if base is None else (now - base.read_at).total_seconds() / 3600
    if base is None or hours < 1:
        return {"projection": "unknown"}
    rise = used - base.used
    low, high = max((rise - step) / hours, 0.0), max((rise + step) / hours, 0.0)
    result: dict = {"rate_per_hour": {"low": round(low, 3), "high": round(high, 3)}}
    if hours < PROJECTION_HOURS:
        result["baseline_hours"] = round(hours, 2)
    spans = [max((moment - now).total_seconds() / 3600, 0.0) for moment in ends]
    ranges = [(used + low * hours_left, used + step + high * hours_left) for hours_left in spans]
    result["projected"] = {"low": round(ranges[1][0], 2), "high": round(ranges[1][1], 2)}
    result["projected_day"] = {"low": round(ranges[0][0], 2), "high": round(ranges[0][1], 2)}
    result["verdict"] = _verdict(ranges[0], lines[0])
    if high > 0 and used + step < limit:
        reaches = now + timedelta(hours=(limit - used - step) / high)
        if reaches < ends[1]:
            result["exhausts_at"] = time_forms.format_instant(reaches)
    return result


def _verdict(spread: tuple[float, float], line: float) -> str:
    if spread[0] > line:
        return "projected_over"
    return "projected_miss" if spread[1] < line else "on_track"
