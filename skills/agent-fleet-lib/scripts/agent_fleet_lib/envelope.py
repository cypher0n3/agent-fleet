"""Load and save tool-maintained files: `schema` and `kind` first, then the body, checked against its schema.

Satisfies R-FMT-025 (every file begins `schema: <int>` and `kind: agent-fleet-<type>`), R-FMT-024 (the schema
check on every load and before every write), R-COMPAT-002 (an old file is refused by `file_check` before any
parse, and is never written), R-FMT-027 (NDJSON files hold the header in every record), R-FMT-022 (the
caller keeps `meta.updated`), owner ruling OQ-05 (a stored file is repaired before it is refused: aliased values
and declared defaults, each a note, written back at the next save).
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from . import ndjson, yaml_subset
from .errors import FleetError
from .file_check import check_fields, check_text, read_header
from .fileio import read_text, write_text_atomic
from .locked_file import locked
from .repair_copy import RepairCopy, save_original
from .file_repair import repair_document
from .schema_lite import Schema, check

_HEADER = ("schema", "kind")


def loads_text(text: str, schema: Schema, path: Path, notes: list[dict] | None = None) -> dict:
    """Return the body of a YAML file's text after the header check, repair, and schema check.

    The text is never changed; each repair is appended to `notes`, and the caller's next save writes it back.
    """
    check_text(text, path, schema.kind)
    try:
        data = yaml_subset.loads(text)
    except yaml_subset.YamlError as error:
        raise FleetError("yaml_invalid", f"{path}: {error}", subject=str(path), line=error.line) from error
    found = repair_document(schema.root, data)
    check(schema, data, str(path), "file_invalid")
    if notes is not None:
        notes.extend(found)
    return data.detach(*_HEADER)


def dumps_text(body: dict, schema: Schema, path: Path) -> str:
    """Return the file text for body after the schema check; the header comes first."""
    header = {"schema": schema.version, "kind": schema.kind}
    document = body.attach(header) if isinstance(body, yaml_subset.CommentedMap) else {**header, **body}
    check(schema, document, str(path))
    return yaml_subset.dumps(document)


def load(path: Path, schema: Schema, notes: list[dict] | None = None) -> dict:
    """Read a YAML file and return its body, repaired; `notes` collects the repairs."""
    return loads_text(read_text(path), schema, path, notes)


def save(path: Path, schema: Schema, body: dict) -> None:
    """Write body to path atomically, after the schema check, under the file's lock.

    A caller that also reads uses `update`, which holds the lock across the read and the write.
    """
    with locked(path) as real:
        write_text_atomic(real, dumps_text(body, schema, path))


def update(path: Path, schema: Schema, change: Callable[[dict], None], create: Callable[[], dict] | None = None,
           notes: list[dict] | None = None, copying: RepairCopy | None = None) -> dict:
    """Read, change, and write one file under its lock; return the new body.

    A missing file is started from `create()` when given, else `file_missing` is raised. A repaired file is
    written back by this save, and when `copying` is given its original is first copied to the repair folder
    (`repair_copy.save_original`) and the `saved_original` note is added to `notes`. A failed check leaves the file
    as it was.
    """
    with locked(path) as real:
        found: list[dict] = []
        body = load(real, schema, found) if real.exists() or create is None else create()
        if notes is not None:
            notes.extend(found)
        change(body)
        if found and copying is not None:
            copied = save_original(real, copying)
            if notes is not None:
                notes.append(copied)
        write_text_atomic(real, dumps_text(body, schema, path))
    return body


def load_records(path: Path, schema: Schema, notes: list[dict] | None = None) -> list[dict]:
    """Read an NDJSON file and return its records without their header fields, each repaired and checked."""
    text = read_text(path)
    if text.strip():
        read_header(path, schema.kind)
    records = ndjson.loads(text, str(path))
    bodies = []
    for number, record in enumerate(records, 1):
        check_fields(path, schema.kind, record.get("schema"), record.get("kind"))
        found = repair_document(schema.root, record, prefix=f"$[{number - 1}]")
        check(schema, record, f"{path} record {number}", "file_invalid")
        if notes is not None:
            notes.extend(found)
        bodies.append({key: value for key, value in record.items() if key not in _HEADER})
    return bodies


def append_record(path: Path, schema: Schema, record: dict) -> None:
    """Add one record, with the header fields first, to an NDJSON file under its lock."""
    document = {"schema": schema.version, "kind": schema.kind, **record}
    check(schema, document, str(path))
    line = ndjson.dumps_line(document)
    with locked(path):
        if path.exists() and path.stat().st_size:
            with open(path, encoding="utf-8") as handle:
                head = ndjson.loads(handle.readline(), str(path))
            check_fields(path, schema.kind, head[0].get("schema") if head else None,
                         head[0].get("kind") if head else None)
        with open(path, "a", encoding="utf-8") as handle:
            handle.write(line + "\n")
