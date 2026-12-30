"""One saved message, kind agent-fleet-saved-message (docs/specs/herdr.md, Saved Message).

The store `saved-messages.ndjson` holds one JSON object per line, each with `schema` and `kind`; this models one
record. Rules the tool checks, not the model: `dead_reason` exactly when `state` is `dead_unsent` or
`dead_possibly_delivered` (`expired`, `target_gone`, `failed`, `sender_name_cutover`,
`not_sent_earlier_unconfirmed` for the first; `interrupted_during_send`, `send_failed`, `unconfirmed_blocked` for
the second); a `failed` message's reason is `last_refusal.reason`;
`ended_at` set when the state reaches `sent`, `dropped`, or a dead state. The target's kind and tier are read
from its agent entry and kind profile at delivery and are not stored; `disable_working` and `raw_fallback` are
the sender's per-send choices.
"""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from .common import Instant, MessageId, Record, Text


class Refusal(Record):
    """A refusal of a saved message, with its time, status, reason, and detail."""

    at: Instant
    status: Text
    reason: Text
    detail: str


class SavedMessage(Record):
    """One record."""

    schema_: Literal[1] = Field(alias="schema")
    kind: Literal["agent-fleet-saved-message"]
    id: MessageId
    state: Literal["waiting", "claimed", "sent", "dead_unsent", "dead_possibly_delivered", "dropped"]
    target: Text
    pane: Text
    from_: Text = Field(alias="from")
    text: Text
    digest: Text
    created_at: Instant
    expires_at: Instant
    claimed_at: Instant | None = None
    attempts: int = Field(ge=0)
    last_refusal: Refusal | None = None
    dead_reason: Literal["expired", "target_gone", "failed", "sender_name_cutover", "interrupted_during_send",
                         "send_failed", "unconfirmed_blocked",
                         "not_sent_earlier_unconfirmed"] | None = None
    reported_at: Instant | None = None
    disable_working: bool
    raw_fallback: bool
    ended_at: Instant | None = None
