"""The command line of `meter_reader.py`: read a pool's meter, store the reading, and print it.

Satisfies R-FLEET-059 (`meter-read --fleet NAME POOL`; exit `0` for an ok reading, `target_not_ready` (14) for an
unreadable one, `usage_error` (2) for a bad fleet or pool, `integrity_failure` (16) for a bad policy), R-FLEET-107 (an
unreadable reading is an error record with its code from the closed list), R-FLEET-106 (the printed reading carries
its window's drift and early reset), R-FLEET-192 (`--dry-run` stores a reading that is marked `dry_run`), R-OUT-001.
"""

from __future__ import annotations

import sys
from typing import TextIO

from agent_fleet_lib import exit_help, fleet_config, records, tolerant_cli
from agent_fleet_lib.errors import FleetError, remedy
from agent_fleet_lib.input_repair import CommandSpec, Field
from agent_fleet_lib.tolerant_cli import Cli, Command

from . import meter
from .budget_cli import Process, load_policy, state_access

SPEC = CommandSpec("", (Field("pool", required=True), Field("fleet"), Field("dry_run")), {}, changes=True)
CLI = Cli((Command(SPEC, frozenset({"dry_run"}), frozenset(), ("pool",),
                   summary="Read a pool's meter and store the reading"),))


def _read(operation: tolerant_cli.Parsed, process: Process) -> dict:
    loaded = load_policy(operation.arguments, process)
    pool = loaded.budget.pool(str(operation.arguments["pool"]))
    reading, detail = meter.observe(pool, state_access(process, loaded.fleet), process.seams.audit, process.clock(),
                                    run=process.seams.run, dry_run=bool(operation.arguments.get("dry_run")))
    if reading["result"] != "ok":
        raise FleetError("meter_unreadable", f"the meter of {pool.name} is unreadable: {detail}", subject=pool.name,
                         meter_error=reading["error"],
                         remedies=[remedy("read it again", ["meter_reader.py", "--fleet", loaded.fleet, pool.name])])
    return {"result": {"pool": pool.name, **reading}}


def run(argv: list[str], process: Process) -> dict:
    """Run one call and return its document."""
    if [part.lower().replace("_", "-") for part in argv[:2]] == ["help", "exit-codes"]:
        return exit_help.help_document(argv[2] if len(argv) > 2 else None)
    resolved = tolerant_cli.resolve(CLI, argv, process.stdin, process.environ,
                                    fleet_config.config_folder(process.environ))
    if resolved.help is not None:
        return resolved.help
    notes = [*resolved.notes, *resolved.operations[0].notes]
    document = _read(resolved.operations[0], process)
    return {**document, **({"notes": notes} if notes else {})}


def main(argv: list[str] | None = None, stdout: TextIO | None = None, stderr: TextIO | None = None,
         process: Process | None = None) -> int:
    """Run the command line; the status is that of the error record, or 0."""
    return records.run(lambda: run(sys.argv[1:] if argv is None else argv, process or Process()),
                       stdout or sys.stdout, stderr or sys.stderr)
