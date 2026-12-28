"""The command line of `fleet_agents.py`: the `entry` command edits the agents map and `agent` acts on what runs."""

from __future__ import annotations

from typing import TextIO

from agent_fleet_lib import tolerant_cli

from . import agent_cli, cli_run, entry_cli
from .cli_run import Handled, Process

CLI = tolerant_cli.Cli((entry_cli.COMMAND, agent_cli.COMMAND))


def handle(operation: tolerant_cli.Parsed, process: Process, extra: list[dict]) -> Handled:
    """Run one operation with the handler of its command."""
    return (agent_cli if operation.command == "agent" else entry_cli).handle(operation, process, extra)


def main(argv: list[str] | None = None, stdout: TextIO | None = None, stderr: TextIO | None = None,
         process: Process | None = None) -> int:
    """Run the command line and return the exit status."""
    return cli_run.main(CLI, handle, argv, stdout, stderr, process)
