"""The cross-fleet capacity view that `fleet_backends.py usage` prints.

Satisfies R-FLEET-144 and docs/specs/backend-capacity.md#capacity-view (for every backend and every configured fleet,
or the named fleet: the limit, the allocation, the live and working agents, the spare threads, the ready tasks, and
`notes`; agents that count as `unassigned` and seats left `unattributed` are listed apart), R-FLEET-145 (any value
that cannot be read is `unknown`, never `0`, and an Ollama reading is the load `unknown` with its loaded-model
count), and R-FLEET-141 (`notes` are printed here and omitted from wakes).

Nothing is stored or changed here: the view is built from the one `Snapshot`, the load readings, and the ready-task
counts the caller read.
"""

from __future__ import annotations

from collections.abc import Mapping

from . import backend_capacity as capacity
from .backend_capacity import UNASSIGNED, UNKNOWN, Snapshot
from .backend_load import Load


def _fleet_entry(snapshot: Snapshot, fleet: str, name: str, ready: Mapping[str, object]) -> dict:
    readable = snapshot.live is not None and snapshot.fleet(fleet).agents is not None
    use = capacity.use_of(snapshot, fleet).get(name, capacity.Use())
    limit = capacity.limit_of(snapshot, fleet, name)
    working = use.working if readable else None
    return {"fleet": fleet, "limit": limit["lanes"] if limit else None,
            **({"allocation": limit.get("agents", limit["lanes"])} if limit else {}),
            "live": use.agents if readable else UNKNOWN, "working": working if readable else UNKNOWN,
            "spare": capacity.spare_of(limit["lanes"] if limit else None, working),
            "ready_tasks": ready.get(fleet, UNKNOWN)}


def _backend(snapshot: Snapshot, entry: dict, fleets: list[str], loads: Mapping[str, Load],
             ready: Mapping[str, object]) -> dict:
    name = entry["name"]
    total = capacity.host_use(snapshot).get(name, capacity.Use())
    working = total.working if snapshot.live is not None else None
    found: dict = {"name": name, "type": entry["type"], "status": capacity.status_of(snapshot, name),
                   **({"notes": entry["notes"]} if entry.get("notes") else {}), "lanes": entry["lanes"],
                   "working": UNKNOWN if working is None else working,
                   "spare": UNKNOWN if working is None else max(0, entry["lanes"] - working)}
    if entry["type"] == "local" and entry.get("load") and name in loads:
        found["load"] = loads[name].record()
    found["fleets"] = [_fleet_entry(snapshot, fleet, name, ready) for fleet in fleets]
    return found


def _unassigned(snapshot: Snapshot, fleets: list[str]) -> dict | None:
    rows = []
    for fleet in fleets:
        use = capacity.use_of(snapshot, fleet).get(UNASSIGNED)
        if use:
            rows.append({"fleet": fleet, "agents": use.agents, "working": use.working})
    return {"agents": sum(row["agents"] for row in rows), "working": sum(row["working"] for row in rows),
            "fleets": rows} if rows else None


def view(snapshot: Snapshot, loads: Mapping[str, Load], ready: Mapping[str, object],
         only: list[str] | None = None) -> dict:
    """Return the capacity document for the fleets in `only` (every fleet by default): `backends`, and when present
    `unassigned`, `unattributed`, and `warnings`."""
    fleets = only if only is not None else [item.name for item in snapshot.fleets]
    document: dict = {"backends": [_backend(snapshot, entry, fleets, loads, ready)
                                   for entry in snapshot.registry.entries]}
    unassigned = _unassigned(snapshot, fleets) if snapshot.live is not None else None
    if unassigned:
        document["unassigned"] = unassigned
    names = [seat.name for seat in snapshot.live or [] if snapshot.owners.get(seat.pane, "") is None]
    if names:
        document["unattributed"] = names
    if snapshot.warnings:
        document["warnings"] = list(snapshot.warnings)
    return document
