"""The fleet's capacity as the daemon asks for it: whether the fleet is full, and where it stands on its minimum.

Satisfies docs/specs/backend-capacity.md#full-fleets (`full` is `backend_capacity.is_full`, False whenever the herdr
listing, the registry, or the agents map cannot be read, so the low-work wake still goes out) and
docs/specs/backend-capacity.md#minimum-working-agents (`gates.min_other_agents_working`, the floor of working worker
agents): `level` is `full` for a full fleet, else `minimum` when the working workers reach the floor, else `below`.
A level that cannot be read is `below`, so no wake is held or hidden for want of a reading.

One reading is made for each question, from the registry file and the herdr listing, as the seat-start check does.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from datetime import datetime

from agent_fleet_lib import time_forms
from agent_fleet_lib.errors import FleetError
from agent_fleet_lib.fleet_config import FleetConfig

from . import (backend_capacity, backend_live, backend_load, backend_policy, backend_registry, backend_start,
               backend_wake)
from .backend_seats import Seat

Live = Callable[[], list[Seat] | None]


class LiveCapacity:
    """The capacity of one fleet, read from the registry file and herdr each time it is asked."""

    def __init__(self, environ: Mapping[str, str], config: FleetConfig,
                 clock: Callable[[], datetime] = time_forms.now_datetime, live: Live | None = None) -> None:
        self.environ, self.config, self.clock = environ, config, clock
        self.live = live or (lambda: backend_live.seats(environ))

    def _reading(self) -> tuple[backend_capacity.Snapshot, backend_registry.Registry, int] | None:
        """Return the one reading, its registry, and the load timeout; None when something cannot be read."""
        try:
            policy = backend_policy.read(self.environ, self.config.fleet or "")
            registry = backend_registry.Registry.read(policy.registry)
            return (backend_start.snapshot_of(self.environ, self.config, registry, self.live(), self.clock()),
                    registry, policy.timeout_seconds)
        except FleetError:
            return None

    def _snapshot(self) -> backend_capacity.Snapshot | None:
        """Return the one reading, or None when the registry, herdr, or the host's fleets cannot be read."""
        reading = self._reading()
        return reading[0] if reading else None

    def section(self) -> list[str] | None:
        """Return the lines of the wake's `Backends:` section; None when the registry or herdr cannot be read."""
        reading = self._reading()
        if reading is None:
            return None
        snapshot, registry, timeout = reading
        loads = {entry["name"]: backend_load.read(entry, timeout)
                 for entry in registry.entries if entry["type"] == "local" and entry.get("load")}
        return backend_wake.section(snapshot, self.config.fleet or "", loads)

    def full(self) -> bool:
        """Whether the fleet is full: every backend it has a limit on or a worker names has no spare thread."""
        snapshot = self._snapshot()
        return snapshot is not None and backend_capacity.is_full(snapshot, self.config.fleet or "")

    def level(self, captain: str) -> str:
        """Return `full`, `minimum` (the floor of working workers is reached), or `below`; the same for any captain."""
        del captain
        snapshot, fleet = self._snapshot(), self.config.fleet or ""
        if snapshot is None:
            return "below"
        if backend_capacity.is_full(snapshot, fleet):
            return "full"
        working = backend_wake.working_count(snapshot, fleet)
        return "minimum" if working is not None and working >= snapshot.fleet(fleet).minimum_working else "below"
