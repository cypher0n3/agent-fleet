"""Read, check, and write the task file.

Satisfies R-TODOS-003 (a missing file is an error and nothing is created), R-TODOS-010, R-TODOS-012, R-TODOS-080,
R-FMT-024 (the schema is checked on every load and before every write), R-FMT-022 (`meta.updated` is set by
every change), R-COMPAT-002 (an old file is refused before any parse and never written), R-FLEET-095 (a copy of
the original precedes a repair), R-TODOS-076 to R-TODOS-078 (writers take turns under one lock; readers take none).
"""

from __future__ import annotations

import contextlib
import itertools
import os
import tempfile
from collections.abc import Iterable, Iterator
from pathlib import Path

from agent_fleet_lib import envelope, file_check, file_kinds, file_repair, fileio, schema_lite, yaml_subset
from agent_fleet_lib.errors import FleetError, remedy
from agent_fleet_lib.locked_file import locked

from . import models, repair
from .problems import refuse
from .session import Session

KIND = "agent-fleet-todo"
SCHEMA_PATH = Path(__file__).resolve().parents[2] / "assets" / "todos-schema.yaml"
SCHEMA_FILE = schema_lite.load_schema(SCHEMA_PATH)
SCHEMA = SCHEMA_FILE.root
TASK_ORDER = tuple(SCHEMA["$defs"]["task"]["properties"])
HEADER = ("schema", "kind")
REPAIR_CODES = ("repaired", "normalized", "defaulted", "dropped")


def new_body(title: str | None, now: str) -> dict:
    """Return the body of an empty task file."""
    meta = {"title": title} if title else {}
    return {"meta": {**meta, "created": now, "updated": now}, "todos": []}


def with_header(body: dict) -> dict:
    """Return the whole file's mapping: the header first, then the body."""
    return {"schema": file_kinds.SCHEMA_VERSIONS[KIND], "kind": KIND, **body}


def check_schema(instance: dict, subject: object, code: str = "validation_failed") -> None:
    """Check a whole file mapping against the schema; a failure names the failing paths (R-FMT-024)."""
    schema_lite.check(SCHEMA_FILE, instance, str(subject), code)


def validate_body(body: dict, path: object, conflicts: frozenset[str] = frozenset()) -> None:
    """Run the schema and the tree checks; each refuses with an error record and changes nothing."""
    check_schema(with_header(body), path)
    models.check_tree(body["todos"], conflicts)


def read_body(session: Session, dry_run: bool = False) -> dict:
    """Read the task file, repair drift in memory with a note for each repair, and check the result.

    A dry run reports each repair as `would_repair`. A task whose history does not end on its status is not repaired:
    it is recorded in `session.repairs.conflicts` and its history is left as it is (R-FLEET-094, file-repair.md).
    """
    text = fileio.read_text(session.path)
    file_check.check_text(text, session.path, KIND)
    try:
        data = yaml_subset.loads(text)
    except yaml_subset.YamlError as error:
        raise FleetError("yaml_invalid", f"{session.path}: {error}", subject=str(session.path),
                         line=error.line) from error
    body = data.detach(*HEADER)
    before = len(session.notes)
    repair.repair_body(body, session)
    session.notes.extend(file_repair.repair_document(SCHEMA, with_header(body)))
    session.repairs.conflicts.clear()
    repair.derive_history(body["todos"], session)
    check_schema(with_header(body), session.path, "file_invalid")
    repair.drop_missing(body, session)
    models.check_tree(body["todos"], frozenset(session.repairs.conflicts))
    repaired = [note for note in session.notes[before:] if note["code"] in REPAIR_CODES]
    session.repairs.original = text if repaired else None
    if dry_run:
        for note in repaired:
            note["code"] = "would_repair"
    return body


def require_file(session: Session) -> None:
    """Refuse a missing board before anything is created (R-TODOS-003)."""
    if not session.path.exists():
        raise FleetError("file_missing", f"{session.path} does not exist", subject=str(session.path),
                         remedies=[remedy("create it with init", ["todos.py", "init", "--file", str(session.path)])])


def view(session: Session) -> dict:
    """Return the checked body for a command that only reads; it takes no lock and writes no repair."""
    require_file(session)
    return read_body(session)


@contextlib.contextmanager
def editing(session: Session, dry_run: bool = False) -> Iterator[dict]:
    """Hold the file's lock and yield the checked body; the caller changes it and then calls `commit`."""
    require_file(session)
    with locked(session.path):
        yield read_body(session, dry_run)


def guard(session: Session, tasks: Iterable[dict]) -> None:
    """Refuse a change to a task whose status and history disagree, or that sits under one (file-repair.md)."""
    for task in tasks:
        found = session.repairs.conflicts.get(task["id"])
        if found:
            raise refuse("field_conflict", found["message"], subject=task["id"], remedies=found["remedies"])


def ordered(body: dict) -> dict:
    """Put each new task's keys in the schema's order; a loaded task keeps the layout it was read with."""
    _order_list(body["todos"])
    return body


def _order_list(todos: list) -> None:
    for index, task in enumerate(todos):
        if isinstance(task, yaml_subset.CommentedMap):
            _order_list(task.get("subtasks", []))
        else:
            todos[index] = {key: task[key] for key in TASK_ORDER if key in task}


def keep_original(session: Session, path: Path, text: str) -> None:
    """Copy a file as it was before a repair to `${TMPDIR:-/tmp}/agent-tool-repair/todos/`, and say where.

    The copy is named `<compact local time>-<file name>`, gets `-1`, `-2` after the name when that exists, and is
    readable by the user only (file-repair.md, Repair Copy).
    """
    stamp = session.clock().astimezone().strftime("%Y%m%dT%H%M%S%z")
    folder = Path(session.environment.get("TMPDIR") or tempfile.gettempdir()) / "agent-tool-repair" / "todos"
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    target = folder / f"{stamp}-{path.name}"
    for number in itertools.count(1):
        try:
            descriptor = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            break
        except FileExistsError:
            target = folder / f"{stamp}-{path.name}-{number}"
    with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
        handle.write(text)
    session.note("saved_original", file=str(target))


def write_file(path: Path, body: dict) -> None:
    """Write the whole file atomically: the header, then the body."""
    fileio.write_text_atomic(path, envelope.dumps_text(body, SCHEMA_FILE, path))


def commit(session: Session, body: dict, dry_run: bool = False) -> None:
    """Check the changed body, set `meta.updated`, and write it, unless this is a dry run (R-TODOS-012, -014)."""
    body["meta"]["updated"] = session.now()
    final = ordered(body)
    validate_body(final, session.path, frozenset(session.repairs.conflicts))
    if not dry_run:
        if session.repairs.original is not None:
            keep_original(session, session.path, session.repairs.original)
        for task, _ in models.walk(final["todos"]):
            if session.repairs.conflicts.get(task["id"], {}).get("injected") and not task["status_history"]:
                del task["status_history"]
        write_file(session.path, final)
