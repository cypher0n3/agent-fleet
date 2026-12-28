"""Repair of a task file that was edited by hand, in memory and before any check.

Satisfies R-FLEET-094 to R-FLEET-096 (unambiguous drift is repaired and reported, ambiguous content is refused),
the owner ruling OQ-05 (repair first, by key synonyms, a derived history, and declared defaults, never by a guess;
the aliases of closed values are repaired by the lib's file repair, and a task with no status becomes `pending`),
R-TODOS-051 (no empty list is kept), R-TODOS-081 (a dependency on no task is dropped with a note).
"""

from __future__ import annotations

from agent_fleet_lib import records
from agent_fleet_lib.errors import remedy

from . import models, when
from .problems import refuse
from .session import Session
from .vocabulary import STATUSES

TASK_KEY_SYNONYMS = {
    "name": "title", "summary": "title", "desc": "description", "state": "status", "history": "status_history",
    "dependencies": "depends_on", "depends": "depends_on", "deps": "depends_on", "labels": "tags",
    "criteria": "acceptance_criteria", "children": "subtasks", "subtask": "subtasks", "reference": "refs",
}
BODY_KEY_SYNONYMS = {"tasks": "todos", "todo": "todos", "tasklist": "todos"}
INSTANT_FIELDS = ("created", "recorded_at")


class Repairer:
    """Repairs one loaded body, adding a `repaired` note for each change."""

    def __init__(self, session: Session) -> None:
        self.session = session
        self.where = str(session.path)

    def fix(self, subject: str, field: str, old: object, new: object, code: str = "repaired") -> None:
        """Report one repair."""
        self.session.note(code, file=f"{self.where}:{subject}.{field}", old=old, new=new)

    def rename_keys(self, record: dict, synonyms: dict[str, str], subject: str) -> None:
        """Fold each key to lower case with underscores, then read a synonym as its field when that is absent."""
        for key in list(record):
            canonical = synonyms.get(str(key).casefold().replace("-", "_"), str(key).casefold().replace("-", "_"))
            if canonical != key and canonical not in record:
                record[canonical] = record.pop(key)
                self.fix(subject, canonical, key, canonical)

    def body(self, body: dict) -> None:
        """Repair the top level and every task."""
        self.rename_keys(body, BODY_KEY_SYNONYMS, "file")
        if not isinstance(body.get("todos"), list):
            raise refuse("field_missing", f"{self.where} has no `todos` list", subject=self.where,
                         remedies=[{"label": "add `todos: []` to the file, or run todos.py init on a new file"}])
        if "meta" not in body:
            now = self.session.now()
            body["meta"] = {"created": now, "updated": now}
            self.fix("meta", "meta", None, body["meta"], "defaulted")
        self.instants(body["meta"], "meta", ("created", "updated"))
        self.tasks(body["todos"])

    def tasks(self, todos: list) -> None:
        """Repair each task of a list, and its subtasks; what is not a task is left to the schema check."""
        for task in records_of(todos):
            self.task(task)
            self.tasks(task.get("subtasks"))

    def task(self, task: dict) -> None:
        """Repair the keys, values, status, and history of one task."""
        subject = str(task.get("id", "?"))
        self.rename_keys(task, TASK_KEY_SYNONYMS, subject)
        self.identity(task)
        for key in [key for key, value in task.items()
                    if key != "status_history" and (value is None or value in ([], {}))]:
            self.fix(subject, key, task.pop(key), None, "dropped")
        self.status(task, subject)
        self.instants(task, subject, INSTANT_FIELDS)
        for entry in records_of(task.get("status_history")):
            self.instants(entry, subject, ("at", "recorded_at"))
        for claim in records_of([task.get("claim")]):
            self.instants(claim, subject, ("at",))

    def identity(self, task: dict) -> None:
        """Require an id and a title, which no default can supply; read a number as the id's text."""
        for key in ("id", "title"):
            if key not in task:
                raise refuse("field_missing", f"{self.where}: a task has no {key}: {task}", subject=self.where,
                             remedies=[{"label": f"add a {key} to the task in the file"}])
        if isinstance(task["id"], int) and not isinstance(task["id"], bool):
            self.fix(str(task["id"]), "id", task["id"], str(task["id"]))
            task["id"] = str(task["id"])

    def status(self, task: dict, subject: str) -> None:
        """A task with no status becomes `pending`; the lib's file repair reads the aliases of the values."""
        if "status" not in task:
            task["status"] = "pending"
            self.fix(subject, "status", None, "pending", "defaulted")

    def instants(self, record: dict, subject: str, keys: tuple[str, ...]) -> None:
        """Write each listed time in the stored local-offset form."""
        for key in keys:
            value = record.get(key)
            if isinstance(value, str) and when.stored_form(value) != value:
                record[key] = when.stored_form(value)
                self.fix(subject, key, value, record[key])


def derive_history(todos: list, session: Session) -> None:
    """Derive the history of a pending task that has none; record a status the history does not end on (OQ-05).

    Either could be the wrong one, so the file is not changed: the task goes in `session.repairs.conflicts`, a note
    names it, and a change to it is refused with the remedy (file-repair.md, Ambiguous Content).
    """
    for task in records_of(todos):
        history = task.get("status_history")
        status = task.get("status")
        if status not in STATUSES:
            pass
        elif history is None and status == "pending":
            entry = {"status": "pending", "at": task.get("created", session.now()), "actor": session.by}
            task["status_history"] = [entry]
            session.note("defaulted", file=f"{session.path}:{task.get('id')}.status_history", new=entry)
        elif history is None or isinstance(history, list) and not _ends_on(history, status):
            _conflict(task, session)
            if history is None:
                task["status_history"] = []
        derive_history(task.get("subtasks"), session)


def _conflict(task: dict, session: Session) -> None:
    task_id, history = str(task.get("id")), task.get("status_history") or []
    last = history[-1].get("status") if history and isinstance(history[-1], dict) else None
    message = (f"{session.path}: the status of task {task_id!r} is {task.get('status')!r}, but its status_history "
               f"{'ends on ' + repr(last) if last else 'has no entries'}")
    remedies = [remedy(f"hand-edit the status of task {task_id!r} in the file back to {last!r}") if last else
                remedy(f"hand-edit the status_history of task {task_id!r} in the file to hold an entry"),
                remedy(f"or add the missing entry with status {task.get('status')!r} to its status_history")]
    session.repairs.conflicts[task_id] = {"message": message, "remedies": remedies,
                                          "injected": task.get("status_history") is None}
    session.notes.append({**records.note("field_conflict", file=str(session.path)), "subject": task_id})


def _ends_on(history: list, status: object) -> bool:
    return bool(history) and isinstance(history[-1], dict) and history[-1].get("status") == status


def records_of(value: object) -> list[dict]:
    """Return the mappings in a list value, so repair skips what the schema check will refuse."""
    return [item for item in value if isinstance(item, dict)] if isinstance(value, list) else []


def repair_body(body: dict, session: Session) -> None:
    """Repair a loaded task file body in place; refuse content that has no unambiguous reading."""
    Repairer(session).body(body)


def drop_missing(body: dict, session: Session) -> None:
    """Drop each dependency on a task the file does not hold, with a note for each task changed (R-TODOS-081)."""
    for item in models.drop_missing_dependencies(body["todos"]):
        session.note("dropped", file=f"{session.path}:{item['task']}.depends_on", old=item["removed"])
