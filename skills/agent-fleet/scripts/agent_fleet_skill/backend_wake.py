"""The `Backends:` section of a dispatch-encouraging wake, and the unattributed seats it ends with.

Satisfies docs/specs/backend-capacity.md#wake-section (a line for each backend the fleet's agents use or the fleet
has a limit on, one for `unassigned` agents, `spare` as the limit minus the fleet's working agents and never below 0,
`unknown` when either number cannot be read, left out with no limit, `OVER LIMIT` in its place when working passes the
limit, and no `spare` for a backend that is not `available`), #minimum-working-agents (the `Working agents:` line comes
first, even when there is no backend line to show), R-FLEET-149, R-FLEET-145, and R-FLEET-148 (the heading is the
reminder, and the only place a wake states it).

The section is built from the one `Snapshot` and one set of load readings, so it informs the captain and agrees with
the start check, which is where a start is refused.
"""

from __future__ import annotations

from collections.abc import Mapping

from . import backend_capacity as capacity
from .backend_capacity import UNASSIGNED, UNKNOWN, Snapshot
from .backend_load import Load

HEADING = ("Backends: do not dispatch past a limit. Count your subagents. "
           "With no spare thread, leave ready work queued; that is not idleness.")


def working_count(snapshot: Snapshot, fleet: str) -> int | None:
    """Return how many of the fleet's worker agents are working, or None when herdr or the agents map cannot be read."""
    view = snapshot.fleet(fleet)
    if snapshot.live is None or view.agents is None:
        return None
    workers = {key.casefold() for key in view.workers()}
    return sum(seat.working for seat, _ in capacity.fleet_seats(snapshot, fleet) if seat.name.casefold() in workers)


def working_line(snapshot: Snapshot, fleet: str) -> str:
    """Return `Working agents: N, minimum M while ready work remains`; N is `unknown` when herdr cannot be read."""
    count = working_count(snapshot, fleet)
    return (f"Working agents: {UNKNOWN if count is None else count}, "
            f"minimum {snapshot.fleet(fleet).minimum_working} while ready work remains")


def _agents_text(use: capacity.Use | None, live: bool) -> str:
    if not live:
        return "agents unknown"
    use = use or capacity.Use()
    return f"agents {use.agents} ({use.working} working)"


def _spare_text(limit: int | None, use: capacity.Use | None, live: bool) -> str:
    if limit is None:
        return ""
    working = (use or capacity.Use()).working if live else None
    if working is not None and working > limit:
        return ", OVER LIMIT"
    return f", spare {capacity.spare_of(limit, working)}"


def backend_line(snapshot: Snapshot, fleet: str, name: str, use: capacity.Use | None, load: Load | None) -> str:
    """Return the wake line of one backend for the fleet."""
    entry = snapshot.registry.get(name)
    status = capacity.status_of(snapshot, name)
    parts = [f"status {status}"]
    if entry["type"] == "local" and load is not None and entry.get("load"):
        parts.append(load.text(entry["lanes"]))
    live = snapshot.live is not None
    parts.append(_agents_text(use, live))
    limit = capacity.limit_of(snapshot, fleet, name)
    if limit is not None:
        parts.append(f"limit {limit['lanes']}")
    line = f"  {name}: {', '.join(parts)}"
    return line + (_spare_text(limit["lanes"] if limit else None, use, live) if status == "available" else "")


def _unattributed(snapshot: Snapshot) -> str | None:
    names = [seat.name for seat in snapshot.live or [] if snapshot.owners.get(seat.pane, "") is None]
    return f"unattributed: agents {len(names)} ({', '.join(names)})" if names else None


def section(snapshot: Snapshot, fleet: str, loads: Mapping[str, Load]) -> list[str]:
    """Return the lines of the section: the working-agents line, then the backends block when it has a line."""
    use = capacity.use_of(snapshot, fleet)
    names = [name for name in snapshot.registry.names()
             if capacity.limit_of(snapshot, fleet, name) or name in use]
    lines = [backend_line(snapshot, fleet, name, use.get(name), loads.get(name)) for name in names]
    if UNASSIGNED in use:
        lines.append(f"  {UNASSIGNED}: {_agents_text(use[UNASSIGNED], True)}")
    extra = _unattributed(snapshot)
    block = [HEADING, *lines] if lines else []
    return [working_line(snapshot, fleet), *block, *([extra] if extra else [])]
