"""The command line of `fleet_setup_check.py`: `[--config PATH] [--fleet NAME] [--dry-run] [--all]`.

Satisfies R-SETUP-004 (the YAML document, then the error block that ends in the summary line; exit `1` while a
finding remains, the attention convention of docs/specs/open-questions.md, with no error record), R-OUT-001, and the
tolerant command line of docs/specs/cli-tolerance.md (`--full` reads as `--all`).
"""

from __future__ import annotations

import sys
from typing import TextIO

from agent_fleet_lib import records, tolerant_cli
from agent_fleet_lib.input_repair import CommandSpec, Field
from agent_fleet_lib.tolerant_cli import Command, Parsed

from . import cli_run, setup_check, setup_report
from .cli_run import Handled, Process
from .setup_context import Context
from .setup_probe import Host

FIELDS = ("config", "fleet", "dry_run", "all")
COMMAND = Command(CommandSpec("", tuple(Field(name) for name in FIELDS), {"full": "all"}, changes=True),
                  frozenset({"dry_run", "all"}), summary="Report the local fleet setup and the safe fixes made")
CLI = tolerant_cli.Cli((COMMAND,))


def handle(operation: Parsed, process: Process, extra: list[dict], host: Host) -> Handled:
    """Run the check once and return its document."""
    given = operation.arguments
    notes = [*extra, *operation.notes]
    dry_run = bool(given.get("dry_run"))
    config, error, refused = setup_check.load(given.get("config"), given.get("fleet"), process.environ, process.cwd,
                                              notes, dry_run)
    context = Context(config, process.environ, host, dry_run, notes)
    return setup_check.check(context, given.get("config"), error, refused, bool(given.get("all")))[0], []


def main(argv: list[str] | None = None, stdout: TextIO | None = None, stderr: TextIO | None = None,
         process: Process | None = None, host: Host | None = None) -> int:
    """Run the command line and return the exit status; the error block follows the document."""
    stdout, stderr = stdout or sys.stdout, stderr or sys.stderr
    done: list = []

    def command() -> dict:
        document, status, _afters = cli_run.run(CLI, lambda op, proc, extra: handle(op, proc, extra, host or Host()),
                                                sys.argv[1:] if argv is None else argv, process or Process())
        done.extend([status, document])
        return document

    status = records.run(command, stdout, stderr)
    if status or not done:
        return status
    if "items" in done[1]:
        stdout.write(setup_report.error_block(done[1]["items"]))
    return done[0]
