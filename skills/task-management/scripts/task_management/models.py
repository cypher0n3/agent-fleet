"""Tasks as data: the status machine, the one validator, the tree, ids, and dependencies.

Satisfies R-STATE-009 and R-STATE-053 to R-STATE-056 (the task machine `TASK`, owned here), R-STATE-042 (one
check of the field rules), R-STATE-043 (one definition of open), R-TODOS-010 and R-TODOS-011 (a well-formed tree
with unique ids), R-TODOS-015 (generated ids), R-TODOS-018 and R-TODOS-030 (rename and removal rewrite
dependencies), R-TODOS-031, R-TODOS-032, R-TODOS-081, R-TODOS-082, R-TODOS-087 (dependencies exist, none loops,
a missing one is dropped).
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from typing import NamedTuple

from agent_fleet_lib import machine_tables

from .problems import refuse

TASK = machine_tables.TASK
OPEN_STATUSES = ("pending", "in_progress", "blocked", "in_review")
STATUS_FIELDS = {"blocked": "blocked_reason", "cancelled": "reason", "superseded": "superseded_by",
                 "duplicate": "duplicate_of"}
FIELD_SWITCHES = {"blocked_reason": "--blocked-reason", "reason": "--reason", "superseded_by": "--superseded-by",
                  "duplicate_of": "--duplicate-of"}
ID_LENGTH = 30


def is_open(task: dict) -> bool:
    """Return whether the task is open: the one definition every tool uses (R-STATE-043)."""
    return task.get("status") in OPEN_STATUSES


def walk(todos: list, ancestors: tuple = ()) -> Iterator[tuple[dict, tuple]]:
    """Yield each task of the tree, parents first, with the tuple of its ancestors, the nearest last."""
    for task in todos:
        yield task, ancestors
        yield from walk(task.get("subtasks", []), (*ancestors, task))


class Found(NamedTuple):
    """A task with the list that holds it and its ancestors, the nearest last."""

    task: dict
    siblings: list
    ancestors: tuple

    @property
    def parent(self) -> dict | None:
        """The task's parent, or None for a top-level task."""
        return self.ancestors[-1] if self.ancestors else None


def find(todos: list, task_id: str, what: str = "task") -> Found:
    """Return where the task with the id is; refuse when no task has the id (R-TODOS-020)."""
    for task, ancestors in walk(todos):
        if task["id"] == task_id:
            return Found(task, ancestors[-1]["subtasks"] if ancestors else todos, ancestors)
    ids = sorted(task["id"] for task, _ in walk(todos))
    raise refuse("task_not_found", f"no {what} has the id {task_id!r}", subject=task_id, candidates=ids)


def ids_of(todos: list) -> set[str]:
    """Return every task id of the tree."""
    return {task["id"] for task, _ in walk(todos)}


def generate_id(title: str, taken: set[str]) -> str:
    """Return an id from the title that no task in `taken` has (R-TODOS-015)."""
    base = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")[:ID_LENGTH].strip("-") or "task"
    candidate, number = base, 0
    while candidate in taken:
        number += 1
        candidate = f"{base[:ID_LENGTH]}-{number}"
    return candidate


def check_task(task: dict, history_conflict: bool = False) -> None:
    """Check one task's status, history, and the fields each status allows, the one place of these rules.

    A status outside the machine is `state_unknown_value`; a missing or extra field is `field_missing` or
    `field_conflict`, with the switch that sets the field named as the remedy.
    """
    subject = task["id"]
    status = TASK.require_known(task["status"], subject)
    history = task["status_history"]
    for entry in history:
        TASK.require_known(entry["status"], subject)
    if not history_conflict and (not history or history[-1]["status"] != status):
        raise refuse("field_conflict", f"the last history entry of task {subject!r} is not its status {status}",
                     subject=subject)
    for owner, field in STATUS_FIELDS.items():
        _check_status_field(task, status, owner, field)
    if "claim" in task and status != "in_progress":
        raise refuse("field_conflict", f"task {subject!r} holds a claim but is {status}, not in_progress",
                     subject=subject)


def _check_status_field(task: dict, status: str, owner: str, field: str) -> None:
    subject = task["id"]
    if status == owner and field not in task:
        raise refuse("field_missing", f"task {subject!r} is {status} and needs {field}", subject=subject,
                     field=field, remedies=[{"label": f"set it with {FIELD_SWITCHES[field]}"}])
    if status != owner and field in task:
        raise refuse("field_conflict", f"task {subject!r} is {status} but holds {field}, which belongs to {owner}",
                     subject=subject, field=field)


