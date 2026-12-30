"""The pace result, kind agent-fleet-pace (docs/specs/fleet-budget.md, Check-In).

Written whole by `fleet-budget check-in`. Rules that tie fields together are checked by the tool, not here:
`flag` is the first of `flags` and present exactly when `flags` is not empty; `used` is absent when the pool has
never had a readable reading and is never taken as 0; `window` is absent with no readable reading; `target`, `due`, \
`day_target`, `mark`, and `pace` are absent
when the pool has no line, and an amount pool with no active `target` or `cap` has no day line, mark, pace,
`behind_pace` or `over_pace` flags, or projections; `late_start` is present when S came from a `day_start`
reading over 15 minutes after B; `rate_per_hour` and `projected` are absent without a projection, and
`projection: unknown` (baseline under one hour) leaves both absent; `exhausts_at` is present only when the high
projection reaches 100 before `resets_at`; `baseline_hours` is present when the baseline is under three hours;
`shared` and `note` are present together on a shared pool; `budget` and `thresholds` are on an amount pool,
`thresholds` empty when there is no budget; `stop_pending` marks a pool at or past D whose `stop` marker is unset;
`near_full` marks a percent pool at or past 99 or whose high projection reaches 100 before `resets_at`, while no
reading of the window has shown a free reset used; `reset_unplanned` marks a pool with `resets_available` above 0
and no active `reset_plan`; `reset_plan` is present with an active `reset_plan` record; `carried` is present only
when above 0; `planned` is true when a `reset_plan` is active.
"""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from .budget_records import BudgetRecord, Source
from .common import Instant, LastWindow, Record, RefName

Flag = Literal[
    "over_pace", "behind_pace", "reset_mismatch", "stale", "unknown", "early_reset", "stop_pending", "near_full",
    "reset_unplanned",
]
Verdict = Literal["projected_over", "projected_miss", "on_track"]
Reason = Literal["stale", "no_reading", "command_failed", "command_timeout", "invalid_output"]


class Window(Record):
    """The window of a pool: its state, start, reset time, length, and drift."""

    state: Literal["pending-start", "started"]
    start: Instant
    resets_at: Instant
    read_at: Instant
    length_hours: float
    drift: Literal["moved", "none"]
    early_reset: bool


class Rate(Record):
    """A low and a high rate of use."""

    low: float = Field(ge=0)
    high: float = Field(ge=0)


class Projection(Record):
    """A low and a high projection of use with its verdict."""

    low: float
    high: float
    verdict: Verdict


class Projected(Record):
    """The projections for the day and for the window."""

    day: Projection
    window: Projection


class FreeResets(Record):
    """The free resets of a pool: how many are available, when one expires, and whether one is planned."""

    available: int | None = Field(None, ge=0)
    applicable: bool | None = None
    expires_at: Instant | None = None
    planned: bool | None = None


class ResetPlan(Record):
    """A planned reset: when, from what source, and whether it is overdue."""

    reset_at: Instant
    source: Source
    overdue: bool


class Threshold(Record):
    """An alert threshold as a percent and an amount."""

    percent: float
    amount: float


class PoolEntry(Record):
    """The pace of one pool: its status, unit, flags, and use."""

    pool: RefName
    status: Literal["ok", "stale", "unknown"]
    unit: Literal["percent", "amount"]
    flags: list[Flag]
    flag: Flag | None = None
    used: float | None = Field(None, ge=0)
    age_seconds: float | None = Field(None, ge=0)
    reason: Reason | None = None
    window: Window | None = None
    target: float | None = None
    due: Instant | None = None
    day_target: float | None = None
    mark: float | None = None
    pace: Literal["on the mark", "over", "behind"] | None = None
    late_start: Literal[True] | None = None
    rate_per_hour: Rate | None = None
    projected: Projected | None = None
    exhausts_at: Instant | None = None
    baseline_hours: float | None = None
    projection: Literal["unknown"] | None = None
    last_window: LastWindow | None = None
    free_resets: FreeResets | None = None
    reset_plan: ResetPlan | None = None
    carried: float | None = Field(None, ge=0)
    shared: Literal[True] | None = None
    note: Literal["usage includes use outside the fleet"] | None = None
    budget: float | None = None
    thresholds: list[Threshold] | None = None


class PaceFile(Record):
    """The whole file."""

    schema_: Literal[1] = Field(alias="schema")
    kind: Literal["agent-fleet-pace"]
    generated_at: Instant
    records: list[BudgetRecord]
    pools: list[PoolEntry]
