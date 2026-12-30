"""An inbox file, kind agent-fleet-message: the YAML front matter of a Markdown file
(docs/specs/agent-fleet.md, Inbox; docs/specs/fleet-monitor.md, wake files).

The body is not part of the contract. The file name is the message id and the inbox folder is the recipient. A file
is a wake when `from` is the monitor (`fleet-monitor@<fleet>`); every other file is a plain message. A message is
never changed after it is written, and no tool removes one from an inbox: agents move their own items to `read/`.
"""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from .common import Instant, Record, Text


class MessageFile(Record):
    """The front matter."""

    schema_: Literal[1] = Field(alias="schema")
    kind: Literal["agent-fleet-message"]
    from_: Text = Field(alias="from")
    sent: Instant
    subject: Text | None = None
    in_reply_to: Text | None = None