def check_tree(todos: list, conflicts: frozenset[str] = frozenset()) -> None:
    """Check every task, the unique ids, the references to other tasks, and the dependencies (R-TODOS-011).

    A task in `conflicts` has a history that does not end on its status; that is reported, not refused.
    """
    seen: set[str] = set()
    for task, _ in walk(todos):
        if task["id"] in seen:
            raise refuse("task_id_taken", f"the task id {task['id']!r} appears twice", subject=task["id"])
        seen.add(task["id"])
        check_task(task, task["id"] in conflicts)
    for task, _ in walk(todos):
        _check_pointers(task, seen)
    check_dependencies(todos, seen)


def _check_pointers(task: dict, ids: set[str]) -> None:
    for field in ("superseded_by", "duplicate_of"):
        target = task.get(field)
        if target is not None and (target not in ids or target == task["id"]):
            raise refuse("dependency_invalid", f"{field} of task {task['id']!r} must name another task, not {target!r}",
                         subject=task["id"], field=field, candidates=sorted(ids - {task["id"]}))


def dependency_map(todos: list) -> dict[str, list[str]]:
    """Return each task id with its `depends_on` list."""
    return {task["id"]: task.get("depends_on", []) for task, _ in walk(todos)}


def check_dependencies(todos: list, ids: set[str] | None = None) -> None:
    """Refuse a dependency on no task, on the task itself, or that forms a loop (R-TODOS-031, -032, -082)."""
    known = ids if ids is not None else ids_of(todos)
    graph = dependency_map(todos)
    for task_id, deps in graph.items():
        for dep in deps:
            if dep == task_id:
                raise refuse("dependency_invalid", f"task {task_id!r} cannot depend on itself", subject=task_id)
            if dep not in known:
                raise refuse("dependency_invalid", f"task {task_id!r} depends on {dep!r}, which names no task",
                             subject=task_id, candidates=sorted(known))
    loop = find_loop(graph)
    if loop:
        raise refuse("dependency_loop", f"dependency loop: {' -> '.join(loop)}", subject=loop[0], loop=loop)


def find_loop(graph: dict[str, list[str]]) -> list[str] | None:
    """Return the first dependency loop as a path from its first id back to it, or None."""
    done: set[str] = set()

    def visit(node: str, path: list[str]) -> list[str] | None:
        if node in path:
            return [*path[path.index(node):], node]
        if node in done:
            return None
        for dep in graph.get(node, []):
            found = visit(dep, [*path, node])
            if found:
                return found
        done.add(node)
        return None

    for start in graph:
        found = visit(start, [])
        if found:
            return found
    return None


def drop_missing_dependencies(todos: list) -> list[dict]:
    """Remove each dependency that names no task and return `{task, removed}` for each task changed (R-TODOS-081)."""
    known = ids_of(todos)
    dropped = []
    for task, _ in walk(todos):
        gone = [dep for dep in task.get("depends_on", []) if dep not in known]
        if gone:
            _set_list(task, "depends_on", [dep for dep in task["depends_on"] if dep in known])
            dropped.append({"task": task["id"], "removed": gone})
    return dropped


def prune_dependencies(todos: list, removed: set[str]) -> list[dict]:
    """Remove the dependencies on the ids in `removed` from every remaining task; return `{task, removed}` rows."""
    pruned = []
    for task, _ in walk(todos):
        gone = [dep for dep in task.get("depends_on", []) if dep in removed]
        if gone:
            _set_list(task, "depends_on", [dep for dep in task["depends_on"] if dep not in removed])
            pruned.append({"task": task["id"], "removed": gone})
    return pruned


def rename(todos: list, old: str, new: str) -> None:
    """Give task `old` the id `new` and point every dependency and status pointer at it (R-TODOS-018)."""
    for task, _ in walk(todos):
        if task["id"] == old:
            task["id"] = new
        if old in task.get("depends_on", []):
            task["depends_on"] = [new if dep == old else dep for dep in task["depends_on"]]
        for field in ("superseded_by", "duplicate_of"):
            if task.get(field) == old:
                task[field] = new


def _set_list(task: dict, key: str, items: list) -> None:
    if items:
        task[key] = items
    else:
        task.pop(key, None)


def set_list(task: dict, key: str, items: list) -> None:
    """Store a list field, or remove the key when the list is empty (R-TODOS-051)."""
    _set_list(task, key, items)


def completed_at(task: dict) -> str | None:
    """Return when the task was done: the time of its last history entry with the status `done` (R-STATE-056)."""
    times = [entry["at"] for entry in task["status_history"] if entry["status"] == "done"]
    return times[-1] if times else None
