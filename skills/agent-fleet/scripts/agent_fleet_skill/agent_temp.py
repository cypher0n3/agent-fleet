"""`agent temp NAME`: record a live seat that has no entry as the fleet's temporary agent (R-FLEET-221).

The callers `agent launch` allows may run it: the operator, the quartermaster, the admiral, and a captain; an agent
with no entry has no captain of its own to name. A row for the agent that another fleet recorded is replaced only by the
quartermaster or the operator. Every row with no live seat of that name and pane is removed while the file is held
(docs/specs/backend-capacity.md#seats-with-no-entry).
"""

from __future__ import annotations

from agent_fleet_lib import time_forms
from agent_fleet_lib.errors import FleetError, remedy
from agent_fleet_lib.fleet_config import FleetConfig

from . import agent_auth, agent_launch, roles, temp_agents

SENIOR = ("quartermaster", "admiral")


def _may(config: FleetConfig, process: object) -> tuple[str, bool]:
    """Return the caller and whether it may run `agent temp`."""
    who = agent_auth.caller_of(config, process.environ, process.herdr())
    senior = who == agent_auth.OPERATOR or roles.role_of(config, who) in SENIOR
    return who, senior or roles.role_of(config, who) == "captain"


def temp(config: FleetConfig, process: object, name: str) -> dict:
    """Record the live seat `name` as a temporary agent of this fleet and return the row written."""
    if config.entry_key(name) is not None:
        raise FleetError("invalid_input", f"{name} has an entry in the agents map, so it is not a temporary agent",
                         subject=name, remedies=[remedy("launch or relaunch it instead",
                                                        ["fleet_agents.py", "agent", "launch", name])])
    who, allowed = _may(config, process)
    if not allowed:
        raise FleetError("caller_not_allowed", f"{who} may not record a temporary agent", subject=name,
                         remedies=[remedy("ask a captain, the quartermaster, the admiral, or the operator")])
    rows = process.herdr().agents()
    seat = agent_launch.running(process.herdr(), name)
    if seat is None:
        raise FleetError("target_missing", f"no live seat is named {name}", subject=name)
    agent, pane = str(seat["name"]).lower(), str(seat["pane_id"])
    senior = who == agent_auth.OPERATOR or roles.role_of(config, who) == "quartermaster"
    row = {"fleet": config.fleet, "agent": agent, "pane": pane,
           "started_at": time_forms.format_instant(process.clock())}

    def change(found: list[dict]) -> None:
        live = {(str(item.get("name") or "").lower(), str(item.get("pane_id"))) for item in rows}
        found[:] = [item for item in found if (item["agent"].lower(), item["pane"]) in live]
        old = next((item for item in found if item["agent"].lower() == agent), None)
        if old and old["fleet"] != config.fleet and not senior:
            raise FleetError("caller_not_allowed", f"{agent} is recorded for the fleet {old['fleet']}; only the "
                             "quartermaster or the operator may move it", subject=agent)
        found[:] = [item for item in found if item["agent"].lower() != agent] + [row]

    temp_agents.update(temp_agents.path(process.environ), change)
    return {"result": {"agent": agent, "row": row, "outcome": "recorded"}}
