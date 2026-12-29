"""The budget watch state, kind agent-fleet-budget-watch (docs/specs/fleet-budget.md, Watch State).

Rules that tie fields together are checked by the tool, not here: `book` and `markers` hold only today and
yesterday; a marker's `kind` is one of the alert kinds that fire once (`stop`, `breach`, `floor`, `amount`,
`amount_warn`, `amount_stop`, `spill`, `early_reset`, `reset_usable`, `reset_expiring`, `meter_stale`,
`meter_unknown`, `meter_recovered`); `window` on a marker is absent for a once-per-day kind; `used` is the amount
spent for an amount pool; an absent `down` reads as not down and an absent `failures` as 0. A map key cannot be
pattern-checked in the schema subset.
"""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from .common import Date, Instant, Record, Text

AlertKind = Literal["stop", "breach", "floor", "jump", "amount", "amount_warn", "amount_stop", "spill",
                    "early_reset", "window_drift", "meter_down", "meter_up", "meter_stale", "meter_unknown",
                    "meter_recovered", "reset_usable", "reset_expiring"]
AlertState = Literal["pending", "partly_delivered", "delivered", "abandoned"]
SendOutcome = Literal["delivered", "queued", "blocked", "missing", "error"]


class Window(Record):
    """The window in force."""

    start: Instant
    resets_at: Instant


class SampleWindow(Window):
    state: Literal["pending-start", "started"]


class Sample(Record):
    used: float = Field(ge=0)
    read_at: Instant
    window: SampleWindow
    target: float | None = None
    day_target: float | None = None


class LastWindow(Record):
    at: Instant
    used: float = Field(ge=0)
    target: float = Field(ge=0)
    short: float = Field(ge=0)


class Recipient(Record):
    recipient: Text
    role: Literal["worker", "lead"]
    outcome: SendOutcome
    exit_code: int | None = None


class Alert(Record):
    kind: AlertKind
    day: Date
    created_at: Instant
    window: Window
    scope: Text | None = None
    line: float | None = None
    values: dict[str, float | str]
    text: str
    worker_text: str | None = None
    recipients: list[Recipient]
    steps_done: list[Literal["logged", "inbox"]]
    state: AlertState


class Marker(Record):
    kind: AlertKind
    day: Date
    window: Window | None = None
    line: float | None = None


class PoolState(Record):
    last_sample: Sample | None = None
    last_window: LastWindow | None = None
    down: Literal[True] | None = None
    failures: int | None = Field(None, ge=0)
    book: list[Alert] | None = None
    markers: list[Marker] | None = None


class BudgetWatchFile(Record):
    """The whole file."""

    schema_: Literal[1] = Field(alias="schema")
    kind: Literal["agent-fleet-budget-watch"]
    pools: dict[str, PoolState]
