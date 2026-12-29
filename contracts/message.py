"""An inbox file, kind agent-fleet-message: the YAML front matter of a Markdown file
(docs/specs/agent-fleet.md, Inbox; docs/specs/fleet-monitor.md, wake files and alerts).

The body is not part of the contract. `expires` and `reasons` belong to `message_kind: wake`; `class`, `key`,
`state`, and `closed_at` belong to `message_kind: alert`. A message is never changed after it is written; an
alert's `state` is the one exception the monitor and the repair tool make.
"""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from .common import Instant, Record, Text


class MessageFile(Record):
    """The front matter."""

    schema_: Literal[1] = Field(alias="schema")
    kind: Literal["agent-fleet-message"]
    message_kind: Literal["message", "wake", "alert"]
    id: Text
    from_: Text = Field(alias="from")
    to: Text
    sent: Instant
    subject: Text | None = None
    in_reply_to: Text | None = None
    pane: Text | None = None
    expires: Instant | None = None
    reasons: list[Text] | None = None
    class_: Text | None = Field(None, alias="class")
    key: Text | None = None
    state: Literal["open", "closed", "damaged"] | None = None
    closed_at: Instant | None = None
