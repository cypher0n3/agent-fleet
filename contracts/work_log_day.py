"""One day of the work log, kind agent-fleet-work-log-day (docs/specs/work-log.md, Storage and Entry).

The file stores neither its date nor its zone, so `meta` holds no `id` or `timezone`, and a file that does is
refused. An entry id is `W-` and a lowercase hex counter in digit pairs (`W-01`, ..., `W-ff`, `W-0100`) that restarts
each day. The tool checks: unique `id`; `meta.last_entry` (the bare hex counter, written quoted, never reduced) at
least the highest id;
timestamps in order and never decreasing; `recorded_at` present exactly when `historical` is.
"""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from .common import EntryId, HexId, Instant, Record, Text
from .todo import Ref


class Append(Record):
    """A later addition to an entry: its time, author, type, and text."""

    at: Instant
    by: Text
    type: Literal["result", "landed", "note"] | None = None
    text: Text


class Entry(Record):
    """One work log entry: its id, key, type, title, body, and agent."""

    id: EntryId
    key: Text | None = None
    type: Literal["done", "progress", "finding", "handoff", "note"]
    title: Text
    body: str | None = None
    agent: Text | None = None
    task: Text | None = None
    repos: list[Text] | None = None
    refs: list[Ref] | None = None
    created: Instant
    historical: Literal[True] | None = None
    recorded_at: Instant | None = None
    appends: list[Append] | None = None


class Meta(Record):
    """The day file's creation and update times and last entry counter."""

    created: Instant
    updated: Instant
    last_entry: HexId = Field(json_schema_extra={"x-id-counter": True},
                              description="The highest entry counter assigned in this day file; 00 before any.")


class WorkLogDayFile(Record):
    """The whole file."""

    schema_: Literal[1] = Field(alias="schema")
    kind: Literal["agent-fleet-work-log-day"]
    meta: Meta
    entries: list[Entry]
