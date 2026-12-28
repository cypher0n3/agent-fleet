"""The command line of `fleet_monitor.py`: `run` the daemon and `status` of its heartbeat.

Satisfies R-STATE-018 and docs/specs/agent-fleet.md#fleet-monitor-daemon (one daemon per fleet under the instance
lock `daemon.lock`, exit `lock_held` (12) when another holds it, exit 16 for a config-fatal error, SIGTERM and SIGINT
only ask the loop to stop so the send under way finishes), docs/specs/agent-fleet.md#daemon-liveness (`status` reads
the state and prints `heartbeat`, `age_seconds`, `tick_seconds`, and `stale`), and docs/specs/cli-tolerance.md.

The daemon's ports are made by `Process.ports`, so a test and a real run differ only in what that returns. The
herdr fleet reader and the board source are not built yet, so the default `Process.ports` refuses to start.
"""

from __future__ import annotations

import os
import signal
import sys
import threading
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import TextIO

from agent_fleet_lib import exit_help, fleet_config, records, time_forms, tolerant_cli
from agent_fleet_lib.errors import FleetError
from agent_fleet_lib.input_repair import CommandSpec, Field
from agent_fleet_lib.locked_file import locked
from agent_fleet_lib.tolerant_cli import Cli, Command

from . import daemon_health, daemon_policy, event_writer, monitor_state, state_paths
from .daemon_loop import ConfigFatal, Daemon
from .daemon_ports import Board, Clock, FleetReader, Sender

Ports = tuple[FleetReader, Board, Sender]
TABLE = {
    "run": ("Run the fleet-monitor daemon for one fleet", "fleet config max_ticks"),
    "status": ("Print the daemon's heartbeat and whether it is stale", "fleet config"),
}


def _command(name: str) -> Command:
    summary, names = TABLE[name]
    fields = tuple(Field(item) for item in names.split())
    return Command(CommandSpec(name, fields, {"fleet_name": "fleet"}, changes=name == "run"), summary=summary)


CLI = Cli(tuple(_command(name) for name in TABLE))


class WaitingClock:
    """The real clock; its sleep ends early when the stop event is set."""

    def __init__(self, stop: threading.Event, now: Callable[[], datetime]) -> None:
        self.stop, self.current = stop, now

    def now(self) -> datetime:
        """Return the current instant."""
        return self.current()

    def sleep(self, seconds: float) -> None:
        """Wait up to `seconds`, or until a stop is requested."""
        self.stop.wait(seconds)


def refuse_ports(_environ: Mapping[str, str], _fleet: str) -> Ports:
    """Refuse to start: the herdr fleet reader and the board source are not built yet."""
    raise FleetError("internal_error", "the fleet reader and the board source are not built yet, so the daemon "
                     "cannot run against herdr", subject="ports")


@dataclass
class Process:
    """What the run reads from the process: environment, working folder, clock, input, and the daemon's ports."""

    environ: Mapping[str, str] = field(default_factory=lambda: os.environ)
    cwd: Path = field(default_factory=Path.cwd)
    clock: Callable[[], datetime] = time_forms.now_datetime
    stdin: TextIO = field(default_factory=lambda: sys.stdin)
    ports: Callable[[Mapping[str, str], str], Ports] = refuse_ports
    clock_for: Callable[[threading.Event, Callable[[], datetime]], Clock] = WaitingClock
    signals: bool = True


def _status(operation: tolerant_cli.Parsed, process: Process, fleet: str) -> dict:
    del operation
    state = state_paths.state_file(process.environ, fleet)
    policy = daemon_policy.read(process.environ, fleet)
    if not state.exists():
        raise FleetError("file_missing", f"{state} does not exist; the daemon has not run", subject=str(state))
    body = monitor_state.load(state)
    heartbeat = body.get("heartbeat")
    result: dict = {"tick_seconds": policy.tick_seconds}
    late = None if heartbeat is None else daemon_health.stale_age(body, process.clock(), policy.tick_seconds)
    result["heartbeat"] = heartbeat
    result["age_seconds"] = None if heartbeat is None else int(
        (process.clock() - time_forms.parse(heartbeat["at"])).total_seconds())
    result["stale"] = heartbeat is None or late is not None
    return {"status": result}


def _run(operation: tolerant_cli.Parsed, process: Process, fleet: str) -> dict:
    folder = state_paths.state_folder(process.environ, fleet)
    state_paths.ensure_folder(folder / "x", None)
    stop = threading.Event()
    ports = process.ports(process.environ, fleet)

    def emit(event: str, subject: str, data: dict, detail: str | None) -> None:
        event_writer.record(process.environ, fleet, process.clock(), (event, subject, f"fleet-monitor@{fleet}"),
                            data, detail)

    daemon = Daemon(folder, daemon_policy.reader(process.environ, fleet), ports,
                    process.clock_for(stop, process.clock), emit, stop.is_set)
    if process.signals:
        for number in (signal.SIGTERM, signal.SIGINT):
            signal.signal(number, lambda _number, _frame: stop.set())
    maximum = operation.arguments.get("max_ticks")
    with locked(folder / "daemon.lock", timeout=0):
        try:
            daemon.run(None if maximum is None else int(maximum))
        except ConfigFatal as error:
            raise FleetError("config_invalid", str(error), subject="policy") from error
    return {"result": records.result_record("unchanged", "daemon", fleet, str(folder))}


def run(argv: list[str], process: Process) -> tuple[dict, int]:
    """Run one call; return the document and the exit status."""
    if [part.lower().replace("_", "-") for part in argv[:2]] == ["help", "exit-codes"]:
        return exit_help.help_document(argv[2] if len(argv) > 2 else None), 0
    resolved = tolerant_cli.resolve(CLI, argv, process.stdin, process.environ,
                                    fleet_config.config_folder(process.environ))
    if resolved.help is not None:
        return resolved.help, 0
    operation = resolved.operations[0]
    notes = [*resolved.notes, *operation.notes]
    fleet = state_paths.resolve_fleet(operation.arguments.get("fleet"), process.environ, process.cwd,
                                      operation.arguments.get("config"), notes)
    handler = {"run": _run, "status": _status}[operation.command]
    document = handler(operation, process, fleet)
    return {**document, **({"notes": notes} if notes else {})}, 0


def main(argv: list[str] | None = None, stdout: TextIO | None = None, stderr: TextIO | None = None,
         process: Process | None = None) -> int:
    """Run the command line and return the exit status; every failure is an error record on standard output."""
    status = [0]

    def command() -> dict:
        document, status[0] = run(sys.argv[1:] if argv is None else argv, process or Process())
        return document

    failed = records.run(command, stdout or sys.stdout, stderr or sys.stderr)
    return failed or status[0]
