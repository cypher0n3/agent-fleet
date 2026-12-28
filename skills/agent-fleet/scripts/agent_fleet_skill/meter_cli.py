"""The command line of `meter_reader.py`: read a pool's meter, store the reading, and print it.

Satisfies R-FLEET-059 (`meter-read --fleet NAME POOL`; exit `0` for an ok reading, `target_not_ready` (14) for an
unreadable one, `usage_error` (2) for a bad fleet or pool, `integrity_failure` (16) for a bad policy), R-FLEET-107 (an
unreadable reading is an error record with its code from the closed list), R-FLEET-106 (the printed reading carries
its window's drift and early reset), R-FLEET-192 (`--dry-run` stores a reading that is marked `dry_run`), R-OUT-001.
"""

from __future__ import annotations

from typing import TextIO

from agent_fleet_lib import tolerant_cli
from agent_fleet_lib.errors import FleetError, remedy
from agent_fleet_lib.input_repair import CommandSpec, Field
from agent_fleet_lib.tolerant_cli import Cli, Command

from . import cli_run, meter
from .budget_cli import Process, audit_of, load_policy, state_access

SPEC = CommandSpec("", (Field("pool", required=True), Field("fleet"), Field("dry_run")), {}, changes=True)
CLI = Cli((Command(SPEC, frozenset({"dry_run"}), frozenset(), ("pool",),
                   summary="Read a pool's meter and store the reading"),))


def _read(operation: tolerant_cli.Parsed, process: Process) -> dict:
    loaded = load_policy(operation.arguments, process)
    pool = loaded.budget.pool(str(operation.arguments["pool"]))
    reading, detail = meter.observe(pool, state_access(process, loaded.fleet), audit_of(process, loaded.fleet),
                                    process.clock(), run=process.seams.run,
                                    dry_run=bool(operation.arguments.get("dry_run")))
    if reading["result"] != "ok":
        raise FleetError("meter_unreadable", f"the meter of {pool.name} is unreadable: {detail}", subject=pool.name,
                         meter_error=reading["error"],
                         remedies=[remedy("read it again", ["meter_reader.py", "--fleet", loaded.fleet, pool.name])])
    return {"result": {"pool": pool.name, **reading}}


def handle(operation: tolerant_cli.Parsed, process: Process, shared: list[dict]) -> cli_run.Handled:
    """Read one pool's meter; return its document, with the notes of the call and of the operation."""
    notes = [*shared, *operation.notes]
    document = _read(operation, process)
    return {**document, **({"notes": notes} if notes else {})}, []


def main(argv: list[str] | None = None, stdout: TextIO | None = None, stderr: TextIO | None = None,
         process: Process | None = None) -> int:
    """Run the command line; the status is that of the error record, or 0."""
    return cli_run.main(CLI, handle, argv, stdout, stderr, process or Process())
