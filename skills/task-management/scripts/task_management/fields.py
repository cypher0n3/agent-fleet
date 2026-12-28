"""The plain fields of a task that `add` and `update` set: text, priority, lists, and file entries.

Satisfies R-TODOS-042 (a due date is a real date), R-TODOS-046 to R-TODOS-051 (clearing, list editing without
repeats or empty lists), R-TODOS-052 and R-TODOS-053 (file entries and their errors), R-TODOS-054 and R-TODOS-055
(lands together), R-FLEET-028 (`tags`, `repos`, `lands_together` are stored only).
"""

from __future__ import annotations

from .models import set_list
from .problems import refuse
from .session import Session
from .vocabulary import fold_named
from . import when

TEXT_FIELDS = ("title", "description", "due", "created")
LIST_FIELDS = ("depends_on", "tags", "repos", "acceptance_criteria")


def apply_text(task: dict, args: dict, session: Session) -> None:
    """Set a text field from its switch, remove it for an empty value, and read the priority."""
    for key in TEXT_FIELDS:
        if key not in args:
            continue
        value = args[key].strip()
        if key == "title" and not value:
            raise refuse("field_invalid", "a title cannot be empty", subject=task["id"])
        if not value:
            task.pop(key, None)
            continue
        task[key] = _checked(key, value, session)
    if args.get("clear_priority"):
        task.pop("priority", None)
    if "priority" in args:
        task["priority"] = args["priority"]


def _checked(key: str, value: str, session: Session) -> str:
    if key == "due":
        return when.check_due(value)
    if key == "created":
        stored = when.stored_form(value)
        if stored != value:
            session.note("normalized", switch="created", old=value, new=stored)
        return stored
    if "\\n" in value:
        session.note("normalized", switch=key, old=value, new=value.replace("\\n", "\n"))
        return value.replace("\\n", "\n")
    return value


def apply_lands_together(task: dict, args: dict) -> None:
    """Set `lands_together` for `--lands-together` and remove it for `--no-lands-together`."""
    if args.get("lands_together"):
        task["lands_together"] = True
    elif args.get("no_lands_together"):
        task.pop("lands_together", None)


def edit_list(items: list, add: list, remove: list, clear: bool) -> list:
    """Return the list after clear, then remove, then add, with no item twice and the added items in order."""
    result = [] if clear else [item for item in items if item not in remove]
    for item in add:
        if item not in result:
            result.append(item)
    return result


def apply_lists(task: dict, args: dict) -> None:
    """Edit `depends_on`, `tags`, `repos`, and `acceptance_criteria` from their add, remove, and clear switches."""
    for key in LIST_FIELDS:
        if any(f"{prefix}_{key}" in args for prefix in ("add", "remove", "clear")):
            items = edit_list(task.get(key, []), args.get(f"add_{key}", []), args.get(f"remove_{key}", []),
                              bool(args.get(f"clear_{key}")))
            set_list(task, key, items)


def parse_entry(spec: str) -> dict:
    """Read `PATH:OP`, split at the last colon, with the operation read by case and alias."""
    path, separator, operation = spec.rpartition(":")
    folded = fold_named("operation", operation)
    if not separator or not path or folded is None:
        raise refuse("field_invalid", f"{spec!r} is not a file entry; write it as PATH:OP with OP one of "
                     "create, read, update, delete", subject=spec)
    return {"path": path, "op": folded}


def _pairs(values: list[str], what: str) -> dict[str, str]:
    result = {}
    for value in values:
        path, separator, text = value.partition("=")
        if not separator:
            raise refuse("field_invalid", f"{value!r} is not PATH=VALUE for {what}", subject=value)
        result[path] = text
    return result


def apply_files(task: dict, args: dict) -> None:
    """Add, remove, clear, and modify file entries, in the order clear, remove, add, modify (R-TODOS-052)."""
    keys = ("add_file", "remove_file", "clear_files", "file_op", "file_reason", "file_renamed_to")
    if not any(key in args for key in keys):
        return
    entries = [] if args.get("clear_files") else [dict(entry) for entry in task.get("files", [])]
    entries = [entry for entry in entries if entry["path"] not in args.get("remove_file", [])]
    for spec in args.get("add_file", []):
        entry = parse_entry(spec)
        if any(entry["path"] == held["path"] for held in entries):
            raise refuse("field_invalid", f"a file entry for {entry['path']!r} already exists", subject=entry["path"])
        entries.append(entry)
    _modify(entries, args)
    set_list(task, "files", entries)


def _modify(entries: list[dict], args: dict) -> None:
    changes = (("op", _pairs(args.get("file_op", []), "--file-op")),
               ("reason", _pairs(args.get("file_reason", []), "--file-reason")),
               ("renamed_to", _pairs(args.get("file_renamed_to", []), "--file-renamed-to")))
    for key, pairs in changes:
        for path, text in pairs.items():
            entry = next((held for held in entries if held["path"] == path), None)
            if entry is None:
                raise refuse("field_invalid", f"no file entry for {path!r}", subject=path)
            if key == "op":
                entry["op"] = parse_entry(f"{path}:{text}")["op"]
            elif text:
                entry[key] = text
            else:
                entry.pop(key, None)
