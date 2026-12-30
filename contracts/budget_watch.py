"""The budget watch state, kind agent-fleet-budget-watch (docs/specs/fleet-budget.md, Watch State).

The file holds no alert text and no delivery record. Rules that tie fields together are checked by the tool, not
here: `markers` hold only today and yesterday; `window` on a marker is absent for a once-per-day type; `at` is set
on a `reset_used` marker only; `used` is the amount spent for an amount pool; `carried` is kept only while the
effective target is above 100; an absent `down` reads as not down and an absent `failures` as 0. A map key cannot
be pattern-checked in the schema subset.
"""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from .common import Date, Instant, LastWindow, Record

MarkerType = Literal["stop", "breach", "floor", "amount", "amount_warn", "amount_stop", "spill", "early_reset",
                     "near_full", "full", "reset_available", "reset_overdue", "reset_expiring", "meter_stale",
                     "meter_unknown", "meter_recovered", "reset_used"]


class Window(Record):
    """The window in force."""

    start: Instant
    resets_at: Instant


class SampleWindow(Window):
    """The window of a sample, with whether it has started."""

    state: Literal["pending-start", "started"]


class Sample(Record):
    """The last reading of a pool: the amount used, when it was read, and its window."""

    used: float = Field(ge=0)
    read_at: Instant
    window: SampleWindow
    target: float | None = None
    day_target: float | None = None
    carried: float | None = Field(None, ge=0)


class Marker(Record):
    """A record that an alert of one type was sent on one day."""

    type: MarkerType
    day: Date
    window: Window | None = None
    line: float | None = None
    at: Instant | None = None


class PoolState(Record):
    """The watch state of one pool: its last sample, last window, health, and markers."""

    last_run: Instant | None = None
    last_sample: Sample | None = None
    last_window: LastWindow | None = None
    down: Literal[True] | None = None
    failures: int | None = Field(None, ge=0)
    markers: list[Marker] | None = None


class BudgetWatchFile(Record):
    """The whole file."""

    schema_: Literal[1] = Field(alias="schema")
    kind: Literal["agent-fleet-budget-watch"]
    pools: dict[str, PoolState]
