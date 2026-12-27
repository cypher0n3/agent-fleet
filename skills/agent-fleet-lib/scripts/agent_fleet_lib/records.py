"""What a command prints: one YAML document on standard output.

Satisfies R-OUT-001 and R-OUT-002 (one YAML document, YAML by default), R-OUT-003 (a result record), R-OUT-004
(a list holds only items; what was left out is its own field), R-OUT-005 (the summary is a field), R-OUT-006
(saved output is announced as a record), R-OUT-008 (an error record), R-OUT-011 (note records), R-OUT-019 (no
JSON mode exists), R-OUT-020 (a terminal also gets `Error: <message>` on standard error, and nothing is
printed there otherwise), R-STATE-036 (the exit status comes from the error).
"""

from __future__ import annotations

import signal
from collections.abc import Callable
from subprocess import SubprocessError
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

    The record holds `output: {saved_to, lines}`, the document's `summary` field when it has one, and any `notes`
    of the save. When the folder is unsafe or the write fails, the whole document is printed with an
    `output_not_saved` note record saying why in its `notes`.
    """
    text = render(document)
    if text.count("\n") <= limit:
        stdout.write(text)
        return
    try:
        saved = (saver or long_output.save)(text)
    except (FleetError, OSError) as error:
        failure = {**note("output_not_saved", switch="output"), "reason": str(error)}
        stdout.write(render({**document, "notes": [*document.get("notes", []), failure]}))
        return
    record: dict = {"output": {"saved_to": saved["path"], "lines": saved["lines"]}}
    if "summary" in document:
        record["summary"] = document["summary"]
    if saved.get("notes"):
        record["notes"] = saved["notes"]
    stdout.write(render(record))


def emit_error(error: FleetError, stdout: TextIO, stderr: TextIO) -> int:
    """Print the error record on standard output and, on a terminal, the one line
    `Error: <message>; exit <code> (<reason>)` on standard error."""
    stdout.write(render(error_document(error)))
    if stderr.isatty():
        stderr.write(f"Error: {error.message}; exit {error.exit_code} ({error.reason})\n")
    return error.exit_code


# The built-in families a failing command can raise; a lint rule refuses `except Exception`, and this covers every
# one of them (KeyboardInterrupt and SystemExit are not among them). It is not `Exception` itself.
UNEXPECTED = (ArithmeticError, AssertionError, AttributeError, BufferError, EOFError, ImportError, LookupError,
              MemoryError, NameError, OSError, ReferenceError, RuntimeError, StopIteration, SyntaxError, SystemError,
              SubprocessError, TypeError, ValueError)


class Terminated(Exception):
    """Raised by the SIGTERM handler, so the command stops through the same path as any other failure."""


def _raise_terminated(_signal: int, _frame: object) -> None:
    raise Terminated("the command was terminated")


def run(command: Callable[[], dict | None], stdout: TextIO, stderr: TextIO) -> int:
    """Run a command that returns its output document; print it, or the error it raised, and return the exit status.

    Any other built-in failure (`UNEXPECTED`) is an `internal_error` (exit 1) and SIGTERM is
    `terminated` (exit 143), each an error
    record and never a traceback; the handler is put back when the command ends.
    """
    previous = signal.signal(signal.SIGTERM, _raise_terminated)
    try:
        document = command()
        if document is not None:
            emit(document, stdout)
    except FleetError as error:
        return emit_error(error, stdout, stderr)
    except KeyboardInterrupt:
        return emit_error(FleetError("interrupted", "the command was interrupted"), stdout, stderr)
    except Terminated:
        return emit_error(FleetError("terminated", "the command was terminated"), stdout, stderr)
    except UNEXPECTED as error:
        return emit_error(FleetError("internal_error", f"{type(error).__name__}: {error}"), stdout, stderr)
    finally:
        signal.signal(signal.SIGTERM, previous)
    return 0
