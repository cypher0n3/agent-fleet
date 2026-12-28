"""The two host-wide seat records: which backend each live agent runs on, and the temporary agents.

Satisfies docs/specs/file-formats-agent-fleet.md#backend-seats-file (`seats` of `fleet`, `agent`, `backend`,
`started_at`, written under a lock, pruned against the live herdr listing on every read so a closed seat frees its
place) and #temp-agents-file (`agents` of `fleet`, `agent`, `pane`, `started_at`; a row matches a live seat only by
both name and pane), and docs/specs/backend-capacity.md#seats-with-no-entry (every read that has the live listing
removes, under the lock and on disk, each row with no seat, except the read-only `usage`, which only skips them).

Both files live in the quartermaster's state folder, beside the budget records. `fleet_agents.py agent temp` writes
the temporary rows and is not built here; this module only reads and prunes them.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from agent_fleet_lib import envelope, time_forms
from agent_fleet_lib.schema_lite import schema_for

from . import budget_records

SEATS_FILE = "backend-seats.yaml"
TEMP_FILE = "temp-agents.yaml"
_STR = {"type": "string"}
_INSTANT = {"type": "string", "x-format": "instant"}


def _rows(key: str, required: tuple[str, ...], properties: dict) -> dict:
    row = {"type": "object", "properties": properties, "required": list(required), "additionalProperties": False}
    return {"type": "object", "properties": {key: {"type": "array", "items": row}}, "required": [key],
            "additionalProperties": False}


SEATS_SCHEMA = schema_for("agent-fleet-backend-seats", _rows(
    "seats", ("fleet", "agent", "backend", "started_at"),
    {"fleet": _STR, "agent": _STR, "backend": _STR, "started_at": _INSTANT}))
TEMP_SCHEMA = schema_for("agent-fleet-temp-agents", _rows(
    "agents", ("fleet", "agent", "pane", "started_at"),
    {"fleet": _STR, "agent": _STR, "pane": _STR, "started_at": _INSTANT}))


@dataclass(frozen=True)
class Seat:
    """One live seat from herdr: its name, pane, status, TUI, and workspace."""

    name: str
    pane: str
    status: str = "idle"
    tui: str | None = None
    workspace: str | None = None

    @property
    def working(self) -> bool:
        """Whether herdr reports the seat `working`, which is one thread in use."""
        return self.status == "working"


def folder(environ: Mapping[str, str]) -> Path:
    """Return the quartermaster's state folder, where both records live."""
    return budget_records.store_path(environ).parent


def seats_path(environ: Mapping[str, str]) -> Path:
    """Return the path of `backend-seats.yaml`."""
    return folder(environ) / SEATS_FILE


def temp_path(environ: Mapping[str, str]) -> Path:
    """Return the path of `temp-agents.yaml`."""
    return folder(environ) / TEMP_FILE


def _same(name: str, other: str) -> bool:
    return name.casefold() == other.casefold()


def _alive_seat(row: Mapping, live: list[Seat]) -> bool:
    return any(_same(row["agent"], seat.name) for seat in live)


def _alive_temp(row: Mapping, live: list[Seat]) -> bool:
    return any(_same(row["agent"], seat.name) and row["pane"] == seat.pane for seat in live)


def _read_pruned(path: Path, schema, key: str, alive: Callable[[Mapping, list[Seat]], bool], live: list[Seat],
                 write: bool) -> list[dict]:
    """Return the rows with a live seat; with `write`, drop the others from the file under its lock."""
    if not path.is_file():
        return []
    if not write:
        return [row for row in envelope.load(path, schema)[key] if alive(row, live)]
    kept: list[dict] = []

    def drop(body: dict) -> None:
        body[key][:] = [row for row in body[key] if alive(row, live)]
        kept.extend(dict(row) for row in body[key])

    envelope.update(path, schema, drop)
    return kept


def read_seats(environ: Mapping[str, str], live: list[Seat], write: bool = True) -> list[dict]:
    """Return the recorded backend of each live agent, pruning closed seats from the file unless `write` is off."""
    return _read_pruned(seats_path(environ), SEATS_SCHEMA, "seats", _alive_seat, live, write)


def read_temp(environ: Mapping[str, str], live: list[Seat], write: bool = True) -> list[dict]:
    """Return the temporary-agent rows that match a live seat by name and pane, pruning the rest unless read-only."""
    return _read_pruned(temp_path(environ), TEMP_SCHEMA, "agents", _alive_temp, live, write)


def record_start(environ: Mapping[str, str], fleet: str, agent: str, backend: str, now: datetime) -> None:
    """Record that `agent` of `fleet` runs on `backend`; a second start of the agent replaces its row."""
    path = seats_path(environ)
    path.parent.mkdir(parents=True, exist_ok=True)

    def change(body: dict) -> None:
        body["seats"][:] = [row for row in body["seats"] if not (row["fleet"] == fleet and _same(row["agent"], agent))]
        body["seats"].append({"fleet": fleet, "agent": agent, "backend": backend,
                              "started_at": time_forms.format_instant(now)})

    envelope.update(path, SEATS_SCHEMA, change, lambda: {"seats": []})


def recorded(rows: list[dict], fleet: str, agent: str) -> str | None:
    """Return the backend recorded for the agent of the fleet, or None."""
    return next((row["backend"] for row in rows if row["fleet"] == fleet and _same(row["agent"], agent)), None)
