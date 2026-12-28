"""The output document of a command: the file and log first, then the command's own fields and the notes.

Satisfies R-OUT-001 (one YAML document), R-OUT-003 (a result record), R-OUT-007 (one type per field),
R-OUT-011 (notes are records in the document), R-FLEET-074 (every command names its log: `file` and `log`).
"""

from __future__ import annotations

from agent_fleet_lib import records

from .session import Session


def document(session: Session, **fields: object) -> dict:
    """Return the output mapping: `file`, `log`, the fields, and `notes` when any note was made."""
    shown: dict = {"file": str(session.path), "log": session.log_id, **fields}
    if session.notes:
        shown["notes"] = session.notes
    return shown


def result(session: Session, outcome: str, letter: str, changes: list[dict] | None = None) -> dict:
    """Return the `result` record of a change to one card."""
    return records.result_record(outcome, "card", letter, str(session.path), changes)
