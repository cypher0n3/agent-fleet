"""Load and save tool-maintained files: schema and kind first, then the body, checked against its schema.

Satisfies R-LIB-010, R-LIB-011, and R-LIB-041 (docs/specs/agent-fleet-lib.md, File Envelope, and
Tool-Maintained File Repair, old-format refusal). Old files are refused by ``file_check.read_header`` and are
never repaired, locked, or copied. A write that fails its schema changes nothing.
"""

from __future__ import annotations

import json
import math
from collections.abc import Callable
from pathlib import Path

from . import yaml_scalars as scalars
from .errors import FleetError
from .file_check import json_records, mapping_text, read_header, schema_failure
from .file_kinds import index, version
from .yaml_subset import load as load_yaml

_OWN = frozenset({"agent-fleet-policy", "agent-fleet-monitor-state"})
_BAD_KEY = "&*!%@`|>[{,]}#'\" \t"


def load(path: Path, kind: str) -> dict:
    """Return the mapping in ``path`` after the header and schema checks.

    pre: isinstance(path, Path) and isinstance(kind, str)
    post: isinstance(__return__, dict) and list(__return__)[:2] == ["schema", "kind"]
    raises: FleetError, ValueError
    """
    read_header(path, kind)
    document = load_yaml(mapping_text(path.read_text(encoding="utf-8")))
    return dict(document)


def load_records(path: Path, kind: str) -> list[dict]:
    """Return the NDJSON records in ``path`` after the header and schema checks.

    pre: isinstance(path, Path) and isinstance(kind, str)
    post: isinstance(__return__, list) and all("schema" in item and "kind" in item for item in __return__)
    raises: FleetError, ValueError
    """
    read_header(path, kind)
    records = json_records(path.read_text(encoding="utf-8"))[0]
    return [dict(item) for item in records]


def save(path: Path, kind: str, body: dict) -> None:
    """Write ``body`` with schema and kind first. A schema failure leaves the file untouched.

    pre: isinstance(path, Path) and isinstance(kind, str) and isinstance(body, dict)
    post: __return__ is None
    raises: FleetError, ValueError
    """
    document = _with_header(kind, body)
    _require_schema(document, kind, path)
    path.write_text(_dump(document), encoding="utf-8")


def save_records(path: Path, kind: str, records: list[dict]) -> None:
    """Write one NDJSON record per item, each starting with schema and kind.

    pre: isinstance(path, Path) and isinstance(kind, str) and isinstance(records, list)
    post: __return__ is None
    raises: FleetError, ValueError
    """
    lines = []
    for record in records:
        document = _with_header(kind, record)
        _require_schema(document, kind, path)
        lines.append(json.dumps(document, ensure_ascii=False))
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def update(path: Path, kind: str, change: Callable[[dict], None]) -> dict:
    """Load ``path``, apply ``change``, and write it back. A failed check leaves the file as it was.

    pre: isinstance(path, Path) and isinstance(kind, str) and callable(change)
    post: isinstance(__return__, dict)
    raises: FleetError, ValueError
    """
    document = load(path, kind)
    change(document)
    save(path, kind, document)
    return document


def read_files(files: list[tuple[Path, str]], *, monitor: bool = False) -> dict:
    """Read each file, collect every refusal, and name each file that was read.

    Exit 11 when any file is old. A monitor instead reports ``old_format_file`` and keeps running when the
    old file is not its own policy or state file.

    pre: isinstance(files, list) and isinstance(monitor, bool)
    post: set(__return__) == {"read", "errors", "conditions", "code"} and isinstance(__return__["code"], int)
    """
    report: dict = {"read": [], "errors": [], "conditions": [], "code": 0, "fatal": False, "other": 0}
    for path, kind in files:
        report["read"].append(path.name)
        try:
            read_header(path, kind)
        except FleetError as error:
            report["errors"].append(error.record())
            _collect(report, error, kind, monitor, path)
    report["code"] = 11 if report["fatal"] else report["other"]
    return {key: report[key] for key in ("read", "errors", "conditions", "code")}


