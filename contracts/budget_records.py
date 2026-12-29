"""The budget record store, kind agent-fleet-budget-records (docs/specs/fleet-budget.md, Budget Records).

Rules that tie fields together are checked by the tool, not here: `value` is required for every type but `hold`;
`day` only on a `day_target`; `until` on a `grant`; `stop_scope` only on a `cap`; `target`, `day_target`, `cap`,
`ceiling`, and `warn` take only the `fleet` scope key; `set_by.pane` is `HERDR_PANE_ID` and absent outside herdr
(the spec writes null; the schema subset allows no null). An id is `<pool>-<type>-<compact local time of
set_at>`, with `-2`, `-3` for a clash.
"""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import Field

from .common import Date, Instant, Record, Text

Due = Annotated[str, Field(pattern=r"^(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}[+-]\d{2}:\d{2}|start\+\d+h)$",
                           description="A local-offset instant or `start+<hours>h`.")]


class Scope(Record):
    agent: Text | None = None
    model: list[Text] | None = None
    effort: Text | None = None
    fleet: Text | None = None


class Source(Record):
    text: Text | None = None
    date: Date | None = None


class SetBy(Record):
    address: Text
    role: Literal["quartermaster", "admiral", "operator"]
    pane: Text | None = None


class BudgetRecord(Record):
    id: Text
    pool: Text
    type: Literal["target", "ceiling", "day_target", "cap", "grant", "hold", "cost_hint", "warn"]
    value: float | None = None
    scope: Scope | None = None
    until: Instant | None = None
    due: Due | None = None
    day: Date | None = None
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
