"""The command line of `fleet_unit_move.py`: `--fleet FLEET --label LABEL [--lock-seconds N]`.

Satisfies the helper of the "Installed Units" section of docs/specs/moved-specifications.md. The mover starts it
detached with the fleet and the label of its own job; it prints one document and a `Note:` line on standard error
for each job it loaded again, and exits with the status of its error when it could not finish.
"""

from __future__ import annotations

import sys
from typing import TextIO

from agent_fleet_lib import tolerant_cli
from agent_fleet_lib.errors import UsageError, remedy
from agent_fleet_lib.input_repair import CommandSpec, Field
from agent_fleet_lib.tolerant_cli import Command

from . import cli_run, unit_move
from .cli_run import Handled, Process
from .unit_move_launchd import Launchd

EXAMPLE = ["fleet_unit_move.py", "--fleet", "demo", "--label", "com.example.fleet-monitor.demo"]
FIELDS = (Field("fleet", required=True), Field("label", required=True), Field("lock_seconds"))
COMMAND = Command(CommandSpec("", FIELDS, {"fleet_name": "fleet", "job": "label"}, changes=True), frozenset(),
                  frozenset(), (), summary="Finish a fleet unit move: load the handed launchd job from its new plist")
CLI = tolerant_cli.Cli((COMMAND,))


def _seconds(given: dict) -> float:
    value = given.get("lock_seconds")
    if value is None:
        return unit_move.LOCK_SECONDS
    try:
        seconds = float(value)
    except ValueError:
        seconds = -1.0
    if seconds < 0:
        raise UsageError(f"--lock-seconds takes a number of seconds, not {value!r}", subject="lock_seconds",
                         remedies=[remedy("a corrected example", [*EXAMPLE, "--lock-seconds", "120"])])
    return seconds


def handler(launchd: Launchd, stderr: TextIO) -> cli_run.Handler:
    """Return the handler of one call, which holds the launchd and standard error."""

    def handle(operation: tolerant_cli.Parsed, process: Process, extra: list[dict]) -> Handled:
        given = operation.arguments
        move = unit_move.finish(str(given["fleet"]), str(given["label"]), dict(process.environ), launchd,
                                _seconds(given))
        for line in move.notes:
            stderr.write(line + "\n")
        document = {"result": {"outcome": "finished", "kind": "unit_move", "fleet": move.fleet, "label": move.label,
                               "reloaded": [job["label"] for job in move.data["jobs"] if job.get("reloaded")]}}
        notes = [*extra, *operation.notes]
        return {**document, **({"notes": notes} if notes else {})}, []

    return handle


def main(argv: list[str] | None = None, stdout: TextIO | None = None, stderr: TextIO | None = None,
         process: Process | None = None, launchd: Launchd | None = None) -> int:
    """Run the command line and return the exit status."""
    err = stderr or sys.stderr
    return cli_run.main(CLI, handler(launchd or Launchd(), err), argv, stdout, err, process)
