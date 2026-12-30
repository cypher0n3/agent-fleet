"""The host-wide seats and backend status, kind agent-fleet-seats (docs/specs/fleet-budget.md, Allocation at Seat
Start, Seats With No Entry, and Backend Status).

Host-wide, in the quartermaster's state folder, one lock and one prune: every read with a live listing prunes dead
seat rows. Rules the tool checks, not the model: a row matches a seat by both name and pane; `temp: true` marks a
temporary seat; a `backend_status` key is the name of a registry backend and a backend with no entry reads as
`available`; `reserved_for` is required (and only) while `reserved`; `away_until` is required while `away`;
`suspect_since` is set while `suspect`. A map key cannot be pattern-checked in the schema subset.
"""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from .common import Instant, Record, Text


class Seat(Record):
    """One seat: its fleet, agent, pane, start time, and backend."""

    fleet: Text
    agent: Text
    pane: Text
    started_at: Instant
    backend: Text | None = None
    temp: Literal[True] | None = None


class BackendState(Record):
    """The state of one backend: its status, reservation, and check history."""

    status: Literal["available", "reserved", "away", "suspect"]
    reserved_for: Text | None = None
    away_until: Instant | None = None
    suspect_since: Instant | None = None
    last_check_at: Instant | None = None
    consecutive_failures: int | None = Field(None, ge=0)
    set_by: Text | None = None
    set_at: Instant | None = None


class SeatsFile(Record):
    """The whole file."""

    schema_: Literal[1] = Field(alias="schema")
    kind: Literal["agent-fleet-seats"]
    seats: list[Seat]
    backend_status: dict[str, BackendState]
