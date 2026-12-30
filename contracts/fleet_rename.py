"""A fleet rename in progress, kind agent-fleet-fleet-rename (docs/specs/agent-fleet.md, Fleet Rename).

The record is `.fleet-rename.yaml` in the configuration folder, beside `fleets.yaml`.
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
