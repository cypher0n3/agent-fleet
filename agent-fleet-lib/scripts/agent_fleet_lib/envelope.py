"""Load and save tool-maintained files: schema and kind first, then the body, checked against its schema.

Satisfies R-LIB-010, R-LIB-011, and R-LIB-041 (docs/specs/agent-fleet-lib.md, File Envelope, and
Tool-Maintained File Repair, old-format refusal). Old files are refused by ``file_check.read_header`` and are
never repaired, locked, or copied. A write that fails its schema changes nothing. YAML is written by
``yaml_subset`` with the tool header; a message is Markdown with YAML front matter and carries no header.
Writes are not atomic here: ``fileio.write_text_atomic`` is unit L06's (Locked Writes).
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path

from .errors import BY_CODE, FleetError
from .file_check import front_layout, json_records, mapping_text, read_header, schema_failure
from .file_kinds import FRONT_MATTER, index, version
from .yaml_header import Tool
from .yaml_subset import dump, dump_file, load as load_yaml

_OWN = frozenset({"agent-fleet-policy", "agent-fleet-monitor-state"})


def load(path: Path, kind: str) -> dict:
    """Return the mapping in ``path`` after the header and schema checks.

    pre: isinstance(path, Path) and isinstance(kind, str)
    post: isinstance(__return__, dict) and list(__return__)[:2] == ["schema", "kind"]
    raises: FleetError, ValueError
    """
    read_header(path, kind)
    return dict(load_yaml(mapping_text(path.read_text(encoding="utf-8"))))


def load_records(path: Path, kind: str) -> list[dict]:
    """Return the NDJSON records in ``path`` after the header and schema checks.

    pre: isinstance(path, Path) and isinstance(kind, str)
    post: isinstance(__return__, list) and all("schema" in item and "kind" in item for item in __return__)
    raises: FleetError, ValueError
    """
    read_header(path, kind)
    records = json_records(path.read_text(encoding="utf-8"))[0]
    return [dict(item) for item in records]


def save(path: Path, kind: str, body: dict, tool: Tool | None = None, *, text: str = "") -> None:
    """Write ``body`` with schema and kind first. A schema failure leaves the file untouched.

    A YAML kind takes the ``tool`` that names the header comment. A front-matter kind (a message) takes no tool
    and writes ``text`` after the closing marker. Either mismatch, or ``text`` on a YAML kind, is a ValueError.

    pre: isinstance(path, Path) and isinstance(kind, str) and isinstance(body, dict)
    pre: isinstance(text, str) and (kind in FRONT_MATTER) == (tool is None) and (kind in FRONT_MATTER or text == "")
    post: __return__ is None
    raises: FleetError, ValueError, OSError
    """
    if (kind in FRONT_MATTER) != (tool is None):
        raise ValueError("a YAML kind takes a tool and a front-matter kind takes none")
    if text and kind not in FRONT_MATTER:
        raise ValueError("only a front-matter kind has body text")
    document = _document(kind, body)
    _require_schema(document, kind, path)
    if tool is None:
        _write_text(path, front_text(dump(document), text))
    else:
        dump_file(document, path, tool)


def save_records(path: Path, kind: str, records: list[dict]) -> None:
    """Write one NDJSON record per item, each starting with schema and kind.

    pre: isinstance(path, Path) and isinstance(kind, str) and isinstance(records, list)
    post: __return__ is None
    raises: FleetError, ValueError, OSError
    """
    lines = [_record_line(kind, record, path) for record in records]
    _write_text(path, "\n".join(lines) + "\n")


def update(path: Path, kind: str, change: Callable[[dict], None], tool: Tool | None = None) -> dict:
    """Load ``path``, apply ``change``, and write it back. A failed check leaves the file as it was.

    Only the fields ``change`` sets are rewritten: comments, line ends, and, for a message, the marker text, a BOM,
    and the body text stay as they were. A YAML kind loses a BOM, as the YAML subset repairs it. A message held as
    bare YAML is written back as front matter with an empty body, its markers using the YAML's line end.
    ``change`` may not alter ``schema`` or ``kind``, and a kind that takes a tool and one that takes none are not
    mixed (a ValueError).

    pre: isinstance(path, Path) and isinstance(kind, str) and callable(change)
    pre: (kind in FRONT_MATTER) == (tool is None)
    post: isinstance(__return__, dict)
    raises: FleetError, ValueError, OSError
    """
    if (kind in FRONT_MATTER) != (tool is None):
        raise ValueError("a YAML kind takes a tool and a front-matter kind takes none")
    read_header(path, kind)
    raw = path.read_bytes().decode("utf-8")
    layout = front_layout(raw) if kind in FRONT_MATTER else None
    document = load_yaml(raw if layout is None else layout[1])
    change(document)
    _prune(document)
    if list(document)[:2] != ["schema", "kind"] or (document["schema"], document["kind"]) != (version(kind), kind):
        raise ValueError("a change may not alter schema or kind")
    _require_schema(document, kind, path)
    if tool is not None:
        dump_file(document, path, tool)
    elif layout is None:
        _write_text(path, front_text(dump(document), "", document.yaml_newline))
    else:
        _write_text(path, layout[0] + dump(document) + layout[2] + layout[3])
    return document


def front_text(yaml_text: str, text: str, newline: str = "\n") -> str:
    r"""Return the file text of a front-matter file: the YAML between markers, then ``text`` unchanged.

    pre: isinstance(yaml_text, str) and isinstance(text, str) and newline in ("\n", "\r\n")
    post: __return__ == "---" + newline + yaml_text + "---" + newline + text
    """
    return f"---{newline}{yaml_text}---{newline}{text}"


def read_files(files: list[tuple[Path, str]], *, monitor: bool = False) -> dict:
    """Read each file, collect every refusal, and name each file that was read.

    Exit 11 when any file is old. A monitor instead reports ``old_format_file`` and keeps running when the
    old file is not its own policy or state file.

    pre: isinstance(files, list) and isinstance(monitor, bool)
    post: set(__return__) == {"read", "errors", "conditions", "code"} and isinstance(__return__["code"], int)
    """
    return read_report(files, [_refusal(path, kind) for path, kind in files], monitor)


def read_report(files: list[tuple[Path, str]], refusals: list[dict | None], monitor: bool) -> dict:
    """Return the report for files and the error record, or None, that reading each one gave.

    pre: isinstance(files, list) and isinstance(refusals, list) and len(files) == len(refusals)
    pre: isinstance(monitor, bool) and all(isinstance(item, tuple) and len(item) == 2 for item in files)
    pre: all(isinstance(path, Path) and isinstance(kind, str) for path, kind in files)
    pre: all(item is None or (isinstance(item, dict) and item.get("code") in BY_CODE) for item in refusals)
    post: set(__return__) == {"read", "errors", "conditions", "code"} and isinstance(__return__["code"], int)
    """
    report: dict = {"read": [], "errors": [], "conditions": [], "code": 0, "fatal": False, "other": 0}
    for (path, kind), error in zip(files, refusals):
        report["read"].append(path.name)
        if error is not None:
            report["errors"].append(error)
            _collect(report, error, kind, monitor, path)
    report["code"] = 11 if report["fatal"] else report["other"]
    return {key: report[key] for key in ("read", "errors", "conditions", "code")}


def _refusal(path: Path, kind: str) -> dict | None:
    """Return the error record from reading ``path`` as ``kind``, or None when the header is current."""
    try:
        read_header(path, kind)
    except FleetError as error:
        return error.record()
    return None


def _collect(report: dict, error: dict, kind: str, monitor: bool, path: Path) -> None:
    """Record one refusal. A monitor's old file, other than its policy or state, is a degraded condition."""
    code = error["code"]
    if code == "old_format" and monitor and kind not in _OWN:
        report["conditions"].append({"code": "old_format_file", "subject": str(path)})
        return
    if code == "old_format":
        report["fatal"] = True
        return
    if not report["other"]:
        report["other"] = BY_CODE[code]["exit"]


