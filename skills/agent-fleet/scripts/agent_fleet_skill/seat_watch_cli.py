"""The command line of `seat_watch.py`: watch a fleet's seats for one lease.

Satisfies R-FLEET-032 and docs/specs/agent-fleet.md#tooling-placement (one watcher for each fleet under the instance
lock `seat-watch.lock`, taken without waiting through the lock helper of the daemon's `daemon.lock`; a watcher that
finds it held writes nothing and exits `lock_held` (12) with an error record that says another seat-watch already
watches the fleet; it exits `0` after a lease, `usage_error` (2) on a bad fleet name, and `integrity_failure` (16) on
a bad policy), docs/specs/cli-tolerance.md (`--fleet-name` resolves to `--fleet`, and the fleet comes from
`FLEET_MONITOR_FLEET` or the work root's `fleet` key with a `defaulted` note), and R-OUT-018 (the service log lines go
to standard error, one flow mapping on a line).

The ports are made by `Process.ports`, so a test and a real run differ only in what that returns.
"""

from __future__ import annotations

import contextlib
import sys
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import TextIO

from agent_fleet_lib import fleet_config, records, tolerant_cli
from agent_fleet_lib.errors import FleetError, UsageError
from agent_fleet_lib.input_repair import CommandSpec, Field
from agent_fleet_lib.locked_file import locked
from agent_fleet_lib.tolerant_cli import Cli, Command

from . import cli_run, daemon_policy, event_writer, real_ports, seat_ports, state_paths
from .daemon_loop import PolicyInvalid
from .herdr_watch import kind_of
from .seat_watch import Herdr, Lists, Ports, Scope, SeatWatcher, Timing, service_line
from .watch_list import FileLists

DEFAULT_LEASE_MINUTES = 30
SPEC = CommandSpec("", (Field("fleet"), Field("config"), Field("lease_minutes")), {"fleet_name": "fleet"},
                   changes=True)
CLI = Cli((Command(SPEC, summary="Watch a fleet's seats and its hang watch list for one lease"),))


def _to_stderr(line: str) -> None:
    sys.stderr.write(line + "\n")
    sys.stderr.flush()


class SystemClock:
    """The real clock, over the process's own time and sleep."""

    def __init__(self, now: Callable, sleep: Callable[[float], None]) -> None:
        self.now, self.sleep = now, sleep


def build(environ: Mapping[str, str], fleet: str, tool_file: str | Path | None = None) -> tuple[Herdr, Lists]:
    """Return the real herdr port and hang watch list of `fleet`, the herdr skill found from the running tool."""
    kit, events = seat_ports.load_events(tool_file)
    lists: Lists = FileLists(environ, fleet, Path(__file__).parents[1] / "fleet_monitor_policy.py")
    return seat_ports.HerdrSeats(kit, events, environ), lists


@dataclass
class Process(cli_run.Process):
    """What the run reads from the process, and how the herdr port and the list are made."""

    ports: Callable[[Mapping[str, str], str], tuple[Herdr, Lists]] = build
    sleep: Callable[[float], None] = time.sleep
    log: Callable[[str], None] = _to_stderr


def load_scope(environ: Mapping[str, str], fleet: str) -> Scope:
    """Return the captains, their worker workspaces, and the miss count of the fleet's policy; a bad one is fatal.

    The only captain of a fleet that has no worker workspace owns the seats of its own workspace."""
    try:
        policy = daemon_policy.read(environ, fleet)
    except PolicyInvalid as error:
        raise FleetError("config_invalid", str(error), subject="policy") from error
    captains = real_ports.captains_of(real_ports.policy_document(environ, fleet))
    workspaces = {}
    for entry in captains:
        own = entry.get("worker_workspace_id")
        if own is None and len(captains) == 1:
            own = entry.get("workspace_id")
        if isinstance(own, str):
            workspaces[own] = entry["name"]
    return Scope(workspaces, policy.captains, policy.hang.miss_ticks)


def lease_seconds(given: object) -> int:
    """Return the lease in seconds: `--lease-minutes`, else 30 minutes; anything but a whole number of 1 or more is
    a usage error."""
    if given is None:
        return DEFAULT_LEASE_MINUTES * 60
    text = str(given)
    if not (text.isascii() and text.isdigit()) or int(text) < 1:
        raise UsageError("--lease-minutes must be a whole number of at least 1", subject="lease_minutes")
    return int(text) * 60


def _lock(folder: Path, log: Callable[[str], None]) -> contextlib.ExitStack:
    """Take the instance lock without waiting; a held lock is an error that says another watcher is running."""
    stack = contextlib.ExitStack()
    try:
        stack.enter_context(locked(folder / "seat-watch.lock", timeout=0))
    except FleetError as error:
        if error.code != "lock_timeout":
            raise
        log(service_line({"component": "seat-watch", "event": "lock_held"}))
        raise FleetError("lock_timeout", "another seat-watch already watches this fleet; this one exits without "
                                         "watching", subject=str(folder / "seat-watch.lock")) from error
    return stack


def _watch(operation: tolerant_cli.Parsed, process: Process, fleet: str) -> dict:
    lease = lease_seconds(operation.arguments.get("lease_minutes"))
    folder = state_paths.state_folder(process.environ, fleet)
    state_paths.ensure_folder(folder / state_paths.STATE_FILE, None)
    with _lock(folder, process.log):
        scope = load_scope(process.environ, fleet)
        herdr, lists = process.ports(process.environ, fleet)
        config = fleet_config.load(None, process.environ, real_ports.work_start(process.environ, fleet, process.cwd),
                                   fleet)

        def emit(event: str, subject: str, data: dict, detail: str | None) -> None:
            event_writer.record(process.environ, fleet, process.clock(), (event, subject, f"seat-watch@{fleet}"),
                                data, detail)

        watcher = SeatWatcher(fleet, folder / state_paths.STATE_FILE, scope,
                              Ports(herdr, lists, SystemClock(process.clock, process.sleep),
                                    lambda tui: kind_of(config.tuis.get(tui or ""))), emit, process.log,
                              Timing(lease_seconds=lease))
        summary = watcher.run()
    return {"result": records.result_record("unchanged", "seat-watch", fleet, str(folder)), "summary": summary}


def handle(operation: tolerant_cli.Parsed, process: cli_run.Process, shared: list[dict]) -> cli_run.Handled:
    """Run one operation: resolve its fleet, then watch for one lease."""
    notes = [*shared, *operation.notes]
    fleet = state_paths.resolve_fleet(operation.arguments.get("fleet"), process.environ, process.cwd,
                                      operation.arguments.get("config"), notes)
    return {**_watch(operation, process, fleet), **({"notes": notes} if notes else {})}, []


def main(argv: list[str] | None = None, stdout: TextIO | None = None, stderr: TextIO | None = None,
         process: Process | None = None) -> int:
    """Run the command line and return the exit status; every failure is an error record on standard output."""
    return cli_run.main(CLI, handle, argv, stdout, stderr, process or Process())