def _collect(report: dict, error: FleetError, kind: str, monitor: bool, path: Path) -> None:
    """Record one refusal. A monitor's old file, other than its policy or state, is a degraded condition."""
    if error.code == "old_format" and monitor and kind not in _OWN:
        report["conditions"].append({"code": "old_format_file", "subject": str(path)})
        return
    if error.code == "old_format":
        report["fatal"] = True
        return
    if not report["other"]:
        report["other"] = error.exit_code


def _with_header(kind: str, body: dict) -> dict:
    """Return ``body`` with this kind's schema version and kind as the first two fields. None values are absent."""
    document: dict = {"schema": version(kind), "kind": kind}
    for key, value in body.items():
        if key in document or value is None:
            continue
        document[key] = value
    return document


def _require_schema(document: dict, kind: str, path: Path) -> None:
    """Raise validation_failed, naming the schema path, when ``document`` fails the generated schema."""
    failure = schema_failure(document, kind)
    if failure is None:
        return
    shown = _schema_path(kind)
    message = f"The change does not fit the schema {shown}."
    raise FleetError("validation_failed", message, subject=str(path)) from failure


def _schema_path(kind: str) -> str:
    """Return the repository-relative schema path published for ``kind``."""
    found = [str(row["path"]) for row in index() if row["kind"] == kind]
    return found[0]


def _dump(document: dict) -> str:
    """Return block YAML for ``document``, ending in a newline."""
    return _mapping(document, 0) + "\n"


def _mapping(mapping: dict, indent: int) -> str:
    """Return a block mapping. Nested collections go on the following lines."""
    lines = []
    pad = " " * indent
    for key, value in mapping.items():
        if not isinstance(key, str):
            raise ValueError("a key is a string")
        block = _nested(value, indent + 2)
        head = f"{pad}{_key(key)}:"
        lines.append(f"{head} {_inline(value)}" if block is None else head)
        if block is not None:
            lines.append(block)
    return "\n".join(lines)


def _nested(value: object, indent: int) -> str | None:
    """Return the block text of a non-empty collection, or None when the value is one inline scalar."""
    if isinstance(value, dict):
        kept = {key: item for key, item in value.items() if item is not None}
        return _mapping(kept, indent) if kept else None
    if isinstance(value, list) and value:
        return _sequence(value, indent)
    return None


def _sequence(values: list, indent: int) -> str:
    """Return a block sequence. A mapping item starts on the dash line."""
    lines = []
    pad = " " * indent
    for item in values:
        block = _nested(item, indent + 2)
        if block is None:
            lines.append(f"{pad}- {_inline(item)}")
            continue
        if not isinstance(item, dict):
            raise ValueError("a sequence directly inside a sequence item is not supported")
        first, separator, rest = block.partition("\n")
        lines.append(f"{pad}- {first.lstrip()}")
        if separator:
            lines.append(rest)
    return "\n".join(lines)


def _key(key: str) -> str:
    """Return ``key`` as a plain key when the reader would load it as that string, else quoted."""
    if _plain_key(key):
        return key
    return json.dumps(key, ensure_ascii=False)


def _plain_key(key: str) -> bool:
    """Return whether ``key`` can be written unquoted and read back as the same string."""
    if not key or key[0] in _BAD_KEY or key[0] in "0123456789-+" or ": " in key or key.endswith(":"):
        return False
    if " #" in key:
        return False
    return scalars.resolve(key) == key


def _inline(value: object) -> str:
    """Return one scalar, or an empty flow collection, as the reader accepts it."""
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError("a stored number must be finite")
        return json.dumps(value)
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=False)
    if isinstance(value, dict):
        return "{}"
    if isinstance(value, list):
        return "[]"
    raise ValueError(f"cannot write a {type(value).__name__}")
