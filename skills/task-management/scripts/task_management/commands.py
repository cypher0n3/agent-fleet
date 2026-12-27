"""The commands that change the board: init, add, update, done, start, remove, move, clean, meta.

Satisfies R-TODOS-001, R-TODOS-007 and R-TODOS-008 (init), R-TODOS-015 to R-TODOS-017 and R-TODOS-021 and
R-TODOS-022 (add and subtasks), R-TODOS-020 (an unknown task), R-TODOS-023 to R-TODOS-030 (move and remove),
R-TODOS-033 to R-TODOS-035 and R-TODOS-083 (clean), R-TODOS-038 and R-TODOS-039 (done and start), R-TODOS-056
(no change), R-TODOS-071 and R-TODOS-072 (meta), R-TODOS-073 to R-TODOS-075 (a dry run runs every check and writes
nothing), R-FLEET-091 (a retried add returns the existing task), R-OUT-003 (a result record for each change).
"""

from __future__ import annotations

from agent_fleet_lib import records
from agent_fleet_lib.locked_file import locked

from . import edit, models, store, when
from .problems import refuse
from .session import Session

KIND = "task"
WOULD = {"created": "would_create", "updated": "would_update", "removed": "would_remove"}


def finish(session: Session, args: dict, result: dict, **extra: object) -> dict:
    """Return the output document of a command: its result, any extra fields, the dry-run mark, and the notes."""
    document = {"result": result, **extra}
    if args.get("dry_run"):
        document["dry_run"] = True
        if result["outcome"] in WOULD:
            result["outcome"] = WOULD[result["outcome"]]
    return session.attach(document)


def init(session: Session, args: dict) -> dict:
    """Create an empty task file; refuse when the file exists (R-TODOS-007, R-TODOS-008)."""
    session.path.parent.mkdir(parents=True, exist_ok=True)
    with locked(session.path):
        if session.path.exists():
            raise refuse("file_exists", f"{session.path} already exists", subject=str(session.path))
        body = store.new_body(args.get("title"), session.now())
        store.validate_body(body, session.path)
        store.write_file(session.path, body)
    return finish(session, args, records.result_record("created", "task_file", str(session.path), str(session.path)))


def _retried(siblings: list, title: str, args: dict) -> dict | None:
    """Return the open task at this place with the same title, and for a backdated add the same created time."""
    for task in siblings:
        if task["title"].strip() == title and models.is_open(task):
            if "at" not in args or (task.get("historical") and task["created"] == when.stored_form(args["at"])):
                return task
    return None


def _new_task(title: str, task_id: str, args: dict, session: Session) -> dict:
    now = session.now()
    created, mark = now, {}
    if "at" in args:
        created = when.check_past(when.read_instant(args["at"]), session.clock(), None, title)
        mark = {"historical": True, "recorded_at": now}
    return {"id": task_id, "title": title, "status": "pending",
            "status_history": [{"status": "pending", "at": created, "actor": session.by, **mark}],
            "created": created, **mark}


def add(session: Session, args: dict) -> dict:
    """Add a task, or return the open task that already holds this request (R-TODOS-015 to R-TODOS-017)."""
    title = args["title"].strip()
    if not title:
        raise refuse("field_invalid", "a title cannot be empty", subject="title")
    with store.editing(session, bool(args.get("dry_run"))) as body:
        parent = models.find(body["todos"], args["parent"], "parent task") if "parent" in args else None
        if parent:
            store.guard(session, (*parent.ancestors, parent.task))
        siblings = parent.task.get("subtasks", []) if parent else body["todos"]
        existing = None if "id" in args else _retried(siblings, title, args)
        if existing:
            session.note("returned_existing", old=title, new=existing["id"])
            return finish(session, args, records.result_record("unchanged", KIND, existing["id"], str(session.path)))
        task_id = args.get("id") or models.generate_id(title, models.ids_of(body["todos"]))
        if task_id in models.ids_of(body["todos"]):
            raise refuse("task_id_taken", f"a task already has the id {task_id!r}", subject=task_id)
        task = _new_task(title, task_id, args, session)
        siblings.append(task)
        if parent:
            parent.task["subtasks"] = siblings
        ancestors = (*parent.ancestors, parent.task) if parent else ()
        rest = {key: value for key, value in args.items() if key != "title" and (key, value) != ("status", "pending")}
        edit.apply(body, models.Found(task, siblings, ancestors), rest, session)
        store.commit(session, body, bool(args.get("dry_run")))
    return finish(session, args, records.result_record("created", KIND, task["id"], str(session.path)))


def update(session: Session, args: dict) -> dict:
    """Change a task's fields and status; `done` and `start` run through here with a status (R-TODOS-038)."""
    with store.editing(session, bool(args.get("dry_run"))) as body:
        found = models.find(body["todos"], args["task_id"])
        store.guard(session, (*found.ancestors, found.task))
        changes = edit.apply(body, found, args, session)
        if changes:
            store.commit(session, body, bool(args.get("dry_run")))
        outcome = "updated" if changes else "unchanged"
        return finish(session, args, records.result_record(outcome, KIND, found.task["id"], str(session.path),
                                                           changes))


