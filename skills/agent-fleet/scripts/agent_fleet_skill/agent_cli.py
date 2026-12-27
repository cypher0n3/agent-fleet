"""The `agent` command of `fleet_agents.py`: what is running, set against the agents map.

Only `agent check` is built so far. `launch`, `relaunch`, `stop`, and `temp` also need the seat's session record and
the event log of the monitor, the budget rules of seat start, and trust records, none of which this skill has yet, so
the command refuses them as unknown until they exist (R-FLEET-124, R-FLEET-132).
"""

from __future__ import annotations

from agent_fleet_lib import fleet_config
from agent_fleet_lib.errors import UsageError
from agent_fleet_lib.input_repair import CommandSpec, Field, fold
from agent_fleet_lib.tolerant_cli import Command, Parsed

from . import agent_check
from .cli_run import Handled, Process

ACTIONS = ("check",)
COMMAND = Command(CommandSpec("agent", tuple(Field(item) for item in ("action", "name", "config", "fleet", "all")),
                              {}, changes=False),
                  frozenset({"all"}), frozenset(), ("action", "name"),
                  summary="Check what is running against the agents map")


def handle(operation: Parsed, process: Process, extra: list[dict]) -> Handled:
    """Run one `agent` operation and return its document."""
    given = operation.arguments
    action = fold(str(given.get("action") or ""))
    if action not in ACTIONS:
        raise UsageError(f"agent ACTION is one of {', '.join(ACTIONS)}", subject="action")
    config = fleet_config.load(given.get("config"), process.environ, process.cwd, given.get("fleet"))
    document = agent_check.check(config, process.agents(), bool(given.get("all")))
    notes = [*extra, *operation.notes]
    return {**document, **({"notes": notes} if notes else {})}, []
