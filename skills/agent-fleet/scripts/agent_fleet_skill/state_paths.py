"""Where a fleet's state lives, and which fleet a call is about.

Satisfies R-FLEET-024 (everything the daemon owns is instanced by fleet name under one state folder per fleet,
`${XDG_STATE_HOME:-~/.local/state}/fleet-monitor/<fleet>/`, a blank variable read as unset), R-STATE-039 (one monitor
state file for each fleet), and the derived `--fleet` default of docs/specs/cli-tolerance.md (the switch, else
`FLEET_MONITOR_FLEET`, else the work root's `fleet` key, the last two reported with a `defaulted` note).
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path

from agent_fleet_lib import fleet_config, records
from agent_fleet_lib.errors import UsageError
from agent_fleet_lib.identity import check_name

STATE_FILE = "state.yaml"
EVENT_LOG = "event_log.yaml"
FOLDER_NAME = "fleet-monitor"


def state_folder(environ: Mapping[str, str], fleet: str) -> Path:
    """Return the state folder of `fleet`: `${XDG_STATE_HOME:-~/.local/state}/fleet-monitor/<fleet>`."""
    base = environ.get("XDG_STATE_HOME", "").strip()
    home = environ.get("HOME", "").strip()
    return (Path(base) if base else Path(home or Path.home()) / ".local" / "state") / FOLDER_NAME / check_name(
        fleet, "fleet")


def state_file(environ: Mapping[str, str], fleet: str) -> Path:
    """Return the path of the monitor state file of `fleet`."""
    return state_folder(environ, fleet) / STATE_FILE


def event_log_file(environ: Mapping[str, str], fleet: str) -> Path:
    """Return the path of the event log of `fleet`."""
    return state_folder(environ, fleet) / EVENT_LOG


def resolve_fleet(given: object, environ: Mapping[str, str], cwd: Path, config_flag: object,
                  notes: list[dict]) -> str:
    """Return the fleet name: `given`, else `FLEET_MONITOR_FLEET`, else the work root's `fleet` key.

    A name taken from the environment or the configuration is noted as `defaulted`. No name is a usage error.
    """
    if given:
        return check_name(str(given), "fleet")
    name = environ.get(fleet_config.FLEET_VARIABLE, "").strip() or None
    if name is None:
        name = fleet_config.load(None if config_flag is None else str(config_flag), environ, cwd).fleet
    if name is None:
        raise UsageError(f"name the fleet with --fleet or {fleet_config.FLEET_VARIABLE}", subject="fleet")
    notes.append(records.note("defaulted", switch="fleet", new=name))
    return check_name(name, "fleet")


def ensure_folder(path: Path, notes: list[dict] | None) -> None:
    """Create the folder of a state file that is about to be written, with a `created` note when it was missing."""
    if not path.parent.is_dir():
        path.parent.mkdir(parents=True, exist_ok=True)
        if notes is not None:
            notes.append(records.note("created", file=str(path.parent)))
