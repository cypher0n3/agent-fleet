"""The hang watch list, kind agent-fleet-hang-watch (docs/specs/fleet-monitor.md, Hang Watch).

Rules that tie fields together are checked by the writer, not here: a captain key is a policy captain name, unique
ignoring case; the records of one captain are unique (names compare ignoring case, pane ids compare exactly); a
captain with no record is absent from the map. A map key cannot be pattern-checked in the schema subset.
"""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import Field

from .common import Record, RefName

PaneId = Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]+(:[A-Za-z0-9_-]+)*$",
                              description="A herdr pane id, such as w1:p6.")]


class NamedSeat(Record):
    """A seat by its lowercase herdr name."""

    name: RefName


class PaneSeat(Record):
    """A seat herdr cannot name, by pane id."""

    pane: PaneId


class HangWatchFile(Record):
    """The whole file."""

    schema_: Literal[1] = Field(alias="schema")
    kind: Literal["agent-fleet-hang-watch"]
    captains: dict[str, list[NamedSeat | PaneSeat]]
