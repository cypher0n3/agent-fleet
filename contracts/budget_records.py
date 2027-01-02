"""The budget record store, kind agent-fleet-budget-records (docs/specs/fleet-budget.md, Budget Records).

State, written only by `add` and `end`, under `$XDG_STATE_HOME` with the quartermaster's state.
Rules that tie fields together are checked by the tool, not here: `value` is required for every type but `hold` and
`reset_plan`; `day` only on a `day_target`; `until` on a `grant`; `reset_at` (in the future when set) and
`source.text` on a `reset_plan`, a percent pool only; `stop_scope` only on a `cap`; `target`, `day_target`, `cap`,
`ceiling`, `warn`, and `reset_plan` take only the `fleet` scope key; a `target` or `ceiling` above 100 is refused
on an amount pool and a `money` pool and never set by a quartermaster call; a `reset_plan` is also closed once a
reading shows the reset used after its `set_at`. An id is `<pool>-<type>-<compact local time of
set_at>`, with `-2`, `-3` for a clash.
"""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import Field

from .common import Date, Instant, Record, Text

Due = Annotated[str, Field(pattern=r"^(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}[+-]\d{2}:\d{2}|start\+\d+h)$",
                           description="A local-offset instant or `start+<hours>h`.")]


class Scope(Record):
    """What a budget record applies to: an agent, a model, an effort, or a fleet."""

    agent: Text | None = None
    model: list[Text] | None = None
    effort: Text | None = None
    fleet: Text | None = None


class Source(Record):
    """The words and date that a budget record came from."""

    text: Text | None = None
    date: Date | None = None


class SetBy(Record):
    """Who set a budget record: an address, a role, and a pane."""

    address: Text
    role: Literal["quartermaster", "admiral", "operator"]
    pane: Text | None = None


class BudgetRecord(Record):
    """One budget record: a value of a type for a pool, with its scope, source, and end date."""

    id: Text
    pool: Text
    type: Literal["target", "ceiling", "day_target", "cap", "grant", "hold", "cost_hint", "warn", "reset_plan"]
    value: float | None = None
    scope: Scope | None = None
    until: Instant | None = None
    due: Due | None = None
    day: Date | None = None
    reset_at: Instant | None = None
    source: Source | None = None
    set_by: SetBy
    set_at: Instant
    supersedes: Text | None = None
    stop_scope: Literal["all"] | None = None


class BudgetRecordsFile(Record):
    """The whole file."""

    schema_: Literal[1] = Field(alias="schema")
    kind: Literal["agent-fleet-budget-records"]
    records: list[BudgetRecord]
