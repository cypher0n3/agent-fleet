"""What every tool of the agent-fleet skill shares at its entry: the process it reads, one call run, and the exit.

Satisfies R-OUT-001 (one YAML document), R-STATE-036 (the exit status is the error's, a failed batch operation's,
or the code a handler names under `exit`), R-FLEET-151 to R-FLEET-156 (`--input` documents and piped batches),
R-MAIL-010 (a handler's moves and writes that must follow the print run after the document was printed and flushed).
"""

from __future__ import annotations

import os
import sys
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import TextIO

from agent_fleet_lib import exit_codes, exit_help, fleet_config, records, time_forms, tolerant_cli

from . import delegate, herdr_live, herdr_names, notional_gate_seam
from . import seat_start as seat_start_module

After = Callable[[], None]
Handled = tuple[dict, list[After]]
Handler = Callable[[tolerant_cli.Parsed, "Process", list[dict]], Handled]


@dataclass(frozen=True)
class Tools:
    """What a command calls out to besides herdr: the seat-start check and another tool's command line."""

    seat_start: seat_start_module.SeatStart = seat_start_module.check
    run_tool: Callable[[Path, list[str], Mapping[str, str]], dict] = delegate.run
    notional_gate: Callable[[Mapping[str, str], str, dict], dict] = notional_gate_seam.unwired


@dataclass
class Process:
    """What the run reads from the process: environment, working folder, clock, input, and the herdr lookups."""

    environ: Mapping[str, str] = field(default_factory=lambda: os.environ)
    cwd: Path = field(default_factory=Path.cwd)
    clock: Callable[[], datetime] = time_forms.now_datetime
    stdin: TextIO = field(default_factory=lambda: sys.stdin)
    pane_name: Callable[[str], str | None] = herdr_names.pane_name
    herdr_factory: Callable[[Mapping[str, str]], object] = herdr_live.Live
    tools: Tools = field(default_factory=Tools)

    def herdr(self) -> object:
        """Return the herdr seam: a live one, or the fake a test gave."""
        return self.herdr_factory(self.environ)

    def in_pane(self) -> bool:
        """Whether the caller runs inside a herdr pane."""
        return bool(self.environ.get("HERDR_PANE_ID")) or self.environ.get("HERDR_ENV") == "1"


def run(cli: tolerant_cli.Cli, handle: Handler, argv: list[str], process: Process) -> tuple[dict, int, list[After]]:
    """Run one call; return its document, its exit status, and the actions to take once it is printed.

    A handler names a nonzero status for a document that is not an error, such as a check with findings, as
    `exit: <reason>` in the document; the key is taken out of it.
    """
    if [part.lower().replace("_", "-") for part in argv[:2]] == ["help", "exit-codes"]:
        return exit_help.help_document(argv[2] if len(argv) > 2 else None), 0, []
    resolved = tolerant_cli.resolve(cli, argv, process.stdin, process.environ,
                                    fleet_config.config_folder(process.environ))
    if resolved.help is not None:
        return resolved.help, 0, []
    afters: list[After] = []
    statuses: list[int] = []

    def one(operation: tolerant_cli.Parsed) -> dict:
        document, after = handle(operation, process, resolved.notes)
        afters.extend(after)
        statuses.append(exit_codes.CODES[document.pop("exit")] if "exit" in document else 0)
        return document

    if len(resolved.operations) == 1:
        return one(resolved.operations[0]), statuses[0], afters
    document, failed = tolerant_cli.run_batch(resolved.operations, one)
    return document, failed or next((code for code in statuses if code), 0), afters


def main(cli: tolerant_cli.Cli, handle: Handler, argv: list[str] | None = None, stdout: TextIO | None = None,
         stderr: TextIO | None = None, process: Process | None = None) -> int:
    """Run the command line and return the exit status; every failure is an error record on standard output.

    The actions a command returns run only after its document was printed and flushed.
    """
    stdout, stderr = stdout or sys.stdout, stderr or sys.stderr
    done: list = []

    def command() -> dict:
        document, status, afters = run(cli, handle, sys.argv[1:] if argv is None else argv, process or Process())
        done.extend([status, afters])
        return document

    status = records.run(command, stdout, stderr)
    if status or not done:
        return status
    stdout.flush()

    def make_moves() -> None:
        for move in done[1]:
            move()

    return records.run(lambda: make_moves() or None, stdout, stderr) or done[0]
