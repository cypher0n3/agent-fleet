"""What a command prints: one YAML document on standard output.

Satisfies R-OUT-001 and R-OUT-002 (one YAML document, YAML by default), R-OUT-003 (a result record), R-OUT-004
(a list holds only items; what was left out is its own field), R-OUT-005 (the summary is a field), R-OUT-006
(saved output is announced as a record), R-OUT-008 (an error record), R-OUT-011 (note records), R-OUT-019 (no
JSON mode exists), R-OUT-020 (a terminal also gets `Error: <message>` on standard error, and nothing is
printed there otherwise), R-STATE-036 (the exit status comes from the error).
"""

from __future__ import annotations

from collections.abc import Callable
from typing import TextIO

from . import long_output, yaml_subset
from .closed_lists import NOTE_CODES, OUTCOMES, REPAIR_STEPS
from .errors import FleetError


def change(field: str, old: object, new: object) -> dict:
    """Return one changed field with its old and new value."""
    return {"field": field, "old": old, "new": new}


def result_record(outcome: str, kind: str, item_id: object, path: str, changes: list[dict] | None = None) -> dict:
    """Return the `result` record of a command that changes something (R-OUT-003)."""
    if outcome not in OUTCOMES:
        raise ValueError(f"outcome {outcome!r} is not in the closed list")
    return {"outcome": outcome, "kind": kind, "id": item_id, "path": path, "changes": list(changes or [])}


def note(code: str, switch: str | None = None, file: str | None = None, old: object = None, new: object = None,
         step: str | None = None) -> dict:
    """Return a note: a code, the switch or file it concerns, `from` and `to` when a value changed, and for a
    repair the step token that made it (R-OUT-011)."""
    if code not in NOTE_CODES or step is not None and step not in REPAIR_STEPS:
        raise ValueError(f"note {code!r} or step {step!r} is not in the closed list")
    record: dict = {"code": code}
    if step is not None:
        record["step"] = step
    if switch is not None:
        record["switch"] = switch
    if file is not None:
        record["file"] = file
    if old is not None or new is not None:
        record["from"], record["to"] = old, new
    return record


def capped(items: list, limit: int, rerun: list[str]) -> dict:
    """Return `items` capped at `limit` and `truncated: {shown, total, rerun}` for the rest (R-OUT-004)."""
    shown = items[:limit]
    result: dict = {"items": shown}
    if len(items) > len(shown):
        result["truncated"] = {"shown": len(shown), "total": len(items), "rerun": list(rerun)}
    return result


def error_document(error: FleetError) -> dict:
    """Return the document a failed command prints: one `error` record."""
    return {"error": error.record()}


def render(document: dict) -> str:
    """Return the YAML text of one output document."""
    return yaml_subset.dumps(document)


def emit(document: dict, stdout: TextIO, *, limit: int = long_output.LINE_LIMIT,
         saver: Callable[[str], dict] | None = None) -> None:
    """Print document, or save it and print the saved-output record when it runs over `limit` lines (R-OUT-006).

    The record holds `output: {saved_to, lines}` and the document's `summary` field when it has one.
    """
    text = render(document)
    if text.count("\n") <= limit:
        stdout.write(text)
        return
    saved = (saver or long_output.save)(text)
    record: dict = {"output": {"saved_to": saved["path"], "lines": saved["lines"]}}
    if "summary" in document:
        record["summary"] = document["summary"]
    stdout.write(render(record))


def emit_error(error: FleetError, stdout: TextIO, stderr: TextIO) -> int:
    """Print the error record on standard output and, on a terminal, the one line
    `Error: <message>; exit <code> (<reason>)` on standard error."""
    stdout.write(render(error_document(error)))
    if stderr.isatty():
        stderr.write(f"Error: {error.message}; exit {error.exit_code} ({error.reason})\n")
    return error.exit_code


def run(command: Callable[[], dict | None], stdout: TextIO, stderr: TextIO) -> int:
    """Run a command that returns its output document; print it, or the error it raised, and return the exit status."""
    try:
        document = command()
    except FleetError as error:
        return emit_error(error, stdout, stderr)
    except KeyboardInterrupt:
        return emit_error(FleetError("interrupted", "the command was interrupted"), stdout, stderr)
    if document is not None:
        emit(document, stdout)
    return 0
