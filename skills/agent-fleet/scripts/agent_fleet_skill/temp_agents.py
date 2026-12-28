"""The record of temporary agents, kind `agent-fleet-temp-agents`: `temp-agents.yaml` in the
quartermaster's state folder.

Satisfies R-FLEET-221, R-FMT-024 and docs/specs/file-formats-agent-fleet.md#temporary-agents-file: one row for each
temporary agent with its `fleet`, `agent`, `pane`, and `started_at`, written under the file's lock. A row matches a live
seat only by both agent name and pane. The folder is the one the budget tools use, `<state>/quartermaster/`.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from pathlib import Path

from agent_fleet_lib import envelope
from agent_fleet_lib.file_kinds import SCHEMA_VERSIONS
from agent_fleet_lib.schema_lite import Schema

KIND = "agent-fleet-temp-agents"
FILE_NAME = "temp-agents.yaml"
_STRING = {"type": "string", "minLength": 1}
SCHEMA = Schema(KIND, SCHEMA_VERSIONS[KIND], {
    "type": "object", "additionalProperties": False, "required": ["schema", "kind", "agents"],
    "properties": {
        "schema": {"const": SCHEMA_VERSIONS[KIND]}, "kind": {"const": KIND},
        "agents": {"type": "array", "items": {
            "type": "object", "additionalProperties": False, "required": ["fleet", "agent", "pane", "started_at"],
            "properties": {"fleet": _STRING, "agent": _STRING, "pane": _STRING,
                           "started_at": {"type": "string", "x-format": "instant"}}}}}})


def path(environ: Mapping[str, str]) -> Path:
    """Return the file in the quartermaster's state folder."""
    base = environ.get("XDG_STATE_HOME", "").strip()
    home = environ.get("HOME", "").strip()
    return (Path(base) if base else Path(home or Path.home()) / ".local" / "state") / "quartermaster" / FILE_NAME


def load(file: Path) -> list[dict]:
    """Return the rows, or none when the file does not exist yet."""
    return envelope.load(file, SCHEMA)["agents"] if file.is_file() else []


def update(file: Path, change: Callable[[list[dict]], None]) -> list[dict]:
    """Change the rows under the file's lock and write them back checked; a missing file starts empty."""
    file.parent.mkdir(parents=True, exist_ok=True)
    return envelope.update(file, SCHEMA, lambda body: change(body["agents"]), lambda: {"agents": []})["agents"]
