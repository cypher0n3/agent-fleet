"""Decide whether a tool-maintained file is old, unsupported, or current.

Satisfies R-LIB-011 and R-LIB-041 (docs/specs/agent-fleet-lib.md, File Envelope, and Tool-Maintained File
Repair, old-format refusal). ``read_header`` is the only function that decides a file is old. It never
repairs, locks, or copies the file.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from .errors import FleetError, one_sentence, remedy
from .file_kinds import load_schema, version
from .schema_lite import SchemaValidationError, validate
from .yaml_subset import YamlLiteError, load as load_yaml

MIGRATE = "agent-fleet-migrate"
CONFIG = "agent-fleet-config"
_MARKER = re.compile(r"^---[ \t]*(#.*)?$")
_FIELD = re.compile(r"^(schema|kind):[ \t]+(\S+)[ \t]*(#.*)?$")


def read_header(path: Path, expected_kind: str) -> int:
    """Return the schema version when ``path`` is a current ``expected_kind`` file, or raise.

    A missing header or a lower schema is ``old_format`` (exit 11). A higher schema or another kind is
    ``unsupported_file`` (exit 1). A fleet config whose agent entries have no ``role`` key is old despite
    its header. The file is not changed.

    pre: isinstance(path, Path) and isinstance(expected_kind, str)
    post: isinstance(__return__, int) and not isinstance(__return__, bool)
    raises: FleetError, ValueError
    """
    text = _read(path)
    parts = front_parts(text)
    if parts is not None:
        return _classify_yaml(parts[0], path, expected_kind)
    if _first_content(text).startswith("{"):
        return _classify_ndjson(text, path, expected_kind)
    return _classify_yaml(text, path, expected_kind)


def mapping_text(text: str) -> str:
    """Return the YAML text a header is read from.

    A file that opens and closes a front-matter block contributes the text between the markers. Every other
    file contributes its whole text.

    pre: isinstance(text, str)
    post: isinstance(__return__, str)
    """
    parts = front_parts(text)
    return text if parts is None else parts[0]


def front_parts(text: str) -> tuple[str, str] | None:
    """Return the front-matter block and the body after its closing marker line, or None without a block.

    The body is every character after the closing marker line, unchanged.

    pre: isinstance(text, str)
    post: __return__ is None or (isinstance(__return__[0], str) and isinstance(__return__[1], str))
    """
    layout = front_layout(text)
    return None if layout is None else (layout[1], layout[3])


def front_layout(text: str) -> tuple[str, str, str, str] | None:
    """Return the opening (a BOM, leading comments, the marker line), the block, the closing marker line, and the body.

    The four parts joined give ``text`` again. None when the text has no complete front-matter block.

    pre: isinstance(text, str)
    post: __return__ is None or "".join(__return__) == text
    """
    bom = "\ufeff" if text.startswith("\ufeff") else ""
    lines = text.removeprefix(bom).splitlines(keepends=True)
    start = _content_index(lines)
    if start is None or _MARKER.fullmatch(lines[start].strip()) is None:
        return None
    for end in range(start + 1, len(lines)):
        if _MARKER.fullmatch(lines[end].strip()):
            return (bom + "".join(lines[:start + 1]), "".join(lines[start + 1:end]), lines[end],
                    "".join(lines[end + 1:]))
    return None


def json_records(text: str) -> tuple[list[dict], bool]:
    """Return the JSON objects in ``text`` and whether a later line failed to parse.

    Blank lines are skipped. A non-object, or a line that is not JSON, stops the list and sets the flag.

    pre: isinstance(text, str)
    post: isinstance(__return__[0], list) and isinstance(__return__[1], bool)
    """
    found: list[dict] = []
    for line in text.splitlines():
        if not line.strip():
            continue
        try:
            value = json.loads(line)
        except json.JSONDecodeError:
            return found, True
        if not isinstance(value, dict):
            return found, True
        found.append(value)
    return found, False


def _read(path: Path) -> str:
    """Return the file text. A missing file, an unreadable file, and undecodable bytes each raise FleetError."""
    try:
        return path.read_text(encoding="utf-8")
    except FileNotFoundError as error:
        raise FleetError("file_missing", subject=str(path)) from error
    except UnicodeDecodeError as error:
        raise _old(path) from error
    except OSError as error:
        raise FleetError("file_unreadable", subject=str(path)) from error


def _content_index(lines: list[str]) -> int | None:
    """Return the index of the first content line, skipping blanks and comments."""
    for index, line in enumerate(lines):
        stripped = line.strip()
        if stripped and not stripped.startswith("#"):
            return index
    return None


def _first_content(text: str) -> str:
    """Return the first content line, or an empty string when the text has none."""
    lines = text.removeprefix("\ufeff").splitlines()
    index = _content_index(lines)
    return "" if index is None else lines[index].strip()


def _classify_yaml(text: str, path: Path, expected_kind: str) -> int:
    """Classify one YAML document or front-matter block."""
    supported = version(expected_kind)
    schema, kind, document = _yaml_header(text)
    _reject_header(schema, kind, supported, expected_kind, path)
    if _roles_missing(expected_kind, document):
        raise _old(path)
    if not isinstance(document, dict):
        raise FleetError("yaml_invalid", subject=str(path))
    _check_schema(document, expected_kind, path)
    return supported


def _classify_ndjson(text: str, path: Path, expected_kind: str) -> int:
    """Classify an NDJSON file from every complete record, then from a broken trailing line."""
    supported = version(expected_kind)
    records, broken = json_records(text)
    if not records:
        raise _old(path)
    for record in records:
        schema, kind = _json_pair(record)
        _reject_header(schema, kind, supported, expected_kind, path)
    if broken:
        raise FleetError("ndjson_invalid", subject=str(path))
    for record in records:
        _check_schema(record, expected_kind, path)
    return supported


def _yaml_header(text: str) -> tuple[object, object, object]:
    """Return schema, kind, and the parsed document. The document is None when the text does not parse."""
    try:
        document = load_yaml(text)
    except YamlLiteError:
        schema, kind = _scan(text)
        return schema, kind, None
    if not isinstance(document, dict) or list(document)[:2] != ["schema", "kind"]:
        return None, None, document
    return document["schema"], document["kind"], document


def _header_lines(text: str) -> list[str]:
    """Return the first two content lines, skipping blanks, comments, and a document marker."""
    lines: list[str] = []
    for raw in text.removeprefix("\ufeff").splitlines():
        stripped = raw.strip()
        if not stripped or stripped.startswith("#") or stripped == "---":
            continue
        lines.append(stripped)
        if len(lines) == 2:
            break
    return lines


def _scan(text: str) -> tuple[object, object]:
    """Return schema and kind from the first two content lines, or None when those lines are not the header."""
    lines = _header_lines(text)
    if len(lines) < 2:
        return None, None
    schema_match = _FIELD.fullmatch(lines[0])
    kind_match = _FIELD.fullmatch(lines[1])
    if schema_match is None or kind_match is None:
        return None, None
    if (schema_match.group(1), kind_match.group(1)) != ("schema", "kind"):
        return None, None
    token = schema_match.group(2)
    return (int(token) if token.isdigit() else None), kind_match.group(2)


def _json_pair(record: dict) -> tuple[object, object]:
    """Return schema and kind when they are the record's first two keys, else None."""
    if list(record)[:2] != ["schema", "kind"]:
        return None, None
    return record.get("schema"), record.get("kind")


