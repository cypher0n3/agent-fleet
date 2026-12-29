"""The event log, kind agent-fleet-event-log (docs/specs/fleet-monitor.md, Monitor State).

`event` is a name from `event_names` of `agent-fleet-lib/assets/closed-lists.yaml`, which also states each event's
required and optional `data` keys; the writer refuses an unnamed `data` key, folds line breaks, and refuses an
empty `detail` where one is required. `data` holds typed values; `detail` is free text and is never read. A
number is any JSON number.
"""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from .common import Instant, Record, Scalar, Text


class Event(Record):
    at: Instant
    event: Text
    subject: Text | None = None
    actor: Text | None = None
    data: dict[str, Scalar] | None = None
    detail: str | None = None


class EventLogFile(Record):
    """The whole file."""

    schema_: Literal[1] = Field(alias="schema")
    kind: Literal["agent-fleet-event-log"]
    events: list[Event]
