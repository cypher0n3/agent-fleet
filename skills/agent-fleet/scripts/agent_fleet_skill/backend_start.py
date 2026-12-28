"""The backend allocation of a seat start, and the one function `fleet_agents.py agent launch` and `agent relaunch`
call before they start an agent.

Satisfies docs/specs/backend-capacity.md#allocation-at-seat-start and R-FLEET-194 and R-FLEET-195: an entry's `backend`
is a name or a list of names in order of preference; an entry with none uses the one cloud entry that lists its TUI
and is refused with that reason when several do; for each listed backend whose status is `available` the room is the
fleet's `agents` allocation minus its live agents on it; a backend with no limit for the fleet is not checked; the
agent starts on the backend with the most room, then the most room across all fleets, then list order; with no room
the start is refused as `allocation_refused` (reason `target_not_ready`, exit 14) naming each backend's allocation and
live agents and the quartermaster to ask; a relaunch does not count the agent's own seat; the operator, outside
herdr, may pass `--over-allocation`, which records an `over_allocation` event; an unreadable registry or herdr
listing refuses a start that would be checked and leaves the seat records unchanged.

A dry run (`dry_run` among the overrides) records no event.

`check` has the shape of the `SeatStart` protocol of `seat_start.py` and returns the chosen backend, with the
warnings of an override, for the launch command to pass through the kind's `backend` template.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime

from agent_fleet_lib import time_forms
from agent_fleet_lib.errors import FleetError, remedy
from agent_fleet_lib.fleet_config import FleetConfig

from . import backend_capacity as capacity
from . import backend_policy, backend_registry, backend_roster, backend_seats, event_audit
from .backend_capacity import Snapshot
from .backend_seats import Seat

Live = Callable[[], list[Seat] | None]


@dataclass(frozen=True)
class Start:
    """Where an agent starts: the backend to pass to the launch, or None when the start is not checked."""

    backend: str | None = None
    warnings: tuple[dict, ...] = ()
    over_allocation: bool = False


def _refusal(message: str, rows: list[dict], holder: str | None, key: str) -> FleetError:
    ask = f"ask {holder}" if holder else "ask the operator"
    return FleetError("allocation_refused", message, subject=key, backends=rows, quartermaster=holder,
                      remedies=[remedy(ask), remedy("start anyway as the operator with --over-allocation")])


def _names(snapshot: Snapshot, entry: Mapping, key: str, holder: str | None) -> list[str]:
    named = entry.get("backend")
    if named:
        return [named] if isinstance(named, str) else list(named)
    kinds = snapshot.registry.kind_backends(entry.get("tui"))
    if len(kinds) > 1:
        names = ", ".join(item["name"] for item in kinds)
        raise _refusal(f"several cloud backends list the TUI {entry.get('tui')!r} ({names}); name the backend in the "
                       f"entry of {key}", [], holder, key)
    return [kinds[0]["name"]] if kinds else []


def _room(snapshot: Snapshot, fleet: str, backend: str, key: str) -> tuple[float, int | None, int]:
    """Return the room, the allocation, and the live agents of the fleet on the backend, not counting `key`."""
    live = sum(1 for seat, where in capacity.fleet_seats(snapshot, fleet)
               if where == backend and seat.name.casefold() != key.casefold())
    limit = capacity.limit_of(snapshot, fleet, backend)
    if limit is None:
        return math.inf, None, live
    allocation = limit.get("agents", limit["lanes"])
    return allocation - live, allocation, live


def _across(snapshot: Snapshot, backend: str, key: str) -> float:
    taken = sum(1 for item in snapshot.fleets for seat, where in capacity.fleet_seats(snapshot, item.name)
                if where == backend and seat.name.casefold() != key.casefold())
    return snapshot.registry.get(backend)["lanes"] - taken


def choose(snapshot: Snapshot, fleet: str, key: str, entry: Mapping, holder: str | None = None,
           over: bool = False) -> Start:
    """Pick the backend to start `key` on; refuse with `allocation_refused` when none has room.

    With `over`, the backend with the most room is taken even when it has none, and the result says so.
    """
    names = _names(snapshot, entry, key, holder)
    known = [name for name in dict.fromkeys(names) if snapshot.registry.get(name)]
    if not known:
        return Start(None, tuple({"code": "backend_unknown", "backend": name} for name in names))
    rows, ranked = [], []
    for order, name in enumerate(known):
        status = capacity.status_of(snapshot, name)
        room, allocation, live = _room(snapshot, fleet, name, key)
        rows.append({"backend": name, "status": status, "allocation": allocation, "live": live})
        if status == "available":
            ranked.append((room, _across(snapshot, name, key), -order, name))
    usable = [item for item in ranked if item[0] > 0 or over]
    if not usable:
        raise _refusal(f"no backend {', '.join(known)} has room in the allocation of {fleet} for {key}", rows,
                       holder, key)
    best = max(usable)
    return Start(best[3], over_allocation=best[0] <= 0)


def snapshot_of(environ: Mapping[str, str], config: FleetConfig, registry: backend_registry.Registry,
                seats: list[Seat] | None, now: datetime) -> Snapshot:
    """Return the one reading of the host: its fleets, the registry, and the live seats (None when herdr is down)."""
    host = backend_roster.read_host(environ, config.fleet)
    fleets, warnings = backend_roster.views(environ, host, host.names(), config)
    return backend_roster.snapshot(environ, registry, fleets, seats, now).with_warnings(warnings)


def check(config: FleetConfig, environ: Mapping[str, str], key: str, overrides: Mapping[str, bool],
          live: Live, clock: Callable[[], datetime] = time_forms.now_datetime) -> Start:
    """Run the allocation check of one start from the files and the live listing; the result or a refusal.

    The registry or herdr that cannot be read refuses a start that would be checked, and a start whose entry names
    no backend is not checked at all: with no registry file it is silent, with a broken one it warns.
    """
    fleet = config.fleet or ""
    entry = config.agents[key]
    policy = backend_policy.read(environ, fleet)
    holder = policy.holder
    try:
        registry = backend_registry.Registry.read(policy.registry)
    except FleetError as error:
        if not entry.get("backend"):
            found = () if not policy.registry.exists() else ({"code": "registry_unreadable", "reason": error.message},)
            return Start(None, found)
        raise _refusal(f"the backend registry cannot be read: {error.message}", [], holder, key) from error
    seats = live()
    if seats is None:
        raise _refusal("the live herdr listing cannot be read, so the allocation cannot be checked", [], holder, key)
    snapshot = snapshot_of(environ, config, registry, seats, clock())
    wanted = bool(overrides.get("over_allocation"))
    if wanted and environ.get("HERDR_PANE_ID"):
        raise FleetError("allocation_refused", "allocation decisions belong to the operator: a pane caller may not "
                         "pass --over-allocation", subject=key)
    try:
        start = choose(snapshot, fleet, key, entry, holder, False)
    except FleetError as error:
        if error.code != "allocation_refused" or not wanted or error.details.get("backends") is None:
            raise
        start = choose(snapshot, fleet, key, entry, holder, True)
    if start.over_allocation and not overrides.get("dry_run"):
        event_audit.writer(environ, fleet, clock)("over_allocation", {"fleet": fleet, "agent": key,
                                                                      "backend": start.backend})
    return start


def record(environ: Mapping[str, str], fleet: str, agent: str, start: Start, now: datetime) -> None:
    """Record the backend an agent started on in the seats file, once the start went through; none for no check."""
    if start.backend is not None:
        backend_seats.record_start(environ, fleet, agent, start.backend, now)