def _valid(schema: object, kind: object) -> bool:
    """Return whether schema is an integer and kind is a non-empty string. A boolean is not an integer."""
    return isinstance(schema, int) and not isinstance(schema, bool) and isinstance(kind, str) and bool(kind)


def _reject_header(schema: object, kind: object, supported: int, expected_kind: str, path: Path) -> None:
    """Raise old_format or unsupported_file when the header is not the current expected kind."""
    if not _valid(schema, kind):
        raise _old(path)
    number = int(str(schema))
    if number < supported:
        raise _old(path)
    if number > supported or kind != expected_kind:
        raise _unsupported(path, supported, str(kind))


def _roles_missing(kind: str, document: object) -> bool:
    """Return whether a current fleet config has agent entries and none of them has a role key."""
    if kind != CONFIG or not isinstance(document, dict):
        return False
    agents = document.get("agents")
    if not isinstance(agents, dict) or not agents:
        return False
    return all(_lacks_role(entry) for entry in agents.values())


def _lacks_role(entry: object) -> bool:
    """Return whether one agent entry has no role key."""
    return not isinstance(entry, dict) or "role" not in entry


def schema_failure(document: dict, kind: str) -> SchemaValidationError | None:
    """Return the schema error for ``document``, or None when the document fits the schema of ``kind``.

    A schema that cannot be read is ``file_unreadable`` naming the schema path, never a pass.

    pre: isinstance(document, dict) and isinstance(kind, str)
    post: __return__ is None or isinstance(__return__, SchemaValidationError)
    raises: FleetError, ValueError
    """
    try:
        validate(document, load_schema(kind))
    except SchemaValidationError as error:
        return error
    return None


def _check_schema(document: dict, kind: str, path: Path) -> None:
    """Raise file_invalid when the document fails the generated schema."""
    failure = schema_failure(document, kind)
    if failure is not None:
        raise FleetError("file_invalid", "The file fails its schema.", subject=str(path)) from failure


def _old(path: Path) -> FleetError:
    """Return the old_format error for ``path``. The remedy names agent-fleet-migrate."""
    return FleetError("old_format", subject=str(path), remedies=[_migrate(path)])


def _migrate(path: Path) -> dict:
    """Return the remedy that names the migrate skill and its command."""
    return remedy(f"Convert the file with {MIGRATE}.", [MIGRATE, path.name])


def _unsupported(path: Path, supported: int, kind: str) -> FleetError:
    """Return unsupported_file, naming the supported schema and the file's kind."""
    message = f"The supported schema is {supported} and the file kind is {kind}."
    if not one_sentence(message):
        message = f"The supported schema is {supported}."
    return FleetError(
        "unsupported_file", message, subject=str(path),
        remedies=[remedy("Use a supported file.", ids={"schema": str(supported), "kind": kind})])
