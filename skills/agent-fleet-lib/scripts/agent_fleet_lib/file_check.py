"""The one place that decides whether a tool-maintained file is old, new, or unsupported.

Satisfies R-COMPAT-001 to R-COMPAT-005 (only the header decides, never the file's shape; an old file is
refused with an error that names the file and the `agent-fleet-migrate` skill, and is never touched or
repaired), R-FMT-025 (the header is `schema` then `kind`), R-FMT-024 (the current version comes from the
schema index), R-OUT-009 (the remedy is a record), R-MIG-002.

The header is the first two content lines of a YAML file, the first two lines of a front matter block, or the
first NDJSON record (each NDJSON record holds it).
"""

from __future__ import annotations

import itertools
import json
import re
from pathlib import Path

from . import yaml_subset
from .errors import FleetError, remedy
from .file_kinds import SCHEMA_VERSIONS, check_kind

MIGRATE_SKILL = "agent-fleet-migrate"
HEAD_LINES = 24
_FIELD = re.compile(r"(schema|kind):[ ]+(\S+)[ ]*(#.*)?")


def header_fields(head: str) -> tuple[object, object]:
    """Return the `schema` and `kind` values at the top of a file's first lines, or None for a missing one.

    The schema is an `int` only when it is written as an integer; the kind is its text.
    """
    lines = [line for line in head.removeprefix("\ufeff").splitlines() if line.strip() and not line.startswith("#")]
    if lines and lines[0].startswith("{"):
        return _record_fields(lines[0])
    if lines and lines[0].strip() == "---":
        lines = lines[1:]
    found = [_FIELD.fullmatch(line) for line in lines[:2]]
    if [match and match.group(1) for match in found] != ["schema", "kind"]:
        return None, None
    schema = found[0].group(2)
    return (int(schema) if schema.isdigit() else None), found[1].group(2)


def _record_fields(line: str) -> tuple[object, object]:
    try:
        record = json.loads(line)
    except ValueError:
        return None, None
    return (record.get("schema"), record.get("kind")) if isinstance(record, dict) else (None, None)


def check_fields(path: Path | str, expected_kind: str, schema: object, kind: object) -> int:
    """Return the file's schema version when `schema` and `kind` say it is current; else raise.

    A missing header or a lower schema is `old_format` (exit 11). A higher schema or another kind is
    `unsupported_file` (exit 16), with the supported `schema` and the file's `kind` as fields.
    """
    current = SCHEMA_VERSIONS[check_kind(expected_kind)]
    if not isinstance(schema, int) or isinstance(schema, bool) or not isinstance(kind, str) or schema < current:
        raise FleetError(
            "old_format", f"{path} is in an old format; convert it with the {MIGRATE_SKILL} skill", subject=str(path),
            remedies=[remedy(f"convert the file with the {MIGRATE_SKILL} skill", skill=MIGRATE_SKILL)])
    if schema > current or kind != expected_kind:
        raise FleetError("unsupported_file", f"{path} is not a {expected_kind} file at schema {current}",
                         subject=str(path), schema=current, kind=kind)
    return schema


def check_text(text: str, path: Path | str, expected_kind: str) -> int:
    """Check the header in the first lines of text; return the schema version, or raise as `check_fields` does."""
    schema, kind = header_fields("\n".join(text.splitlines()[:HEAD_LINES]))
    return check_fields(path, expected_kind, schema, kind)


def parse_text(text: str, path: Path | str, expected_kind: str) -> object:
    """Check the header of a YAML file's text, then parse it; a text that is not YAML is `yaml_invalid`."""
    check_text(text, path, expected_kind)
    try:
        return yaml_subset.loads(text)
    except yaml_subset.YamlError as error:
        raise FleetError("yaml_invalid", f"{path}: {error}", subject=str(path), line=error.line) from error


def read_header(path: Path, expected_kind: str) -> int:
    """Read only the first lines of the file at path and check its header (the file is not parsed or changed)."""
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            head = "".join(itertools.islice(handle, HEAD_LINES))
    except FileNotFoundError as error:
        raise FleetError("file_missing", f"{path} does not exist", subject=str(path)) from error
    except OSError as error:
        raise FleetError("file_unreadable", f"{path} cannot be read: {error}", subject=str(path)) from error
    return check_text(head, path, expected_kind)
