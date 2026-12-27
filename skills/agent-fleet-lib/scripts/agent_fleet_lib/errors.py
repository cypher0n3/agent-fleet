"""The one error type of the suite.

Satisfies R-OUT-008 (an error record: closed code, message, subject, candidates, remedies), R-OUT-009 and
R-OUT-010 (a remedy is a record apart from the reason; a command is a list of arguments), R-STATE-036 (the
exit status is that of the code's exit reason in the one shared table), OQ-05 (the record says whether a
corrected call can succeed).
"""

from __future__ import annotations

from .closed_lists import ERROR_CODES, ERROR_TABLE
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
                 candidates: list | None = None, **details: object) -> None:
        if code not in ERROR_CODES:
            raise ValueError(f"error code {code!r} is not in the closed list")
        super().__init__(message)
        self.code = code
        self.message = message
        self.subject = subject
        self.remedies = list(remedies or [])
        self.candidates = candidates
        self.details = details

    @property
    def reason(self) -> str:
        """The exit reason of the error code."""
        return ERROR_TABLE[self.code]["exit"]

    @property
    def exit_code(self) -> int:
        """The exit status: the code of the exit reason in the shared table."""
        return CODES[self.reason]

    @property
    def retryable(self) -> bool:
        """Whether a corrected call can succeed."""
        return ERROR_TABLE[self.code]["retryable"]

    def record(self) -> dict:
        """Return the error record: code, retryable, message, subject, candidates, remedies, then detail fields."""
        result: dict = {"code": self.code, "retryable": self.retryable, "message": self.message}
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
