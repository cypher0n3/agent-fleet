"""The seat's `session` record in the monitor state file, the one field `fleet_agents` may write (R-STATE-057).

The state file lets this tool change the `session` of a seat that exists. The tool cannot start a seat's record
(`monitor_state.check_owner` refuses a second writer that adds a record, and a seat needs the watch's `state`), so
a seat the watch has not recorded yet gets no session and the call says so by returning False.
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


def record(config: FleetConfig, process: object, key: str, state: str, session: str | None) -> bool:
    """Store the session of the agent's seat; return False when the seat or the state file does not exist yet."""
    path = state_paths.state_file(process.environ, config.fleet)
    done: list[bool] = []

    def change(body: dict) -> None:
        seat = body["seats"].get(_address(config, key))
        if seat is not None:
            seat["session"] = {"state": state, "id": session}
            done.append(True)

    if path.is_file():
        monitor_state.update(path, OWNER, change, time_forms.format_instant(process.clock()))
    return bool(done)
