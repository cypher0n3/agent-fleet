"""A grant's stored status: the `grants` map of the monitor state file, keyed by the grant record's id.

Satisfies R-STATE-001 to R-STATE-004 (the `GRANT` machine: `granted`, `started`, `expired`, `revoked`), R-STATE-026
and OQ-17c (the status and the baseline live in the state file, and no rule reads the `grant_start` line back),
R-FLEET-099. The grant's definition, its amount, expiry, and scope, is the record in the budget record store.
These functions change the `grants` map where it stands; the caller holds the state file's lock.
"""

from __future__ import annotations

from datetime import datetime

from agent_fleet_lib.machine_tables import GRANT

from . import budget_records


def ensure(grants: dict, record_id: str) -> dict:
    """Return the grant's entry, starting a missing one as `granted` with no baseline."""
    return grants.setdefault(record_id, {"status": "granted", "started_at": None, "baseline": None})


def start(grants: dict, record_id: str, read_at: str, baseline: float) -> bool:
    """Move a `granted` grant to `started` with its baseline; return False for one that was already started."""
    entry = ensure(grants, record_id)
    if entry["status"] != "granted":
        return False
    GRANT.transition(entry, "started", field="status", subject=record_id)
    entry["started_at"], entry["baseline"] = read_at, baseline
    return True


def settle(grants: dict, records: list[dict], now: datetime) -> list[str]:
    """Move each grant that expired or was ended to `expired` or `revoked`; return the ids that moved."""
    moved = []
    for record in records:
        if record["type"] != "grant":
            continue
        entry = ensure(grants, record["id"])
        wanted = budget_records.status_of(record, entry, records, now)
        if entry["status"] != wanted and entry["status"] in ("granted", "started"):
            GRANT.transition(entry, wanted, field="status", subject=record["id"])
            moved.append(record["id"])
    return moved
