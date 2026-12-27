"""The herdr name of a pane, read through the herdr skill's own runner (R-MAIL-002, R-ROLE-019).

The herdr skill is found with `require_skill("herdr")` and its `herdr_lib.runner` asks herdr for the pane's agent;
this module runs no herdr command of its own. When the skill is not installed, herdr cannot be run, or it names no
agent, the answer is None and the caller reports a usage error that asks for `--from`.
"""

from __future__ import annotations

import importlib

from agent_fleet_lib.errors import FleetError
from agent_fleet_lib.skill_loader import require_skill


def pane_name(pane: str) -> str | None:
    """Return the name herdr gives the agent in `pane`, or None when it cannot be found."""
    try:
        require_skill("herdr")
        runner = importlib.import_module("herdr_lib.runner")
        agent = runner.get_agent(runner.HerdrRunner(), pane)
    except (FleetError, ImportError):
        return None
    return str(agent.get("name") or "") or None


def live_agents() -> list[dict]:
    """Return herdr's agent list rows, read through the herdr skill's runner (R-FLEET-005: never a cache).

    A herdr skill that is not installed is `missing_skill` (exit 13); a herdr failure is the skill's own error.
    """
    require_skill("herdr")
    runner = importlib.import_module("herdr_lib.runner")
    return list(runner.list_agents(runner.HerdrRunner()))
