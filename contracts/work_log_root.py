"""The work log root, kind agent-fleet-work-log-root (docs/specs/work-log.md, Time Zone).

`timezone` is one IANA zone name, never an offset; the tool checks it against its zone table. It is the user's home
zone: it never follows the host the tool runs on, so days keep the home zone when the user travels.
"""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from .common import Instant, Record, Text


class Meta(Record):
    """The work log root's creation and update times."""

    created: Instant
    updated: Instant


class WorkLogRootFile(Record):
    """The whole file."""

    schema_: Literal[1] = Field(alias="schema")
    kind: Literal["agent-fleet-work-log-root"]
    meta: Meta
    timezone: Text
