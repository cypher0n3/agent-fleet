"""The daemon's own health: its state, the degraded conditions it holds, its backoff, and its heartbeat.

Satisfies R-STATE-015 (`degraded.DAEMON`: starting, running, backing_off, stopped), R-STATE-040 (the `degraded` map
of the monitor state file is the record of which conditions are active, so a condition already active writes
nothing again), and docs/specs/agent-fleet.md#daemon-liveness (a heartbeat is written at the end of every completed
tick with the time the next tick is due, and it is stale once that time and one more `tick_seconds` have passed).
These functions change a state body in place and return whether anything changed; the loop saves it and writes the
`degraded` and `recovered` events.
"""

from __future__ import annotations

from datetime import datetime, timedelta

from agent_fleet_lib import time_forms
from agent_fleet_lib.machine_tables import DAEMON

COMPONENT = "fleet-monitor"
PREFIX = "fleet-monitor."
MAX_BACKOFF_SECONDS = 3600
MIN_SLEEP_SECONDS = 60


def key(condition: str) -> str:
    """Return the `degraded` map key of one of the daemon's conditions."""
    return f"{PREFIX}{condition}"


def set_condition(body: dict, condition: str, at: str, detail: str | None = None) -> bool:
    """Record an active condition; return False, changing nothing, when it is already active."""
    if key(condition) in body["degraded"]:
        return False
    entry = {"component": COMPONENT, "condition": condition, "since": at}
    if detail is not None:
        entry["detail"] = detail
    body["degraded"][key(condition)] = entry
    return True


def clear_condition(body: dict, condition: str) -> bool:
    """Remove an active condition; return False when it was not active."""
    return body["degraded"].pop(key(condition), None) is not None


def active(body: dict) -> list[dict]:
    """Return the daemon's active conditions, for the `degraded` warning of the next wake."""
    return [entry for name, entry in body["degraded"].items() if name.startswith(PREFIX)]


def move(body: dict, requested: str, at: str, backoff_seconds: int = 0) -> None:
    """Move the daemon to a state through its machine, starting the record when there is none."""
    daemon = body.get("daemon")
    if daemon is None:
        daemon = body["daemon"] = {"state": "starting", "backoff_seconds": 0, "since": at}
    if requested == "backing_off" and daemon["state"] == "starting":
        DAEMON.transition(daemon, "running", subject="daemon")
    if requested == "starting" and daemon["state"] != "stopped":
        DAEMON.transition(daemon, "stopped", subject="daemon")
    if daemon["state"] != requested:
        DAEMON.transition(daemon, requested, subject="daemon")
        daemon["since"] = at
    daemon["backoff_seconds"] = backoff_seconds


def next_backoff(current: int, tick_seconds: int) -> int:
    """Return the next delay: `tick_seconds` first, then doubled, never above an hour."""
    return min(MAX_BACKOFF_SECONDS, tick_seconds if current <= 0 else current * 2)


def sleep_seconds(tick_seconds: int, backoff_seconds: int) -> int:
    """Return the planned sleep: the backoff when backing off, else the tick, clamped to 60..3600 seconds."""
    return max(MIN_SLEEP_SECONDS, min(MAX_BACKOFF_SECONDS, backoff_seconds or tick_seconds))


def beat(body: dict, moment: datetime, sleep: int) -> None:
    """Write the heartbeat: now and when the next tick is due."""
    body["heartbeat"] = {"at": time_forms.format_instant(moment),
                         "next_tick_due": time_forms.format_instant(moment + timedelta(seconds=sleep))}


def stale_age(body: dict, moment: datetime, tick_seconds: int) -> int | None:
    """Return how many seconds late the previous heartbeat's next tick is, or None while it is fresh or absent."""
    previous = body.get("heartbeat")
    if previous is None:
        return None
    late = (moment - time_forms.parse(previous["next_tick_due"])).total_seconds()
    return int(late) if late > tick_seconds else None
