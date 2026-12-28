"""Who may launch, relaunch, or stop an agent (R-FLEET-135).

The caller is decided by the working folder and the herdr pane: an agent whose folder holds the working directory, or
the operator, who runs outside any pane. An agent's configured captain, the quartermaster, the admiral, or the operator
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


def caller_of(config: FleetConfig, environ: Mapping[str, str], cwd: Path) -> str:
    """Return the agents map key of the caller, or `operator` outside a pane when no agent folder holds the folder."""
    try:
        return caller.agent_name(config, cwd)
    except FleetError as error:
        if environ.get("HERDR_PANE_ID") or environ.get("HERDR_ENV") == "1":
            raise FleetError("caller_unknown", "the caller is in a pane but not in an agent's folder", subject=str(cwd),
                             remedies=[remedy("run the command from your agent folder")]) from error
        return OPERATOR


def authorize(config: FleetConfig, environ: Mapping[str, str], cwd: Path, action: str, key: str) -> str:
    """Return the caller's name when it may `action` the agent `key`, else raise `caller_not_allowed`."""
    who = caller_of(config, environ, cwd)
    if who == OPERATOR:
        return who
    target = config.agents[key]
    senior = roles.role_of(config, who) in SENIOR
    own_captain = str(target.get("captain") or "").lower() == who.lower() and roles.role_of(config, key) != "captain"
    if who.lower() != key.lower() and (senior or own_captain):
        return who
    raise FleetError("caller_not_allowed", f"{who} may not {action} {key}", subject=key,
                     remedies=[remedy("ask the captain of the agent, the quartermaster, the admiral, or the operator "
                                      "to run it", ["fleet_agents.py", "agent", action, key])])


def actor(config: FleetConfig, cwd: Path) -> str | None:
    """Return the address of the agent whose folder holds `cwd`, or None for a caller that is no agent."""
    try:
        return identity.format_address(caller.agent_name(config, cwd).lower(), config.fleet)
    except FleetError:
        return None
