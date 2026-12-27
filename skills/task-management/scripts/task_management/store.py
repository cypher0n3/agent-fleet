"""Read, check, and write the task file.

Satisfies R-TODOS-003 (a missing file is an error and nothing is created), R-TODOS-010, R-TODOS-012, R-TODOS-080,
R-FMT-024 (the schema is checked on every load and before every write), R-FMT-022 (`meta.updated` is set by
every change), R-COMPAT-002 (an old file is refused before any parse and never written), R-FLEET-095 (a copy of
the original precedes a repair), R-TODOS-076 to R-TODOS-078 (writers take turns under one lock; readers take none).
"""

from __future__ import annotations

import contextlib
import tempfile
from collections.abc import Iterator
from pathlib import Path

from agent_fleet_lib import envelope, file_check, file_kinds, file_repair, fileio, schema_lite, yaml_subset
from agent_fleet_lib.errors import FleetError, remedy
from agent_fleet_lib.locked_file import locked

from . import models, repair
from .session import Session

KIND = "agent-fleet-todo"
SCHEMA_PATH = Path(__file__).resolve().parents[2] / "assets" / "todos-schema.yaml"
SCHEMA_FILE = schema_lite.load_schema(SCHEMA_PATH)
SCHEMA = SCHEMA_FILE.root
TASK_ORDER = tuple(SCHEMA["$defs"]["task"]["properties"])
HEADER = ("schema", "kind")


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


def validate_body(body: dict, path: object) -> None:
    """Run the schema and the tree checks; each refuses with an error record and changes nothing."""
    check_schema(with_header(body), path)
    models.check_tree(body["todos"])


def read_body(session: Session) -> dict:
    """Read the task file, repair drift in memory with a note for each repair, and check the result."""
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
    repair.derive_history(body["todos"], session)
    check_schema(with_header(body), session.path, "file_invalid")
    repair.drop_missing(body, session)
    models.check_tree(body["todos"])
    session.repaired_from = text if len(session.notes) > before else None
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
def editing(session: Session) -> Iterator[dict]:
    """Hold the file's lock and yield the checked body; the caller changes it and then calls `commit`."""
    require_file(session)
    with locked(session.path):
        yield read_body(session)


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


def keep_original(session: Session) -> None:
    """Copy the file as it was before a repair into the temporary folder, and say where (R-FLEET-095)."""
    if session.repaired_from is not None:
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", prefix=f"{session.path.name}.", suffix=".orig",
                                         delete=False) as handle:
            handle.write(session.repaired_from)
        session.note("repaired", file=handle.name, old=str(session.path))


def write_file(path: Path, body: dict) -> None:
    """Write the whole file atomically: the header, then the body."""
    fileio.write_text_atomic(path, envelope.dumps_text(body, SCHEMA_FILE, path))


def commit(session: Session, body: dict, dry_run: bool = False) -> None:
    """Check the changed body, set `meta.updated`, and write it, unless this is a dry run (R-TODOS-012, -014)."""
    body["meta"]["updated"] = session.now()
    final = ordered(body)
    validate_body(final, session.path)
    if not dry_run:
        keep_original(session)
        write_file(session.path, final)
