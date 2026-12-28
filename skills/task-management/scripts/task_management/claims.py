"""The task claim: who holds an in-progress task in a fleet.

Satisfies R-STATE-041 (a claim exists only while the status is `in_progress`, and every change out of it clears the
claim), R-PEER-006 (a start by another peer is refused and names the claimant; the same claimant may start again;
a start outside a fleet records no claim and says so), P-16 (a claim is `by` and `at`),
R-FMT-033 (`by` is an identity record).
"""

from __future__ import annotations

from agent_fleet_lib import machine_tables

from .problems import refuse

CLAIM = machine_tables.CLAIM


def state_of(task: dict) -> str:
    """Return `claimed` when the task holds a claim, else `unclaimed`."""
    return "claimed" if "claim" in task else "unclaimed"


def address(record: dict) -> str:
    """Return the `name@fleet` display form of an identity record."""
    return f"{record['name']}@{record['fleet']}"


def take(task: dict, by: dict, at: str) -> None:
    """Record `by` as the claimant at `at`; the same claimant again keeps its first time; another is refused."""
    holder = task.get("claim")
    if holder and address(holder["by"]) != address(by):
        raise refuse("claim_held", f"task {task['id']!r} is claimed by {address(holder['by'])}", subject=task["id"],
                     claimant=address(holder["by"]),
                     remedies=[{"label": "the captain sets the task to pending to release it"}])
    CLAIM.check(state_of(task), "claimed", subject=task["id"])
    task.setdefault("claim", {"by": by, "at": at})


def release(task: dict) -> None:
    """Clear the claim, as every change out of `in_progress` does."""
    if "claim" in task:
        CLAIM.check("claimed", "unclaimed", subject=task["id"])
        del task["claim"]
