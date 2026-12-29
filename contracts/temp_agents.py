"""The temporary agents, kind agent-fleet-temp-agents (docs/specs/fleet-budget.md, Seats With No Entry).

Beside `backend-seats.yaml`, locked. A row matches a seat by both name and pane; every read with a live listing
prunes dead rows.
"""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from .common import Instant, Record, Text


class TempAgent(Record):
    fleet: Text
    agent: Text
    pane: Text
    started_at: Instant


class TempAgentsFile(Record):
    """The whole file."""

    schema_: Literal[1] = Field(alias="schema")
    kind: Literal["agent-fleet-temp-agents"]
    agents: list[TempAgent]
