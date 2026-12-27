"""Who is calling: the agent whose home holds the working directory, and its fleet, as `name@fleet`.

Satisfies R-FLEET-069 and R-PEER-004 (the agent is found from the working directory with no option naming it:
the nearest agent home under `layout.agents_file`, a `+<lane>` folder allowed just before the name component, a
subfolder of a home is the same agent, a lane or `_` data folder is not a home), R-PEER-012 (the name is matched
to the agents map in any case, and the map key's spelling is kept), R-FLEET-218 and R-ROLE-019 (the fleet is the
loaded configuration's fleet), R-FMT-018 (the address form `name@fleet`).
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from .errors import FleetError, remedy
from .fleet_config import FLEET_VARIABLE, FleetConfig
from .identity import check_name
from .input_repair import MAX_CANDIDATES


@dataclass(frozen=True)
class Caller:
    """The calling agent: its name as the agents map spells it, its fleet, and the `name@fleet` address."""

    name: str
    fleet: str
    address: str


def _unknown(message: str, config: FleetConfig, subject: object) -> FleetError:
    names = sorted(config.agents)
    return FleetError("caller_unknown", message, subject=str(subject), candidates=names[:MAX_CANDIDATES],
                      candidates_total=len(names), remedies=[remedy("run the command from an agent's own folder")])


def _relative(config: FleetConfig, cwd: Path) -> tuple[str, ...]:
    for base, here in ((config.work_root, cwd), (config.work_root.resolve(), cwd.resolve())):
        if here.is_relative_to(base):
            return here.relative_to(base).parts
    raise _unknown(f"{cwd} is outside the work root {config.work_root}", config, cwd)


def agent_name(config: FleetConfig, cwd: Path) -> str:
    """Return the agents map key whose home holds `cwd`, or raise `caller_unknown` listing the known agents."""
    parts = [part.lower() for part in _relative(config, cwd)]
    before, after = config.home_pattern()
    start = len(before)
    if parts[:start] == before:
        if len(parts) > start and parts[start].startswith("+"):
            start += 1
        name = parts[start] if len(parts) > start else ""
        tail = parts[start + 1:start + 1 + len(after)]
        key = config.entry_key(name) if name and not name.startswith(("_", "+")) and tail == after else None
        if key is not None:
            return key
    raise _unknown(f"{cwd} is not inside the home of a configured agent", config, cwd)


def identify(config: FleetConfig, cwd: Path) -> Caller:
    """Return the caller: the agent of `cwd` and the fleet of the configuration, as `name@fleet`."""
    name = agent_name(config, cwd)
    if config.fleet is None:
        raise _unknown(f"the fleet of {name} is unknown: name it with --fleet, {FLEET_VARIABLE}, or the fleet key",
                       config, name)
    check_name(name.lower())
    return Caller(name, config.fleet, f"{name}@{check_name(config.fleet, 'fleet')}")
