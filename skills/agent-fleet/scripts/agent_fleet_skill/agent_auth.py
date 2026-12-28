"""Who may launch, relaunch, or stop an agent (R-FLEET-135).

The caller is decided by the herdr pane: the agent herdr lists in the pane `HERDR_PANE_ID` names, or the operator, who
has no pane. An agent's configured captain, the quartermaster, the admiral, or the operator
may act on it; only the quartermaster, the admiral, or the operator may act on a captain; no agent acts on itself.
The check guards against mistakes and is not a security boundary.
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path

from agent_fleet_lib import caller, identity
from agent_fleet_lib.errors import FleetError, remedy
from agent_fleet_lib.fleet_config import FleetConfig

from . import roles

OPERATOR = "operator"
SENIOR = ("quartermaster", "admiral")


def caller_of(config: FleetConfig, environ: Mapping[str, str], herdr: object) -> str:
    """Return the agents map key of the caller: the agent herdr lists in `HERDR_PANE_ID`'s pane, else the operator."""
    pane = environ.get("HERDR_PANE_ID")
    if not pane:
        return OPERATOR
    row = next((item for item in herdr.agents() if str(item.get("pane_id")) == pane), None)
    key = config.entry_key(str(row.get("name") or "")) if row else None
    if key is None:
        raise FleetError("caller_unknown", f"the pane {pane} of the caller is not an agent in the agents map",
                         subject=pane, remedies=[remedy("run the command from the pane of a listed agent")])
    return key


def _may_act(config: FleetConfig, who: str, key: str) -> list[str]:
    """Return who may act on `key` besides `who`: its captain, the quartermaster and admiral, and the operator."""
    target = config.agents[key]
    seniors = [name for name in config.agents if roles.role_of(config, name) in SENIOR]
    captain = [str(target["captain"])] if target.get("captain") and roles.role_of(config, key) != "captain" else []
    named = [name for name in [*captain, *seniors] if name.lower() not in (who.lower(), key.lower())]
    return [*dict.fromkeys(named), OPERATOR]


def authorize(config: FleetConfig, environ: Mapping[str, str], herdr: object, action: str, key: str) -> str:
    """Return the caller's name when it may `action` the agent `key`, else raise `caller_not_allowed`."""
    who = caller_of(config, environ, herdr)
    if who == OPERATOR:
        return who
    target = config.agents[key]
    senior = roles.role_of(config, who) in SENIOR
    own_captain = str(target.get("captain") or "").lower() == who.lower() and roles.role_of(config, key) != "captain"
    if who.lower() != key.lower() and (senior or own_captain):
        return who
    may = _may_act(config, who, key)
    raise FleetError("caller_not_allowed", f"{who} may not {action} {key}; {', '.join(may)} may", subject=key, may=may,
                     remedies=[remedy(f"ask {', '.join(may)} to run it", ["fleet_agents.py", "agent", action, key])])


def actor(config: FleetConfig, cwd: Path) -> str | None:
    """Return the address of the agent whose folder holds `cwd`, or None for a caller that is no agent."""
    try:
        return identity.format_address(caller.agent_name(config, cwd).lower(), config.fleet)
    except FleetError:
        return None
