"""The `agent` command of `fleet_agents.py`: what is running, set against the agents map, and its lifecycle.

`agent check`, `launch`, `relaunch`, `stop`, and `temp` are built (R-FLEET-124, R-FLEET-132, R-FLEET-221).
"""

from __future__ import annotations

from agent_fleet_lib import fleet_config
from agent_fleet_lib.errors import UsageError
from agent_fleet_lib.input_repair import CommandSpec, Field, fold
from agent_fleet_lib.tolerant_cli import Command, Parsed

from . import agent_check, agent_launch, agent_options, agent_relaunch, agent_temp
from .cli_run import Handled, Process

ACTIONS = ("check", "launch", "relaunch", "stop", "temp")
SWITCHES = ("all", "dry_run", "over_allocation", "budget_override", "clean", "trust")
FIELDS = ("action", "name", "pane", "config", "fleet", "session", "wait", *SWITCHES)
COMMAND = Command(CommandSpec("agent", tuple(Field(item) for item in FIELDS), {}, changes=True),
                  frozenset(SWITCHES), frozenset(), ("action", "name", "pane"),
                  summary="Check what is running, or launch, relaunch, stop, or record an agent")


def _options(given: dict) -> agent_options.Options:
    try:
        wait = int(given.get("wait") or 0)
    except ValueError as error:
        raise UsageError("--wait takes a whole number of seconds", subject="wait") from error
    if wait < 0:
        raise UsageError("--wait takes a whole number of seconds", subject="wait")
    return agent_options.Options(
        given.get("pane"), given.get("session"), wait,
        overridden=tuple(key for key in ("over_allocation", "budget_override") if given.get(key)),
        **{key: bool(given.get(key)) for key in ("clean", "dry_run", "trust")})


def handle(operation: Parsed, process: Process, extra: list[dict]) -> Handled:
    """Run one `agent` operation and return its document."""
    given = operation.arguments
    action = fold(str(given.get("action") or ""))
    if action not in ACTIONS:
        raise UsageError(f"agent ACTION is one of {', '.join(ACTIONS)}", subject="action")
    config = fleet_config.load(given.get("config"), process.environ, process.cwd, given.get("fleet"))
    notes = [*extra, *operation.notes]
    if action == "check":
        document = agent_check.check(config, process.herdr().agents(), bool(given.get("all")))
    else:
        if given.get("name") is None:
            raise UsageError(f"agent {action} needs the agent NAME", subject="name")
        name, options = str(given["name"]), _options(given)
        if action == "launch":
            document = agent_launch.launch(config, process, name, options)
        elif action == "relaunch":
            document = agent_relaunch.relaunch(config, process, name, options, notes)
        elif action == "stop":
            document = agent_relaunch.stop(config, process, name, options)
        else:
            document = agent_temp.temp(config, process, name)
    return {**document, **({"notes": notes} if notes else {})}, []
