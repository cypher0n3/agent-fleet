"""The one error type of the suite.

Satisfies R-OUT-008 (an error record: closed code, message, subject, candidates, remedies), R-OUT-009 and
R-OUT-010 (a remedy is a record apart from the reason; a command is a list of arguments), R-STATE-036 (the
exit status comes from the shared table: the code's own entry, else 1).
"""

from __future__ import annotations

from .closed_lists import ERROR_CODES
from .exit_codes import CODES


def remedy(label: str, command: list[str] | None = None, **fields: object) -> dict:
    """Return one remedy record: a label, the command as its arguments when there is one, and its own id fields."""
    record: dict = {"label": label}
    if command is not None:
        record["command"] = [str(part) for part in command]
    record.update(fields)
    return record


class FleetError(Exception):
    """A command failure that carries its error record and its exit status."""

    def __init__(self, code: str, message: str, subject: object = None, remedies: list[dict] | None = None,
                 candidates: list | None = None, exit_code: int | None = None, **details: object) -> None:
        if code not in ERROR_CODES:
            raise ValueError(f"error code {code!r} is not in the closed list")
        super().__init__(message)
        self.code = code
        self.message = message
        self.subject = subject
        self.remedies = list(remedies or [])
        self.candidates = candidates
        self.exit_code = CODES.get(code, 1) if exit_code is None else exit_code
        self.details = details

    def record(self) -> dict:
        """Return the error record: code, message, subject, candidates, remedies, then any detail fields."""
        result: dict = {"code": self.code, "message": self.message}
        if self.subject is not None:
            result["subject"] = self.subject
        if self.candidates is not None:
            result["candidates"] = self.candidates
        result["remedies"] = self.remedies
        result.update(self.details)
        return result


class UsageError(FleetError):
    """The command line was wrong; exit status 2."""

    def __init__(self, message: str, subject: object = None, remedies: list[dict] | None = None) -> None:
        super().__init__("usage", message, subject, remedies)
