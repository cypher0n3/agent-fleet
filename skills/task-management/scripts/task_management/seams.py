"""The places where this skill reads what other units of the suite provide, behind one thin interface.

Satisfies R-FMT-019 (`--as` is a `name@fleet` address), R-FMT-033 (the caller is stored as an identity record),
R-FMT-034 (the agent types come from the agent definitions folder beside the skills), R-FLEET-069 (the caller is
the agent whose home holds the working folder, with no option naming it; `--as` overrides), R-PEER-005 (a lane task
is started by a peer of the lane, read from the fleet configuration), R-PEER-006 (a caller outside every agent home
is not in a fleet).
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from pathlib import Path

from agent_fleet_lib import caller, fleet_config, identity
from agent_fleet_lib.errors import FleetError, remedy
from agent_fleet_lib.input_repair import MAX_CANDIDATES


def caller_record(given: str | None, environment: Mapping[str, str], cwd: Path,
                  types: Callable[[], frozenset[str]], notes: list[dict]) -> dict | None:
    """Return the caller's identity record, or None outside a fleet.

    The caller is `--as NAME@FLEET` when given, else the agent whose home holds the working folder. A named caller
    that the fleet configuration knows takes its type from the entry; an unknown one is refused (OQ-05), except a
    reserved operator name, which is a `human`.
    """
    config = None
    try:
        config = fleet_config.load(None, environment, cwd)
    except FleetError as error:
        if error.code != "work_root_not_found":
            raise
    if not given:
        return _identified(config, cwd, types, notes)
    name, fleet = identity.parse_address(given.strip().lower())
    known = types()
    if identity.is_reserved(name):
        return identity.make_identity(name, fleet, "human", known).record()
    agents = config.agents if config else {}
    entry = agents.get(config.entry_key(name) or "", {}) if config else {}
    kind = next((entry[key] for key in ("type", "role") if entry.get(key) in known), None)
    if kind is None:
        raise FleetError("agent_type_unknown", f"the agent {name!r} is not in the fleet configuration, so its type "
                         "is not known", subject=name, candidates=sorted(agents)[:MAX_CANDIDATES],
                         remedies=[remedy("name an agent of the fleet, or add it to the agents map with a type")])
    return identity.make_identity(name, fleet, kind, known, entry.get("kind")).record()


def _identified(config: fleet_config.FleetConfig | None, cwd: Path, types: Callable[[], frozenset[str]],
                notes: list[dict]) -> dict | None:
    if config is None:
        return None
    try:
        return caller.identify(config, cwd, types(), notes).record()
    except FleetError as error:
        if error.code != "caller_unknown":
            raise
        return None


def lane_of(actor: dict, environment: Mapping[str, str], cwd: Path) -> str | None:
    """Return the lane the caller belongs to in the fleet configuration, or None (R-PEER-005)."""
    try:
        config = fleet_config.load(None, environment, cwd)
    except FleetError as error:
        if error.code != "work_root_not_found":
            raise
        return None
    key = config.entry_key(actor["name"])
    return config.agents.get(key or "", {}).get("lane")


def type_source(skills_root: Path) -> identity.TypeSource:
    """Return the source of agent types: the definitions folder beside the skills root."""
    return identity.definitions_source(identity.definitions_folder(skills_root))
