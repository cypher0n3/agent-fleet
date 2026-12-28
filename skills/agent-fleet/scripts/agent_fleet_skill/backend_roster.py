"""The fleets of one host as capacity reads them, and the one `Snapshot` built from them.

Satisfies docs/specs/backend-capacity.md#backend-registry (every configured fleet resolves its registry through
`backends.registry_path`; an omitted `backends.registry` is the host default; a fleet whose policy fails validation is
named, never skipped silently), #seats-with-no-entry (the placement inputs are read here and decided by
`backend_capacity.place`), and R-FLEET-145 (what cannot be read is `unknown`).

The agents map of the fleet that is running comes from its loaded configuration. Another fleet's comes from the
per-user configuration folder: its entry of `fleets.yaml`, else a `fleet-config.yaml` whose `fleet` key names it. A
fleet found in neither has no agents map this tool can read, and that is a warning, not a guess.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from agent_fleet_lib import envelope, fleet_config
from agent_fleet_lib.errors import FleetError
from agent_fleet_lib.fleet_config import FleetConfig

from . import backend_capacity as capacity
from . import backend_policy, backend_registry, backend_seats, watch_list
from .backend_capacity import FleetView, Snapshot
from .backend_policy import FleetPolicy
from .backend_seats import Seat


@dataclass(frozen=True)
class Host:
    """The configured fleets: each one's policy, or the error that made its policy unusable."""

    policies: Mapping[str, FleetPolicy] = field(default_factory=dict)
    errors: Mapping[str, str] = field(default_factory=dict)

    def names(self) -> list[str]:
        """Return every configured fleet, readable or not, in name order."""
        return sorted({*self.policies, *self.errors})

    def paths(self) -> dict[Path, list[str]]:
        """Return the fleets that read each registry file."""
        found: dict[Path, list[str]] = {}
        for name, policy in sorted(self.policies.items()):
            found.setdefault(policy.registry, []).append(name)
        return found


def read_host(environ: Mapping[str, str], also: str | None = None) -> Host:
    """Read every configured fleet's policy; `also` is a running fleet that may have no policy file yet."""
    policies, errors = {}, {}
    for name in sorted({*backend_policy.configured_fleets(environ), *([also] if also else [])}):
        try:
            policies[name] = backend_policy.read(environ, name)
        except FleetError as error:
            errors[name] = error.message
    return Host(policies, errors)


def agents_of(environ: Mapping[str, str], fleet: str, current: FleetConfig | None) -> Mapping[str, Mapping] | None:
    """Return the fleet's agents map, or None when no configuration this tool can read holds one."""
    if current is not None and current.fleet == fleet:
        return current.agents
    folder = fleet_config.config_folder(environ)
    try:
        if (folder / "fleets.yaml").is_file():
            body = envelope.load(folder / "fleets.yaml", fleet_config.FLEETS_SCHEMA)["fleets"].get(fleet)
        elif (folder / "fleet-config.yaml").is_file():
            body = envelope.load(folder / "fleet-config.yaml", fleet_config.FLEET_SCHEMA)
            body = body if body.get("fleet") == fleet else None
        else:
            body = None
    except FleetError:
        return None
    return None if body is None else body.get("agents", {})


def views(environ: Mapping[str, str], host: Host, names: list[str], current: FleetConfig | None) -> tuple[
        tuple[FleetView, ...], tuple[dict, ...]]:
    """Return the capacity view of each named fleet, and a warning for each fleet that could not be read."""
    found, warnings = [], []
    for name in names:
        policy = host.policies.get(name)
        agents = agents_of(environ, name, current) if policy is not None else None
        if policy is None:
            warnings.append({"code": "policy_unreadable", "fleet": name, "error": host.errors.get(name, "no policy")})
        elif agents is None:
            warnings.append({"code": "agents_unreadable", "fleet": name})
        found.append(FleetView(name, policy.holders if policy else (name,), agents,
                               policy.captains if policy else (), policy.minimum_working if policy else 1))
    return tuple(found), tuple(warnings)


def watched(environ: Mapping[str, str], fleets: tuple[FleetView, ...]) -> dict[str, set[str]]:
    """Return what each captain watches: the lowercase herdr names and `pane:<id>` entries of its hang watch list."""
    found: dict[str, set[str]] = {}
    for view in fleets:
        for captain in view.captains:
            found.setdefault(view.name, set()).update(watch_list.read(environ, view.name, captain))
    return found


def snapshot(environ: Mapping[str, str], registry: backend_registry.Registry, fleets: tuple[FleetView, ...],
             live: list[Seat] | None, now: datetime, write: bool = True) -> Snapshot:
    """Build the one reading: read and prune the seat records, then place every live seat."""
    if live is None:
        return Snapshot(registry, fleets, None, now)
    warnings: tuple[dict, ...] = ()
    try:
        rows = backend_seats.read_seats(environ, live, write)
    except FleetError:
        rows = []
        warnings = ({"code": "seats_record_unreadable", "file": str(backend_seats.seats_path(environ))},)
    try:
        temp: list[dict] | None = backend_seats.read_temp(environ, live, write)
    except FleetError:
        temp = None
    placed = capacity.place(fleets, live, temp, watched(environ, fleets), rows)
    return Snapshot(registry, fleets, live, now, rows, placed.owners, (*warnings, *placed.warnings))
