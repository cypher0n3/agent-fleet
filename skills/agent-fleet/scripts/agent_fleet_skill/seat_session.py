"""The seat's `session` record in the monitor state file, the one field `fleet_agents` may write (R-STATE-057).

A seat the watch has not recorded yet is started here as `state: unknown` with its `session`, the one record this tool
may start (`monitor_state.CREATED`); the watch takes over its other fields.
"""

from __future__ import annotations

from collections.abc import Mapping

from agent_fleet_lib import identity, time_forms
from agent_fleet_lib.fleet_config import FleetConfig

from . import monitor_state, state_paths

OWNER = "fleet_agents"


def _address(config: FleetConfig, key: str) -> str:
    return identity.format_address(key.lower(), config.fleet)


def read(config: FleetConfig, environ: Mapping[str, str], key: str) -> dict | None:
    """Return the stored session record of the agent's seat (`state` and `id`), or None when there is none."""
    path = state_paths.state_file(environ, config.fleet)
    if not path.is_file():
        return None
    seat = monitor_state.load(path)["seats"].get(_address(config, key))
    return None if seat is None else seat.get("session")


def record(config: FleetConfig, process: object, key: str, state: str, session: str | None) -> None:
    """Store the session of the agent's seat, starting the seat's record and the state file when they are missing."""
    def change(body: dict) -> None:
        seat = body["seats"].setdefault(_address(config, key), {"state": "unknown"})
        seat["session"] = {"state": state, "id": session}

    monitor_state.update(state_paths.state_file(process.environ, config.fleet), OWNER, change,
                         time_forms.format_instant(process.clock()))