def remove(session: Session, args: dict) -> dict:
    """Remove a task, and its subtasks with `--recursive`, and the dependencies on every removed task."""
    with store.editing(session, bool(args.get("dry_run"))) as body:
        found = models.find(body["todos"], args["task_id"])
        store.guard(session, (*found.ancestors, *(item for item, _ in models.walk([found.task]))))
        if found.task.get("subtasks") and not args.get("recursive"):
            raise refuse("subtasks_present", f"task {args['task_id']!r} has subtasks; use --recursive",
                         subject=args["task_id"], remedies=[{"label": "remove it with its subtasks",
                                                            "command": ["todos.py", "remove", args["task_id"],
                                                                        "--recursive"]}])
        gone = [item for item, _ in models.walk([found.task])]
        found.siblings.remove(found.task)
        _tidy(found.parent)
        pruned = models.prune_dependencies(body["todos"], {item["id"] for item in gone})
        store.commit(session, body, bool(args.get("dry_run")))
        return _removal(session, args, gone, pruned, body, found.task["id"])


def _tidy(parent: dict | None) -> None:
    if parent is not None and not parent["subtasks"]:
        del parent["subtasks"]


def _removal(session: Session, args: dict, gone: list[dict], pruned: list[dict], body: dict, item_id: object) -> dict:
    remaining = sum(1 for _ in models.walk(body["todos"]))
    return finish(session, args, records.result_record("removed", KIND, item_id, str(session.path)),
                  removed=[{"id": item["id"], "title": item["title"]} for item in gone],
                  pruned_dependencies=pruned, remaining=remaining)


def move(session: Session, args: dict) -> dict:
    """Move a task under another task or to the top level, refusing a loop (R-TODOS-023 to R-TODOS-027)."""
    if ("parent" in args) == bool(args.get("root")):
        raise refuse("move_invalid", "give exactly one of --parent and --root", subject=args["task_id"])
    with store.editing(session, bool(args.get("dry_run"))) as body:
        found = models.find(body["todos"], args["task_id"])
        target = models.find(body["todos"], args["parent"], "parent task") if "parent" in args else None
        store.guard(session, (*found.ancestors, *(item for item, _ in models.walk([found.task])),
                              *((*target.ancestors, target.task) if target else ())))
        if target and any(item is target.task for item, _ in models.walk([found.task])):
            raise refuse("move_invalid", f"cannot move task {found.task['id']!r} under itself or its own subtask "
                         f"{args['parent']!r}", subject=args["task_id"])
        destination = target.task.setdefault("subtasks", []) if target else body["todos"]
        if destination is found.siblings:
            return finish(session, args, records.result_record("unchanged", KIND, found.task["id"],
                                                               str(session.path)))
        found.siblings.remove(found.task)
        destination.append(found.task)
        _tidy(found.parent)
        store.commit(session, body, bool(args.get("dry_run")))
        change = records.change("parent", found.parent["id"] if found.parent else None,
                                target.task["id"] if target else None)
        return finish(session, args, records.result_record("updated", KIND, found.task["id"], str(session.path),
                                                           [change]))


def _clean(todos: list, removed: list[dict]) -> list:
    kept = []
    for task in todos:
        subtasks = _clean(task.get("subtasks", []), removed)
        models.set_list(task, "subtasks", subtasks)
        if task["status"] == "done" and not subtasks:
            removed.append(task)
        else:
            kept.append(task)
    return kept


def clean(session: Session, args: dict) -> dict:
    """Remove every done task that keeps no subtask, and the dependencies on them (R-TODOS-033 to R-TODOS-035)."""
    with store.editing(session, bool(args.get("dry_run"))) as body:
        removed: list[dict] = []
        body["todos"][:] = _clean(body["todos"], removed)
        store.guard(session, removed)
        if not removed:
            return finish(session, args, records.result_record("unchanged", KIND, None, str(session.path)),
                          removed=[], pruned_dependencies=[], remaining=sum(1 for _ in models.walk(body["todos"])))
        pruned = models.prune_dependencies(body["todos"], {item["id"] for item in removed})
        store.commit(session, body, bool(args.get("dry_run")))
        return _removal(session, args, removed, pruned, body, None)


def meta(session: Session, args: dict) -> dict:
    """Show or set the file's title and creation time (R-TODOS-071, R-TODOS-072)."""
    if not any(key in args for key in ("title", "created")) or args.get("show"):
        return session.attach({"meta": store.view(session)["meta"]})
    with store.editing(session) as body:
        before = dict(body["meta"])
        _set_meta(body["meta"], args, session)
        changes = [records.change(key, before.get(key), body["meta"].get(key))
                   for key in ("title", "created") if before.get(key) != body["meta"].get(key)]
        if changes:
            store.commit(session, body)
        outcome = "updated" if changes else "unchanged"
        return finish(session, args, records.result_record(outcome, "meta", None, str(session.path), changes))


def _set_meta(meta_record: dict, args: dict, session: Session) -> None:
    if "title" in args:
        _store_or_clear(meta_record, "title", args["title"].strip())
    if "created" in args:
        value = args["created"].strip()
        _store_or_clear(meta_record, "created", when.stored_form(value) if value else "")
        if value and meta_record["created"] != value:
            session.note("normalized", switch="created", old=value, new=meta_record["created"])


def _store_or_clear(record: dict, key: str, value: str) -> None:
    if value:
        record[key] = value
    else:
        record.pop(key, None)
