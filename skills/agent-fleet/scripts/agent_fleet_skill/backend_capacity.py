"""Backend capacity from one reading: who holds each live seat, what each backend and fleet uses, and what is left.

Satisfies docs/specs/backend-capacity.md#counting-use (one `working` agent is one thread, idle agents use none, a
value that cannot be read is `unknown` and never `0`), #seats-with-no-entry (`place` decides which fleet holds a seat
that no fleet names; the order is the temporary-agent row, the captain scope, the only fleet, the fleet of the other
agents in its herdr workspace, else unattributed, and an unreadable source places no seat), R-FLEET-052 (an agent is
counted on its entry's one backend, the one cloud entry that lists its TUI, or `unassigned`), R-FLEET-145, and
#full-fleets (`is_full`, the test the daemon makes before it holds `work_pending`, R-FLEET-150).

A `Snapshot` is the one reading every function here uses, so a wake, a view, and a start check agree. Nothing here
reads a file or herdr; the callers read and pass what they read, so the functions are tested with plain data.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from datetime import datetime

from agent_fleet_lib import identity

from . import backend_registry
from .backend_registry import Registry
from .backend_seats import Seat

UNASSIGNED = "unassigned"
UNKNOWN = "unknown"
HELD_REASON = "work-pending: fleet full"
HELD_MINIMUM = "work-pending: fleet at its minimum"
HELD_BUSY = "work-pending: captain not idle"


@dataclass(frozen=True)
class FleetView:
    """One configured fleet as capacity reads it; `agents` is None when its agents map cannot be read."""

    name: str
    holders: tuple[str, ...]
    agents: Mapping[str, Mapping] | None
    captains: tuple[str, ...] = ()
    minimum_working: int = 1

    def key_of(self, name: str) -> str | None:
        """Return the agents-map key spelled as `name` in any case, or None."""
        return next((key for key in self.agents or {} if key.casefold() == name.casefold()), None)

    def workers(self) -> list[str]:
        """Return the agents that are not captains."""
        captains = {name.casefold() for name in self.captains}
        return [key for key in self.agents or {} if key.casefold() not in captains]


@dataclass(frozen=True)
class Snapshot:
    """One reading: the registry, the fleets, the live seats (None when herdr cannot be read), and the records."""

    registry: Registry
    fleets: tuple[FleetView, ...]
    live: list[Seat] | None
    now: datetime
    recorded: list[dict] = field(default_factory=list)
    owners: Mapping[str, str | None] = field(default_factory=dict)
    warnings: tuple[dict, ...] = ()

    def fleet(self, name: str) -> FleetView:
        """Return the fleet called `name`."""
        return next(item for item in self.fleets if item.name == name)

    def with_warnings(self, found: tuple[dict, ...]) -> Snapshot:
        """Return the snapshot with `found` warnings added before its own."""
        return replace(self, warnings=(*found, *self.warnings))


@dataclass(frozen=True)
class Placement:
    """Which fleet holds each live seat by pane (None for an unattributed seat), and why a seat was left unplaced."""

    owners: dict[str, str | None]
    warnings: tuple[dict, ...] = ()


def _named_owner(fleets: tuple[FleetView, ...], seat: Seat, rows: list[dict]) -> str | None:
    for item in fleets:
        if item.key_of(seat.name):
            return item.name
    return next((row["fleet"] for row in rows if row["agent"].casefold() == seat.name.casefold()), None)


def place(fleets: tuple[FleetView, ...], live: list[Seat], temp_rows: list[dict] | None,
          scopes: Mapping[str, set[str]], recorded: list[dict]) -> Placement:
    """Decide which fleet holds each live seat (`seat_owner.place` of the specification).

    A seat that a fleet names, or the seats record names, belongs to that fleet. Any other seat takes the first
    rule that fits: its temporary-agent row, the captain scope of a fleet (names and panes), the only configured
    fleet, the one fleet of the other agents in its workspace; else it is unattributed. When an agents map or the
    temporary-agent rows cannot be read, no seat outside a scope is placed and the reason is a warning.
    """
    readable = temp_rows is not None and all(item.agents is not None for item in fleets)
    warnings = () if readable else ({"code": "seats_not_placed", "reason": "an agents map or the temporary-agent "
                                     "records cannot be read"},)
    owners: dict[str, str | None] = {}
    for seat in live:
        owner = _named_owner(fleets, seat, recorded) if readable else None
        owners[seat.pane] = owner or _scope_owner(scopes, seat) or (
            _unnamed_owner(fleets, seat, live, temp_rows or [], recorded) if readable else None)
    return Placement(owners, warnings)


def _scope_owner(scopes: Mapping[str, set[str]], seat: Seat) -> str | None:
    return next((fleet for fleet, scope in scopes.items()
                 if seat.name.casefold() in scope or f"pane:{seat.pane}" in scope), None)


def _unnamed_owner(fleets: tuple[FleetView, ...], seat: Seat, live: list[Seat], temp_rows: list[dict],
                   recorded: list[dict]) -> str | None:
    if identity.is_reserved(seat.name.casefold()):
        return None
    temp = next((row["fleet"] for row in temp_rows if row["agent"].casefold() == seat.name.casefold()
                 and row["pane"] == seat.pane), None)
    if temp or len(fleets) == 1:
        return temp or fleets[0].name
    mates = {_named_owner(fleets, other, recorded) for other in live
             if other.workspace and other.workspace == seat.workspace and other.pane != seat.pane}
    mates.discard(None)
    return mates.pop() if len(mates) == 1 else None


def seat_backend(registry: Registry, entry: Mapping | None, tui: str | None, recorded: str | None) -> str:
    """Return the backend a seat counts on: the recorded one, the entry's one name, the one cloud entry listing its
    TUI, else `unassigned` (R-FLEET-052)."""
    named = entry.get("backend") if entry else None
    if recorded and registry.get(recorded):
        return recorded
    if isinstance(named, str) and registry.get(named):
        return named
    kinds = registry.kind_backends((entry or {}).get("tui") or tui) if not isinstance(named, str) else []
    return kinds[0]["name"] if len(kinds) == 1 else UNASSIGNED


@dataclass
class Use:
    """The agents of one fleet on one backend, and how many of them work."""

    agents: int = 0
    working: int = 0


def fleet_seats(snapshot: Snapshot, fleet: str) -> list[tuple[Seat, str]]:
    """Return each live seat the fleet holds with the backend it counts on."""
    view = snapshot.fleet(fleet)
    found = []
    for seat in snapshot.live or []:
        if snapshot.owners.get(seat.pane) != fleet:
            continue
        key = view.key_of(seat.name)
        entry = (view.agents or {}).get(key) if key else None
        found.append((seat, seat_backend(snapshot.registry, entry, seat.tui,
                                         _recorded(snapshot.recorded, fleet, seat.name))))
    return found


def _recorded(rows: list[dict], fleet: str, agent: str) -> str | None:
    return next((row["backend"] for row in rows if row["fleet"] == fleet
                 and row["agent"].casefold() == agent.casefold()), None)


def use_of(snapshot: Snapshot, fleet: str) -> dict[str, Use]:
    """Return the fleet's use of each backend by name, `unassigned` included; empty when herdr is unreadable."""
    counts: dict[str, Use] = {}
    for seat, backend in fleet_seats(snapshot, fleet):
        use = counts.setdefault(backend, Use())
        use.agents += 1
        use.working += seat.working
    return counts


