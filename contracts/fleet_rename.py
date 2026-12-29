"""A fleet rename in progress, kind agent-fleet-fleet-rename (docs/specs/fleet-config.md, Configuration Folder).

The record is `fleets/.fleet-rename.yaml`.
"""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from .common import Instant, Record, Text


class FleetRenameFile(Record):
    """The whole file."""

    schema_: Literal[1] = Field(alias="schema")
    kind: Literal["agent-fleet-fleet-rename"]
    old: Text
    new: Text
    started_at: Instant
