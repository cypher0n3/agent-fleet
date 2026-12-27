"""Apply the field switches of `add` and `update` to one task, and report what changed.

Satisfies R-TODOS-018 and R-TODOS-019 and R-TODOS-085 and R-TODOS-086 (rename first, to a free id, so a
dependency added in the same command is checked against the renamed ids), R-TODOS-005 (a refusal changes nothing,
since the file is written only after every step), R-OUT-003 (`changes` lists each changed field with its old and new
value), R-TODOS-056 (no change is reported as `unchanged`).
"""

from __future__ import annotations

import copy

from agent_fleet_lib import records

from . import assignee, fields, models, refs, settings, status
from .problems import refuse
from .session import Session

UNREPORTED = ("status_history", "subtasks")


def rename(body: dict, task: dict, new_id: str) -> None:
    """Give the task a free, non-empty id and repoint the dependencies on it."""
    new_id = new_id.strip()
    if not new_id:
        raise refuse("field_invalid", "the new id cannot be empty", subject=task["id"])
    if new_id != task["id"] and new_id in models.ids_of(body["todos"]):
        raise refuse("task_id_taken", f"another task already has the id {new_id!r}", subject=new_id)
    models.rename(body["todos"], task["id"], new_id)


def apply_refs(body: dict, found: models.Found, args: dict, session: Session) -> None:
    """Clear, remove, then add refs (R-TODOS-093); an empty list is removed."""
    if not any(key in args for key in ("add_ref", "remove_ref", "clear_refs")):
        return
    task = found.task
    config = settings.load(body, session)
    if args.get("clear_refs"):
        task.pop("refs", None)
    for text in args.get("remove_ref", []):
        ref = refs.resolve(refs.parse(text, session), config, session, infer=False)
        models.set_list(task, "refs", refs.remove(task, found.ancestors, ref))
    held = task.get("refs", [])
    for text in args.get("add_ref", []):
        ref = refs.resolve(refs.parse(text, session), config, session)
        if ref not in held:
            held.append(ref)
    models.set_list(task, "refs", held)


def apply(body: dict, found: models.Found, args: dict, session: Session) -> list[dict]:
    """Apply every switch to the task in the order the specification gives, and return the changes."""
    task = found.task
    before = copy.deepcopy(task)
    if "new_id" in args:
        rename(body, task, args["new_id"])
    fields.apply_text(task, args, session)
    assignee.apply(task, args, session)
    fields.apply_lands_together(task, args)
    fields.apply_lists(task, args)
    fields.apply_files(task, args)
    apply_refs(body, found, args, session)
    status.apply(task, args, session)
    return diff(before, task)


def diff(before: dict, after: dict) -> list[dict]:
    """Return a change record for each reported key whose value differs."""
    keys = [key for key in {**before, **after} if key not in UNREPORTED]
    return [records.change(key, before.get(key), after.get(key)) for key in keys if before.get(key) != after.get(key)]
