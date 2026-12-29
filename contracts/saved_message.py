"""One saved message, kind agent-fleet-saved-message (docs/specs/herdr.md, Saved Message).

The store `saved-messages.ndjson` holds one JSON object per line, each with `schema` and `kind`; this models one
record. Rules the tool checks, not the model: `dead_reason` exactly when `state` is `dead_unsent` or
`dead_possibly_delivered` (`expired`, `target_gone`, `failed`, `sender_name_cutover` for the first;
`interrupted_during_send`, `send_failed` for the second); `refusal_reason` only when `dead_reason` is `failed`;
`ended_at` set when the state reaches `sent`, `dropped`, or a dead state, and equal to `sent_at` when sent.
The spec stores `claimed_at`, `sent_at`, `last_refusal`, `ended_at`, `reported_at`, and `tui` as null until set;
the schema subset allows no null, so here the key is absent instead.
"""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from .common import Instant, Record, Text


class Refusal(Record):
    at: Instant
    status: Text
    reason: Text
    detail: str


class SavedMessage(Record):
    """One record."""

    schema_: Literal[1] = Field(alias="schema")
    kind: Literal["agent-fleet-saved-message"]
    id: Text
    state: Literal["waiting", "claimed", "sent", "dead_unsent", "dead_possibly_delivered", "dropped"]
    target: Text
    pane: Text
    from_: Text = Field(alias="from")
    from_pane: Text | None = None
    text: Text
    digest: Text
    created_at: Instant
    expires_at: Instant
    claimed_at: Instant | None = None
    sent_at: Instant | None = None
    attempts: int = Field(ge=0)
    last_refusal: Refusal | None = None
    dead_reason: Literal["expired", "target_gone", "failed", "sender_name_cutover", "interrupted_during_send",
                         "send_failed"] | None = None
    refusal_reason: Text | None = None
    reported_at: Instant | None = None
    tier: int = Field(ge=1)
    tui: Text | None = None
    disable_working: bool
    raw_fallback: bool
    ended_at: Instant | None = None
