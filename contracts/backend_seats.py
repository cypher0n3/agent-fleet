"""The live backend placement, kind agent-fleet-backend-seats (docs/specs/fleet-budget.md, Allocation at Seat Start).

Host-wide, in the quartermaster's state folder, locked; every read prunes it against the live listing.
"""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from .common import Instant, Record, Text


class Seat(Record):
    fleet: Text
    agent: Text
    backend: Text
    started_at: Instant


class BackendSeatsFile(Record):
    """The whole file."""

    schema_: Literal[1] = Field(alias="schema")
    kind: Literal["agent-fleet-backend-seats"]
    seats: list[Seat]
