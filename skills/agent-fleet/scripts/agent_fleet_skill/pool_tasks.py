"""Board tasks seen from a budget pool: their derived state, their tags, and whether they count as running.

Satisfies R-STATE-043 and OQ-17g (a pool task is `started` while `in_progress` or `in_review` and `paused` while
`blocked`, so burn tracking pauses and resumes with the status; the state is derived from the tag, assignee, and
status and never stored), R-FLEET-062 (one reader, `tags_of`, returns the tags and a malformed flag; a malformed
task counts as notional on every pool when its seat is not local, so malformed tags can only block), R-FLEET-046
(notional work is labeled `notional` and `budget:<pool>` on the board).
"""

from __future__ import annotations

from collections.abc import Callable, Mapping

from agent_fleet_lib.errors import FleetError
from agent_fleet_lib.machine_tables import POOL_UNIT, TASK

POOL_TAG = "pool"
NOTIONAL_TAG = "notional"
BUDGET_PREFIX = "budget:"
STARTED = ("in_progress", "in_review")
RUNNING, PAUSED = "running", "paused"


def tags_of(task: Mapping) -> tuple[list[str], bool]:
    """Return a task's tags and whether they are malformed: not a list, or an item that is not a string.

    A `tags` value of null, or none, means no tags. A malformed value gives no tags.
    """
    tags = task.get("tags")
    if tags is None:
        return [], False
    if not isinstance(tags, list) or any(not isinstance(item, str) for item in tags):
        return [], True
    return list(tags), False


def assignee_name(task: Mapping) -> str | None:
    """Return the name of the task's assignee, which is an identity record or a plain name, or None."""
    given = task.get("assignee")
    name = given.get("name") if isinstance(given, Mapping) else given
    return name if isinstance(name, str) and name else None


def state(task: Mapping) -> str:
    """Return the pool task's state: `unstarted`, `assigned`, `started`, `paused`, or `closed`."""
    status = TASK.require_known(task.get("status"), task.get("id"))
    if status in TASK.final:
        found = "closed"
    elif status == "blocked":
        found = "paused"
    elif status in STARTED:
        found = "started"
    else:
        found = "assigned" if assignee_name(task) else "unstarted"
    return POOL_UNIT.require_known(found)


def is_unstarted(task: Mapping) -> bool:
    """Return whether the task is an unstarted evergreen pool unit: tagged `pool`, `pending`, and unassigned.

    A task with malformed tags, or with a status outside the closed list, is not counted.
    """
    tags, malformed = tags_of(task)
    if malformed or POOL_TAG not in tags:
        return False
    try:
        return state(task) == "unstarted"
    except FleetError:
        return False


def share(task: Mapping, pool: str, is_local: Callable[[str | None], bool]) -> str | None:
    """Return `running` or `paused` when the task is notional work on the pool, else None.

    A task tagged `notional` and `budget:<pool>` is on the pool. A notional task with no budget tag, and a
    malformed one, is on every pool when its seat is not local or it has none.
    """
    tags, malformed = tags_of(task)
    budgets = [tag.removeprefix(BUDGET_PREFIX) for tag in tags if tag.startswith(BUDGET_PREFIX)]
    if malformed or NOTIONAL_TAG in tags and not budgets:
        counts = not is_local(assignee_name(task))
    else:
        counts = NOTIONAL_TAG in tags and pool in budgets
    found = state(task)
    return {"started": RUNNING, "paused": PAUSED}.get(found) if counts else None
