"""The hang watch list: read `hang_watch.yaml`, and add or remove an entry through `fleet-monitor-policy watch`.

Satisfies docs/specs/file-formats-agent-fleet.md#hang-watch-file (kind `agent-fleet-hang-watch`; `captains` maps a
captain's name to records of exactly one of `name` and `pane`; the command line writes a pane as `pane:<id>`) and
docs/specs/agent-fleet.md#fleet-monitor-daemon (the only writer is `fleet-monitor-policy watch`, so a drop and the seat
watcher's add go through that command). An entry is a lowercase herdr name, or `pane:<id>`.
"""

from __future__ import annotations

import sys
from collections.abc import Mapping
from pathlib import Path

from agent_fleet_lib import fleet_config, yaml_subset

from .herdr_ports import Run, system_run

FILE = "hang_watch.yaml"
KIND = "agent-fleet-hang-watch"
PREFIX = "pane:"


def list_file(environ: Mapping[str, str], fleet: str) -> Path:
    """Return the fleet's hang watch file."""
    return fleet_config.config_folder(environ) / "fleets" / fleet / FILE


def read(environ: Mapping[str, str], fleet: str, captain: str) -> list[str]:
    """Return the captain's entries; a missing, unreadable or malformed file is an empty list."""
    try:
        document = yaml_subset.loads(list_file(environ, fleet).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, yaml_subset.YamlError):
        return []
    captains = document.get("captains") if isinstance(document, dict) and document.get("kind") == KIND else None
    records = captains.get(captain) if isinstance(captains, dict) else None
    entries = []
    for record in records if isinstance(records, list) else []:
        if isinstance(record, dict) and isinstance(record.get("name"), str):
            entries.append(record["name"].lower())
        elif isinstance(record, dict) and isinstance(record.get("pane"), str):
            entries.append(PREFIX + record["pane"])
    return entries


def edit(script: Path, run: Run, environ: Mapping[str, str], fleet: str, action: str, captain: str,
         entry: str) -> str | None:
    """Run `watch add` or `watch remove`; return None when it succeeded, else the text it printed."""
    argv = [sys.executable, str(script), "watch", action, captain, entry, "--fleet", fleet]
    status, out = run(argv, None, environ)
    return None if not status else (out.strip() or f"fleet_monitor_policy.py exited {status}")


def remove(script: Path, run: Run, environ: Mapping[str, str], fleet: str, captain: str, entry: str) -> str | None:
    """Run `watch remove`; return None when it succeeded, else the text it printed."""
    return edit(script, run, environ, fleet, "remove", captain, entry)


class FileLists:
    """The hang watch list of one fleet: read from its file, written through `fleet-monitor-policy watch`."""

    def __init__(self, environ: Mapping[str, str], fleet: str, script: Path, run: Run = system_run) -> None:
        self.environ, self.fleet, self.script, self.run = environ, fleet, script, run

    def read(self, captain: str) -> list[str]:
        """Return the captain's entries."""
        return read(self.environ, self.fleet, captain)

    def add(self, captain: str, entry: str) -> str | None:
        """Add an entry; return None when done, else the error text."""
        return edit(self.script, self.run, self.environ, self.fleet, "add", captain, entry)

    def remove(self, captain: str, entry: str) -> str | None:
        """Remove an entry; return None when done, else the error text."""
        return remove(self.script, self.run, self.environ, self.fleet, captain, entry)
