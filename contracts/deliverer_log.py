"""The deliverer log, kind agent-fleet-deliverer-log (docs/specs/herdr.md, Retries and Saved Messages).

One file for every pane in the send state folder, append-only, read by people only. `detail` is a mapping of
typed values such as `message_id` and `reason`.
"""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from .common import Instant, Record, Scalar, Text


class DelivererRecord(Record):
    at: Instant
    pane: Text
    event: Literal["started", "claimed", "sent", "retried", "skipped_other_sender", "expired", "killed",
                   "target_gone", "error"]
    detail: dict[str, Scalar] | None = None


class DelivererLogFile(Record):
    """The whole file."""

    schema_: Literal[1] = Field(alias="schema")
    kind: Literal["agent-fleet-deliverer-log"]
    records: list[DelivererRecord]
