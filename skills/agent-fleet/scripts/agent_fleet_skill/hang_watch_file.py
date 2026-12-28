"""The hang watch list, kind `agent-fleet-hang-watch`: the one writer, behind `fleet_monitor_policy.py watch`.

Satisfies R-FMT-024, R-FMT-025, R-STATE-038 and docs/specs/file-formats-agent-fleet.md#hang-watch-file. The file is
`hang_watch.yaml` in the fleet's configuration folder and holds `captains`, a map from a captain's name to a list of
records of exactly one of `name` (a herdr name in lowercase) and `pane` (a pane id; `pane:<id>` on the command line).
Each edit takes the file's lock, copies the old file to a backup, and writes the checked result atomically.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from datetime import datetime
from pathlib import Path

from agent_fleet_lib import envelope, fleet_config
from agent_fleet_lib.file_kinds import SCHEMA_VERSIONS
from agent_fleet_lib.schema_lite import Schema

from . import backups

KIND = "agent-fleet-hang-watch"
FILE_NAME = "hang_watch.yaml"
PANE_PREFIX = "pane:"
_ONE = {"type": "string", "minLength": 1}
SCHEMA = Schema(KIND, SCHEMA_VERSIONS[KIND], {
    "type": "object", "additionalProperties": False, "required": ["schema", "kind", "captains"],
    "properties": {
        "schema": {"const": SCHEMA_VERSIONS[KIND]}, "kind": {"const": KIND},
        "captains": {"type": "object", "additionalProperties": {"type": "array", "items": {"oneOf": [
            {"type": "object", "additionalProperties": False, "required": ["name"], "properties": {"name": _ONE}},
            {"type": "object", "additionalProperties": False, "required": ["pane"], "properties": {"pane": _ONE}}]}}}}})


def path(environ: Mapping[str, str], fleet: str) -> Path:
    """Return the watch file of `fleet`."""
    return fleet_config.config_folder(environ) / "fleets" / fleet / FILE_NAME


def record(target: str) -> dict:
    """Return the watch record of a command-line target: `pane:<id>` is a pane, anything else a lowercase name."""
    return {"pane": target[len(PANE_PREFIX):]} if target.startswith(PANE_PREFIX) else {"name": target.lower()}


def load(file: Path) -> dict:
    """Return the `captains` map, empty when the file does not exist yet."""
    return envelope.load(file, SCHEMA)["captains"] if file.is_file() else {}


def _captain(captains: dict, name: str) -> str:
    return next((key for key in captains if key.lower() == name.lower()), name)


def edit(file: Path, action: str, captain: str, target: str, moment: datetime, keep: int) -> bool:
    """Add or remove one record under the lock, backing the old file up first; return whether anything changed."""
    wanted = record(target)
    changed: list[bool] = []

    def change(body: dict) -> None:
        captains = body["captains"]
        key = _captain(captains, captain)
        items = captains.get(key, [])
        if (wanted in items) == (action == "add"):
            return
        backups.make(file, f"watch-{action}", moment, keep)
        changed.append(True)
        items = [*items, wanted] if action == "add" else [item for item in items if item != wanted]
        if items:
            captains[key] = items
        else:
            captains.pop(key, None)

    update(file, change)
    return bool(changed)


def update(file: Path, change: Callable[[dict], None]) -> dict:
    """Change the body under the file's lock; a missing file starts with no captains."""
    file.parent.mkdir(parents=True, exist_ok=True)
    return envelope.update(file, SCHEMA, change, lambda: {"captains": {}})
