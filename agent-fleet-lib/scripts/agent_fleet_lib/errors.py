"""Error records: a closed code, one sentence, and remedies as argument lists.

Satisfies R-LIB-021 (errors and remedies are records with codes, and a command to run is an argument list).
The closed list is assets/error-codes.yaml. Each code carries a default message, an exit status from the shared
exit table, and whether a corrected call can succeed.
"""

from __future__ import annotations

import re

from .assets import load_asset
from .exit_codes import CODES

FIELDS = ("code", "message", "exit", "retryable")
CODE_NAME = re.compile(r"[a-z][a-z0-9_]*\Z")
EXIT_STATUSES = frozenset(CODES.values())
# Exit status and retryable flag the specification pins for these codes.
PINNED = {
    "session_pending": (10, True),
    "needs_trust": (14, True),
    "agent_not_ready": (14, True),
    "exit_not_confirmed": (14, True),
    "no_input_frame": (10, True),
    "lib_missing": (13, False),
    "skill_missing": (13, False),
    "tool_failed": (1, False),
    "identity_invalid": (2, True),
    "unknown_switch": (2, True),
    "usage": (2, True),
    "field_conflict": (10, True),
    "template_unconfirmed": (10, True),
    "old_format": (11, False),
    "lock_timeout": (12, True),
    "budget_refused": (15, True),
    "file_invalid": (16, False),
    "registry_unreadable": (16, False),
    "config_fatal": (16, False),
    "force_required": (17, False),
    "unsupported_file": (16, False),
    "interrupted": (130, True),
    "terminated": (143, True),
}


def one_sentence(text: object) -> bool:
    """Return whether `text` is one sentence: no line break, and a single final period.

    pre: True
    post: isinstance(__return__, bool)
    """
    if not isinstance(text, str) or "\n" in text:
        return False
    if not text.endswith(".") or text.count(".") != 1:
        return False
    return "?" not in text and "!" not in text


def _known_exit(exit_code: object) -> bool:
    """Return whether `exit_code` is one status in the shared exit table."""
    if isinstance(exit_code, bool) or not isinstance(exit_code, int):
        return False
    return exit_code in EXIT_STATUSES


def _check_row(row: object, found: dict[str, dict]) -> None:
    """Reject a row whose fields, code, message, exit, or retryable flag break the closed list."""
    if not isinstance(row, dict) or set(row) != set(FIELDS):
        raise ValueError(f"a row holds {', '.join(FIELDS)}")
    code = row["code"]
    if not isinstance(code, str) or CODE_NAME.fullmatch(code) is None or code in found:
        raise ValueError(f"error code {code!r} is not a new closed-list code")
    if not one_sentence(row["message"]):
        raise ValueError(f"{code}: message must be one sentence")
    if not _known_exit(row["exit"]):
        raise ValueError(f"{code}: {row['exit']!r} is not an exit code")
    if not isinstance(row["retryable"], bool):
        raise ValueError(f"{code}: retryable must be true or false")
    found[code] = dict(row)


def _check_pinned(found: dict[str, dict]) -> None:
    """Reject a table that drops a pinned code or gives it another exit or retryable flag."""
    for code, (exit_code, retryable) in PINNED.items():
        row = found.get(code)
        if row is None or row["exit"] != exit_code or row["retryable"] != retryable:
            raise ValueError(f"{code} must exit {exit_code} and be retryable {retryable}")


def validate(table: object) -> dict[str, dict]:
    """Check an error-code table and return each row by its code.

    pre: isinstance(table, dict)
    post: isinstance(__return__, dict)
    """
    if not isinstance(table, dict) or not isinstance(table.get("codes"), list):
        raise ValueError("the table needs a codes list")
    found: dict[str, dict] = {}
    for row in table["codes"]:
        _check_row(row, found)
    _check_pinned(found)
    return found


def _reason(exit_code: int) -> str:
    """Return the exit-table name of one status."""
    return next(name for name, code in CODES.items() if code == exit_code)


