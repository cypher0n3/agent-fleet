"""The `agent` command of `fleet_agents.py`: what is running, set against the agents map.

`agent check` and `agent launch` are built. `relaunch`, `stop`, and `temp` are not, so the command refuses them as
unknown until they exist (R-FLEET-124, R-FLEET-132).
"""

from __future__ import annotations

from agent_fleet_lib import fleet_config
from agent_fleet_lib.errors import UsageError
from agent_fleet_lib.input_repair import CommandSpec, Field, fold
from agent_fleet_lib.tolerant_cli import Command, Parsed

from . import agent_check, agent_launch
from .cli_run import Handled, Process

ACTIONS = ("check", "launch")
FIELDS = ("action", "name", "pane", "config", "fleet", "all", "dry_run", "over_allocation", "budget_override")
COMMAND = Command(CommandSpec("agent", tuple(Field(item) for item in FIELDS), {}, changes=True),
                  frozenset({"all", "dry_run", "over_allocation", "budget_override"}), frozenset(),
                  ("action", "name", "pane"), summary="Check what is running, or launch an agent")


def handle(operation: Parsed, process: Process, extra: list[dict]) -> Handled:
    """Run one `agent` operation and return its document."""
    given = operation.arguments
    action = fold(str(given.get("action") or ""))
    if action not in ACTIONS:
        raise UsageError(f"agent ACTION is one of {', '.join(ACTIONS)}", subject="action")
    config = fleet_config.load(given.get("config"), process.environ, process.cwd, given.get("fleet"))
    if action == "launch":
        if given.get("name") is None:
            raise UsageError("agent launch needs the agent NAME", subject="name")
        overrides = {"over_allocation": bool(given.get("over_allocation")),
                     "budget_override": bool(given.get("budget_override"))}
        document = agent_launch.launch(config, process, str(given["name"]), given.get("pane"), overrides,
                                       bool(given.get("dry_run")))
    else:
        document = agent_check.check(config, process.herdr().agents(), bool(given.get("all")))
    notes = [*extra, *operation.notes]
    return {**document, **({"notes": notes} if notes else {})}, []