def _write_text(path: Path, text: str) -> None:
    """Write ``text`` to ``path`` as it is. A folder is refused, as ``yaml_subset.dump_file`` refuses one."""
    if path.is_dir():
        raise IsADirectoryError(f"{path} is a folder, not a file")
    path.write_text(text, encoding="utf-8", newline="")


def _document(kind: str, body: dict) -> dict:
    """Return ``body`` with this kind's schema version and kind as the first two fields. None values are absent."""
    document: dict = {"schema": version(kind), "kind": kind}
    for key, value in _present(body).items():
        if key not in document:
            document[key] = value
    return document


def _prune(mapping: dict) -> None:
    """Remove, in place, the keys that hold None at every mapping depth."""
    for key in [key for key, value in mapping.items() if value is None]:
        del mapping[key]
    for value in mapping.values():
        if isinstance(value, dict):
            _prune(value)


def _present(mapping: dict) -> dict:
    """Return ``mapping`` without the keys that hold None, at every mapping depth."""
    return {key: _present(value) if isinstance(value, dict) else value
            for key, value in mapping.items() if value is not None}


def _record_line(kind: str, record: dict, path: Path) -> str:
    """Return one checked NDJSON line for ``record``."""
    document = _document(kind, record)
    _require_schema(document, kind, path)
    return json.dumps(document, ensure_ascii=False)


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
