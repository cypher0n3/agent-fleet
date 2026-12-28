"""The command line of `fleet_monitor.py`: `run` the daemon and `status` of its heartbeat.

Satisfies R-STATE-018 and docs/specs/agent-fleet.md#fleet-monitor-daemon (one daemon per fleet under the instance
lock `daemon.lock`, exit `lock_held` (12) when another holds it, exit 16 for a config-fatal error, SIGTERM and SIGINT
only ask the loop to stop so the send under way finishes), docs/specs/agent-fleet.md#daemon-liveness (`status` reads
the state and prints `heartbeat`, `age_seconds`, `tick_seconds`, and `stale`), and docs/specs/cli-tolerance.md.

`run --launchd` is the mode of the launchd template (docs/specs/agent-fleet.md#outside-watchdog): an error that
normally exits 11 or 16 is printed as the cause and exits 0, so launchd's `KeepAlive.SuccessfulExit=false` does not
restart it in a loop; the status codes and every other failure stay as they are.

The daemon's ports are made by `Process.ports`, so a test and a real run differ only in what that returns; the
default, `real_ports.build`, reads herdr, the board, and the sender from the fleet's files.
"""

from __future__ import annotations

import signal
import threading
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from datetime import datetime
from typing import TextIO

from agent_fleet_lib import records, time_forms, tolerant_cli
from agent_fleet_lib.errors import FleetError
from agent_fleet_lib.exit_codes import CODES
from agent_fleet_lib.input_repair import CommandSpec, Field
from agent_fleet_lib.locked_file import locked
from agent_fleet_lib.tolerant_cli import Cli, Command

from . import cli_run, daemon_health, daemon_policy, event_writer, monitor_state, real_ports, state_paths
from .daemon_loop import ConfigFatal, Daemon
from .daemon_ports import Clock, Ports

TABLE = {
    "run": ("Run the fleet-monitor daemon for one fleet", "fleet config max_ticks launchd"),
    "status": ("Print the daemon's heartbeat and whether it is stale", "fleet config"),
}


LAUNCHD_QUIET = (CODES["old_format"], CODES["integrity_failure"])


def _command(name: str) -> Command:
    summary, names = TABLE[name]
    fields = tuple(Field(item) for item in names.split())
    flags = frozenset({"launchd"}) if name == "run" else frozenset()
    return Command(CommandSpec(name, fields, {"fleet_name": "fleet"}, changes=name == "run"), flags, summary=summary)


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


@dataclass
class Process(cli_run.Process):
    """What the run reads from the process, and how the daemon's ports and its stop are made."""

    ports: Callable[[Mapping[str, str], str, Clock], Ports] = real_ports.build
    clock_for: Callable[[threading.Event, Callable[[], datetime]], Clock] = WaitingClock
    signals: bool = True


def _status(process: Process, fleet: str) -> dict:
    state = state_paths.state_file(process.environ, fleet)
    policy = daemon_policy.read(process.environ, fleet)
    if not state.exists():
        raise FleetError("file_missing", f"{state} does not exist; the daemon has not run", subject=str(state))
    body = monitor_state.load(state)
    heartbeat, now = body.get("heartbeat"), process.clock()
    late = daemon_health.stale_age(body, now, policy.tick_seconds)
    age = None if heartbeat is None else int((now - time_forms.parse(heartbeat["at"])).total_seconds())
    return {"status": {"heartbeat": heartbeat, "age_seconds": age, "tick_seconds": policy.tick_seconds,
                       "stale": heartbeat is None or late is not None}}


def _run(operation: tolerant_cli.Parsed, process: Process, fleet: str) -> dict:
    folder = state_paths.state_folder(process.environ, fleet)
    state_paths.ensure_folder(folder / "state.yaml", None)
    stop = threading.Event()
    clock = process.clock_for(stop, process.clock)

    def emit(event: str, subject: str, data: dict, detail: str | None) -> None:
        event_writer.record(process.environ, fleet, process.clock(), (event, subject, f"fleet-monitor@{fleet}"),
                            data, detail)

    changed = real_ports.policy_changes(process.environ, fleet)

    def make() -> Ports:
        """Return the ports of the policy as it is now, each carrying the renewal that makes the next ones."""
        ports = process.ports(process.environ, fleet, clock)
        return replace(ports, upkeep=replace(ports.upkeep, renew=renew))

    def renew() -> Ports | None:
        """Return new ports when the policy changed, so new captains, workspaces, and `notify` settings take effect."""
        take = changed()
        if take is None:
            return None
        try:
            ports = make()
        except FleetError:
            return None
        take()
        return ports

    daemon = Daemon(folder, daemon_policy.reader(process.environ, fleet), make(), emit, stop.is_set)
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


def handle(operation: tolerant_cli.Parsed, process: cli_run.Process, shared: list[dict]) -> cli_run.Handled:
    """Run one operation: resolve its fleet, then `run` or `status`."""
    notes = [*shared, *operation.notes]
    fleet = state_paths.resolve_fleet(operation.arguments.get("fleet"), process.environ, process.cwd,
                                      operation.arguments.get("config"), notes)
    try:
        document = _run(operation, process, fleet) if operation.command == "run" else _status(process, fleet)
    except FleetError as error:
        if not operation.arguments.get("launchd") or error.exit_code not in LAUNCHD_QUIET:
            raise
        document = {"error": error.record()}
    return {**document, **({"notes": notes} if notes else {})}, []


def main(argv: list[str] | None = None, stdout: TextIO | None = None, stderr: TextIO | None = None,
         process: Process | None = None) -> int:
    """Run the command line and return the exit status; every failure is an error record on standard output."""
    return cli_run.main(CLI, handle, argv, stdout, stderr, process or Process())
