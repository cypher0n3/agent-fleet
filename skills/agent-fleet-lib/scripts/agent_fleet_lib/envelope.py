"""Load and save tool-maintained files: `schema` and `kind` first, then the body, checked against its schema.

Satisfies R-FMT-025 (every file begins `schema: <int>` and `kind: agent-fleet-<type>`), R-FMT-024 (the schema
check on every load and before every write), R-COMPAT-002 (an old file is refused by `file_check` before any
parse, and is never written), R-FMT-027 (NDJSON files hold the header in every record), R-FMT-022 (the
caller keeps `meta.updated`).
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from . import ndjson, yaml_subset
from .errors import FleetError
from .file_check import check_fields, check_text, read_header
from .fileio import read_text, write_text_atomic
from .locked_file import locked
from .schema_lite import Schema, validate

_HEADER = ("schema", "kind")


def loads_text(text: str, schema: Schema, path: Path) -> dict:
    """Return the body of a YAML file's text after the header and schema checks; the text is never changed."""
    check_text(text, path, schema.kind)
    try:
        data = yaml_subset.loads(text)
    except yaml_subset.YamlError as error:
        raise FleetError("yaml_invalid", f"{path}: {error}", subject=str(path), line=error.line) from error
    body = {key: value for key, value in data.items() if key not in _HEADER}
    validate(schema, body, str(path), "file_invalid")
    return body


def dumps_text(body: dict, schema: Schema, path: Path) -> str:
    """Return the file text for body after the schema check; the header comes first."""
    validate(schema, body, str(path))
    return yaml_subset.dumps({"schema": schema.version, "kind": schema.kind, **body})


def load(path: Path, schema: Schema) -> dict:
    """Read a YAML file and return its body."""
    return loads_text(read_text(path), schema, path)


def save(path: Path, schema: Schema, body: dict) -> None:
    """Write body to path atomically, after the schema check; the caller holds `locked(path)` when it also reads."""
    write_text_atomic(path, dumps_text(body, schema, path))


def update(path: Path, schema: Schema, change: Callable[[dict], None],
           create: Callable[[], dict] | None = None) -> dict:
    """Read, change, and write one file under its lock; return the new body.

    A missing file is started from `create()` when given, else `file_missing` is raised. A failed check
    leaves the file as it was.
    """
    with locked(path) as real:
        body = load(real, schema) if real.exists() or create is None else create()
        change(body)
        save(real, schema, body)
    return body


def load_records(path: Path, schema: Schema) -> list[dict]:
    """Read an NDJSON file and return its records without their header fields, each checked against the schema."""
    text = read_text(path)
    if text.strip():
        read_header(path, schema.kind)
    records = ndjson.loads(text, str(path))
    bodies = []
    for number, record in enumerate(records, 1):
        check_fields(path, schema.kind, record.get("schema"), record.get("kind"))
        body = {key: value for key, value in record.items() if key not in _HEADER}
        validate(schema, body, f"{path} record {number}", "file_invalid")
        bodies.append(body)
    return bodies


def append_record(path: Path, schema: Schema, record: dict) -> None:
    """Add one record, with the header fields first, to an NDJSON file under its lock."""
    validate(schema, record, str(path))
    line = ndjson.dumps_line({"schema": schema.version, "kind": schema.kind, **record})
    with locked(path):
        if path.exists() and path.stat().st_size:
            with open(path, encoding="utf-8") as handle:
                head = ndjson.loads(handle.readline(), str(path))
            check_fields(path, schema.kind, head[0].get("schema") if head else None,
                         head[0].get("kind") if head else None)
        with open(path, "a", encoding="utf-8") as handle:
            handle.write(line + "\n")
