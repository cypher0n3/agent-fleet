"""The command that makes the zone table from a local copy of CLDR's timezone.xml (R-WORKLOG-007)."""

from __future__ import annotations

from pathlib import Path

from agent_fleet_lib import fileio, fleet_config, records, tolerant_cli, yaml_subset
from agent_fleet_lib.errors import UsageError
from agent_fleet_lib.input_repair import CommandSpec, Field
from agent_fleet_lib.tolerant_cli import Cli, Command

from . import cldr
from .host import Host
from .zones import TABLE

CLI = Cli((Command(CommandSpec("", (Field("path", required=True),), changes=True), positionals=("path",),
                   summary="Make the zone table from a CLDR release's timezone.xml."),))


def main(argv: list[str], host: Host, table: Path = TABLE) -> int:
    """Write the table and return the exit status."""
    def command() -> dict:
        resolved = tolerant_cli.resolve(CLI, argv, host.stdin, host.environ,
                                        fleet_config.config_folder(host.environ))
        if resolved.help is not None:
            return resolved.help
        if len(resolved.operations) != 1:
            raise UsageError("Give one timezone.xml.", "path")
        parsed = resolved.operations[0]
        text = yaml_subset.dumps(cldr.read_table(host.cwd / str(parsed.arguments["path"])))
        changed = not table.is_file() or fileio.read_text(table) != text
        if changed:
            fileio.write_text_atomic(table, text)
        notes = [*resolved.notes, *parsed.notes]
        made = yaml_subset.loads(text)
        return {"result": records.result_record("updated" if changed else "unchanged", "zone_table",
                                                str(made["cldr_version"]), str(table)),
                "summary": {"zones": len(made["zones"]), "text": f"{len(made['zones'])} time zone names"},
                **({"notes": notes} if notes else {})}

    return records.run(command, host.stdout, host.stderr)
