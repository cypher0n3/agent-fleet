"""Read, check, and write the task file.

Satisfies R-TODOS-003 (a missing file is an error and nothing is created), R-TODOS-010, R-TODOS-012, R-TODOS-080,
R-FMT-024 (the schema is checked on every load and before every write), R-FMT-022 (`meta.updated` is set by
every change), R-COMPAT-002 (an old file is refused before any parse and never written), R-FLEET-095 (a copy of
the original precedes a repair), R-TODOS-076 to R-TODOS-078 (writers take turns under one lock; readers take none).
"""

from __future__ import annotations

import contextlib
from collections.abc import Iterable, Iterator
from pathlib import Path

from agent_fleet_lib import file_check, file_kinds, file_repair, fileio, repair_copy, schema_lite, yaml_subset
from agent_fleet_lib.errors import FleetError, remedy
from agent_fleet_lib.locked_file import locked
from agent_fleet_lib.repair_copy import RepairCopy

from . import models, repair
from .problems import refuse
from .session import Session

KIND = "agent-fleet-todo"
SCHEMA_PATH = Path(__file__).resolve().parents[2] / "assets" / "todos-schema.yaml"
SCHEMA_FILE = schema_lite.load_schema(SCHEMA_PATH)
SCHEMA = SCHEMA_FILE.root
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
    session.repairs.repaired = bool(repaired)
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


def keep_original(session: Session, path: Path) -> None:
    """Copy a file as it is, before a repair is written over it, to the tool's repair folder, and say where."""
    copying = RepairCopy("todos", session.environment, session.clock().astimezone())
    session.notes.append(repair_copy.save_original(path, copying))


def write_file(path: Path, body: dict) -> None:
    """Write the whole file atomically: the header, then the body; the caller has checked it against the schema."""
    header = {"schema": SCHEMA_FILE.version, "kind": SCHEMA_FILE.kind}
    document = body.attach(header) if isinstance(body, yaml_subset.CommentedMap) else {**header, **body}
    fileio.write_text_atomic(path, yaml_subset.dumps(document))


def commit(session: Session, body: dict, dry_run: bool = False) -> None:
    """Check the changed body, set `meta.updated`, and write it, unless this is a dry run (R-TODOS-012, -014)."""
    body["meta"]["updated"] = session.now()
    file_repair.order_keys(SCHEMA, body)
    validate_body(body, session.path, frozenset(session.repairs.conflicts))
    if not dry_run:
        for task, _ in models.walk(body["todos"]):
            if session.repairs.conflicts.get(task["id"], {}).get("injected"):
                del task["status_history"]  # the file never had one; the check above needed a stand-in
        if session.repairs.repaired:
            keep_original(session, session.path)
        write_file(session.path, body)
