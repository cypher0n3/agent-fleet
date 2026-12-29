"""The pace result, kind agent-fleet-pace (docs/specs/fleet-budget.md, Check-In).

Written whole by `fleet-budget check-in`. Rules that tie fields together are checked by the tool, not here:
`flag` is the first of `flags` and present exactly when `flags` is not empty; `used` is absent when the pool has
never had a readable reading and is never taken as 0; `window` is absent with no readable reading and
`expected_hours` when the pool has no `window_hours`; `target`, `due`, `day_target`, `mark`, and `pace` are absent
when the pool has no line, and an amount pool with no active `target` or `cap` has no day line, mark, pace,
`behind_pace` or `over_pace` flags, or projections; `late_start` is present when S came from a `day_start`
reading over 15 minutes after B; `rate_per_hour` and `projected` are absent without a projection, and
`projection: unknown` (baseline under one hour) leaves both absent; `exhausts_at` is present only when the high
projection reaches 100 before `resets_at`; `baseline_hours` is present when the baseline is under three hours;
`shared` and `note` are present together on a shared pool; `budget` and `thresholds` are on an amount pool,
`thresholds` empty when there is no budget; `stop_pending` marks a pool at or past D whose `stop` marker is unset;
an alert's `at` is the book alert's `created_at`.
"""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from .budget_records import BudgetRecord
from .budget_watch import AlertKind, AlertState, SendOutcome
from .common import Instant, Record, RefName, Text

Flag = Literal["over_pace", "behind_pace", "reset_mismatch", "stale", "unknown", "early_reset", "stop_pending"]
Verdict = Literal["projected_over", "projected_miss", "on_track"]
Reason = Literal["stale", "no_reading", "command_failed", "command_timeout", "invalid_output"]


class Window(Record):
    state: Literal["pending-start", "started"]
    start: Instant
    resets_at: Instant
    read_at: Instant
    length_hours: float
    expected_hours: float | None = None
    drift: Literal["mismatch", "moved", "none"]
    early_reset: bool


class Rate(Record):
    low: float = Field(ge=0)
    high: float = Field(ge=0)


class Projection(Record):
    low: float
    high: float
    verdict: Verdict


class Projected(Record):
    day: Projection
    window: Projection


class LastWindow(Record):
    at: Instant
    used: float = Field(ge=0)
    target: float = Field(ge=0)
    short: float = Field(ge=0)


class FreeResets(Record):
    available: int | None = Field(None, ge=0)
    applicable: bool | None = None
    expires_at: Instant | None = None


class Threshold(Record):
    percent: float
    amount: float


class PoolEntry(Record):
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
    shared: Literal[True] | None = None
    note: Literal["usage includes use outside the fleet"] | None = None
    budget: float | None = None
    thresholds: list[Threshold] | None = None


class TodayRecipient(Record):
    recipient: Text
    outcome: SendOutcome


class TodayAlert(Record):
    at: Instant
    kind: AlertKind
    pool: Text
    text: str
    state: AlertState
    recipients: list[TodayRecipient]


class PaceFile(Record):
    """The whole file."""

    schema_: Literal[1] = Field(alias="schema")
    kind: Literal["agent-fleet-pace"]
    generated_at: Instant
    records: list[BudgetRecord]
    pools: list[PoolEntry]
    alerts_today: list[TodayAlert]