def _copy_remedy(item: object) -> dict:
    """Return a remedy record copied from `item`, or raise ValueError when it is not one."""
    if not isinstance(item, dict):
        raise ValueError("a remedy needs a label")
    label = item.get("label")
    if not isinstance(label, str) or not label:
        raise ValueError("a remedy needs a label")
    copied = {"label": label}
    if "command" in item:
        command = item["command"]
        if not isinstance(command, list) or not command or any(
                not isinstance(part, str) or not part for part in command):
            raise ValueError("a remedy command is a list of arguments")
        copied["command"] = list(command)
    for key, value in item.items():
        if key in {"label", "command"}:
            continue
        if not isinstance(key, str) or CODE_NAME.fullmatch(key) is None:
            raise ValueError(f"remedy id {key!r} is not a field of its own")
        copied[key] = value
    return copied


def remedy(label: str, command: list | None = None, ids: dict | None = None) -> dict:
    """Return one remedy: a label, the command as a list of arguments when there is one, and any ids.

    pre: isinstance(label, str) and label != ""
    pre: command is None or isinstance(command, list)
    pre: ids is None or isinstance(ids, dict)
    post: __return__["label"] == label
    post: command is None or __return__["command"] == list(command)
    """
    item: dict = {"label": label}
    if command is not None:
        item["command"] = command
    if ids is not None:
        if not isinstance(ids, dict):
            raise ValueError("remedy ids are a mapping")
        for key in ids:
            if not isinstance(key, str) or CODE_NAME.fullmatch(key) is None or key in item:
                raise ValueError(f"remedy id {key!r} is not a field of its own")
        item.update(ids)
    return _copy_remedy(item)


class FleetError(Exception):
    """A command failure that carries its error record and the exit status of its code."""

    def __init__(self, code: str, message: str | None = None, subject: object = None,
                 remedies: list | None = None, candidates: list | None = None) -> None:
        if code not in BY_CODE:
            raise ValueError(f"error code {code!r} is not in the closed list")
        text = BY_CODE[code]["message"] if message is None else message
        if not one_sentence(text):
            raise ValueError(f"message must be one sentence: {text!r}")
        super().__init__(text)
        self.code = code
        self.message = text
        self.subject = subject
        if remedies is None:
            self.remedies: list[dict] = []
        elif isinstance(remedies, list):
            self.remedies = [_copy_remedy(item) for item in remedies]
        else:
            raise ValueError("remedies is a list of remedy records")
        if candidates is not None and not isinstance(candidates, list):
            raise ValueError("candidates is a list")
        self.candidates = None if candidates is None else list(candidates)

    @property
    def reason(self) -> str:
        """Return the exit reason name of this error.

        pre: self.code in BY_CODE
        post: CODES[__return__] == self.exit_code
        """
        return _reason(self.exit_code)

    @property
    def exit_code(self) -> int:
        """Return the exit status of this error's code.

        pre: self.code in BY_CODE
        post: __return__ == BY_CODE[self.code]["exit"]
        """
        return BY_CODE[self.code]["exit"]

    @property
    def retryable(self) -> bool:
        """Return whether a corrected or later call can succeed.

        pre: self.code in BY_CODE
        post: __return__ == BY_CODE[self.code]["retryable"]
        """
        return BY_CODE[self.code]["retryable"]

    def record(self) -> dict:
        """Return the error record, omitting subject, candidates, and remedies when they do not apply.

        pre: self.code in BY_CODE
        post: __return__["code"] == self.code and __return__["message"] == self.message
        post: __return__["retryable"] == self.retryable
        """
        result = {"code": self.code, "message": self.message, "retryable": self.retryable}
        if self.subject is not None:
            result["subject"] = self.subject
        if self.candidates is not None:
            result["candidates"] = list(self.candidates)
        if self.remedies:
            result["remedies"] = [_copy_remedy(item) for item in self.remedies]
        return result


class UsageError(FleetError):
    """The command line was wrong: code `usage`, exit status 2."""

    def __init__(self, message: str | None = None, subject: object = None,
                 remedies: list | None = None) -> None:
        super().__init__("usage", message, subject, remedies)


TABLE = load_asset("error-codes.yaml")
BY_CODE = validate(TABLE)