def host_use(snapshot: Snapshot) -> dict[str, Use]:
    """Return the use of each backend across every fleet."""
    total: dict[str, Use] = {}
    for item in snapshot.fleets:
        for backend, use in use_of(snapshot, item.name).items():
            found = total.setdefault(backend, Use())
            found.agents += use.agents
            found.working += use.working
    return total


def limit_of(snapshot: Snapshot, fleet: str, backend: str) -> dict | None:
    """Return the fleet's limit record on the backend, or None."""
    entry = snapshot.registry.get(backend)
    return backend_registry.lane_limit(entry, snapshot.fleet(fleet).holders) if entry else None


def spare_of(limit: int | None, working: int | None) -> int | str | None:
    """Return `max(0, limit - working)`, `unknown` when a number cannot be read, None when there is no limit."""
    if limit is None:
        return None
    return UNKNOWN if working is None else max(0, limit - working)


def status_of(snapshot: Snapshot, backend: str) -> str:
    """Return the backend's status as a reader sees it (an `away` entry past its return time is `available`)."""
    return backend_registry.effective_status(snapshot.registry.get(backend), snapshot.now)


def _blocking(snapshot: Snapshot, fleet: str, backend: str, use: dict[str, Use]) -> bool | None:
    """Return whether the backend has no thread for the fleet; None when that cannot be shown."""
    entry = snapshot.registry.get(backend)
    if entry is None:
        return None
    if status_of(snapshot, backend) != "available":
        return True
    limit = limit_of(snapshot, fleet, backend)
    if limit is None:
        return None
    return use.get(backend, Use()).working >= limit["lanes"]


def _named_backends(view: FleetView) -> set[str] | None:
    """Return the backend names the fleet's workers name; None when a worker names none."""
    names: set[str] = set()
    for key in view.workers():
        named = (view.agents or {})[key].get("backend")
        if not named:
            return None
        names.update([named] if isinstance(named, str) else named)
    return names


def is_full(snapshot: Snapshot, fleet: str) -> bool:
    """Return whether the fleet is full: every backend it has a limit on or a worker names has no spare thread or is
    not `available` (R-FLEET-150).

    It is False whenever that cannot be shown: herdr, the registry, or the agents map is unreadable, a worker names
    no backend or one the registry lacks, or an available backend has no limit for the fleet.
    """
    view = snapshot.fleet(fleet)
    named = _named_backends(view) if view.agents is not None else None
    if snapshot.live is None or named is None:
        return False
    limited = {entry["name"] for entry in snapshot.registry.entries if limit_of(snapshot, fleet, entry["name"])}
    wanted = limited | named
    if not wanted:
        return False
    use = use_of(snapshot, fleet)
    return all(_blocking(snapshot, fleet, backend, use) is True for backend in wanted)
