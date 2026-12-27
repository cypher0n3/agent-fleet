"""NDJSON for short records that only agents read: one JSON object per line.

Satisfies R-FMT-027 (agent-only short data is NDJSON), R-FMT-025 (the first line is the header record
`{"schema": N, "kind": K}`), R-OUT-019 (this is storage only; no tool prints JSON as its result).
"""

from __future__ import annotations

import json

from .errors import FleetError


def dumps_line(record: dict) -> str:
    """Return record as one line of JSON without a newline inside."""
    return json.dumps(record, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def loads(text: str, subject: str) -> list[dict]:
    """Return the objects in text, one per non-empty line; a bad line raises `ndjson_invalid` naming its number."""
    records = []
    for number, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            continue
        try:
            record = json.loads(line)
        except ValueError as error:
            raise FleetError("ndjson_invalid", f"{subject} line {number} is not JSON", subject=subject,
                             line=number) from error
        if not isinstance(record, dict):
            raise FleetError("ndjson_invalid", f"{subject} line {number} is not a JSON object", subject=subject,
                             line=number)
        records.append(record)
    return records
