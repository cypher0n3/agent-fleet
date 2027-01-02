"""Error records: a closed code, one sentence, and remedies as argument lists.

Satisfies R-LIB-021 (errors and remedies are records with codes, and a command to run is an argument list).
The closed list is assets/error-codes.yaml. Each code carries a default message, an exit status from the shared
exit table, and whether a corrected call can succeed.
"""

from __future__ import annotations

import re

from .assets import load_asset
from .exit_codes import CODES, TABLE as EXIT_TABLE

FIELDS = ("code", "message", "exit", "retryable")
CODE_NAME = re.compile(r"[a-z][a-z0-9_]*\Z")
EXIT_STATUSES = frozenset(CODES.values())
# Members the Output section names, and the classes the exit-code section names as permanent (OQ-05).
MEMBERS = ("session_pending", "needs_trust", "agent_not_ready", "exit_not_confirmed", "no_input_frame")
PERMANENT = ("old_format", "unsupported_file", "file_invalid", "registry_unreadable", "config_fatal",
             "force_required")
SENTENCE_END = re.compile(r"[.\s]\.|\.\s")
# Exit status (and retryable flag, when the line states one) that a specification line gives for a code the
# exit table does not name: the table's own text covers the rest.
STATED = {
    "needs_trust": (14, None),
    "allocation_refused": (14, None),
    "unknown_switch": (2, True),
    "header_lookalike": (2, True),
    "shell_not_supported": (2, True),
    "shell_not_one_line": (2, True),
    "readback_mismatch": (10, True),
    "readback_failed": (10, True),
    "caller_unnamed": (2, None),
    "unsupported_file": (1, None),
    "card_missing": (1, None),
    "write_failed": (1, None),
    "repair_failed": (1, None),
    "no_work_root": (1, None),
    "invalid_work_root": (1, None),
    "invalid_branch": (1, None),
    "message_not_found": (1, None),
}


def one_sentence(text: object) -> bool:
    """Return whether `text` is one sentence: one line, a final period, and no other sentence end.

    A period inside a word (a file name, a decimal) is not a sentence end; a period followed by a space or
    another period is.

    pre: True
    post: isinstance(__return__, bool)
    """
    if not isinstance(text, str) or len(text.splitlines()) != 1 or text.splitlines()[0] != text:
        return False
    if not text.endswith(".") or len(text) < 2 or SENTENCE_END.search(text) is not None:
        return False
    return "?" not in text and "!" not in text


def _table_exits() -> dict[str, int]:
    """Return each error code the exit table names, by its row's status.

    A code is named by a row when it is the row's name or appears in the row's meaning.
    """
    named: dict[str, int] = {}
    for row in EXIT_TABLE["codes"]:
        for word in re.findall(r"[a-z][a-z0-9_]*", f"{row['name']} {row['meaning']}"):
            named.setdefault(word, row["code"])
    return named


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


def _check_exits(found: dict[str, dict]) -> None:
    """Reject a row whose exit differs from the exit table's or from a status a specification line states."""
    named = _table_exits()
    for code, row in found.items():
        expected = named.get(code)
        if code in STATED:
            expected = STATED[code][0]
            retryable = STATED[code][1]
            if retryable is not None and row["retryable"] != retryable:
                raise ValueError(f"{code} must be retryable {retryable}")
        if expected is not None and row["exit"] != expected:
            raise ValueError(f"{code} must exit {expected}")
    for code in PERMANENT:
        if code in found and found[code]["retryable"]:
            raise ValueError(f"{code} is a permanent error")
    missing = [code for code in (*MEMBERS, *STATED, *PERMANENT) if code not in found]
    if missing:
        raise ValueError(f"the table lacks {', '.join(missing)}")


def validate(table: object) -> dict[str, dict]:
    """Check an error-code table and return each row by its code.

    pre: isinstance(table, dict)
    post: isinstance(__return__, dict)
    raises: ValueError
    """
    if not isinstance(table, dict) or not isinstance(table.get("codes"), list):
        raise ValueError("the table needs a codes list")
    found: dict[str, dict] = {}
    for row in table["codes"]:
        _check_row(row, found)
    _check_exits(found)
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


def remedy(label: str, command: list[str] | None = None, ids: dict[str, str] | None = None) -> dict:
    """Return one remedy: a label, the command as a list of arguments when there is one, and any ids.

    pre: isinstance(label, str) and label != ""
    pre: command is None or isinstance(command, list)
    pre: ids is None or isinstance(ids, dict)
    post: __return__["label"] == label
    post: command is None or __return__["command"] == list(command)
    raises: ValueError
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


def _restore(cls: type, state: dict, args: tuple) -> Exception:
    """Return an error of ``cls`` with ``state`` and ``args``, without running its constructor."""
    error = cls.__new__(cls)
    error.__dict__.update(state)
    error.args = args
    return error


class FleetError(Exception):
    """A command failure that carries its error record and the exit status of its code."""

    def __init__(self, code: str, message: str | None = None, subject: str | None = None,
                 remedies: list[dict[str, str | list[str]]] | None = None, candidates: list[str] | None = None) -> None:
        if code not in BY_CODE:
            raise ValueError(f"error code {code!r} is not in the closed list")
        text = BY_CODE[code]["message"] if message is None else message
        if not one_sentence(text):
            raise ValueError(f"message must be one sentence: {text!r}")
        # Named, not `super()`: CrossHair binds a zero-argument `super()` call here to a subclass constructor.
        Exception.__init__(self, text)
        self.code = code
        self.message = text
        if subject is not None and (not isinstance(subject, str) or not subject):
            raise ValueError("a subject is a non-empty string")
        self.subject = subject
        if remedies is None:
            self.remedies: list[dict] = []
        elif isinstance(remedies, list):
            self.remedies = [_copy_remedy(item) for item in remedies]
        else:
            raise ValueError("remedies is a list of remedy records")
        if candidates is not None and (not isinstance(candidates, list) or any(
                not isinstance(item, str) or not item for item in candidates)):
            raise ValueError("candidates is a list of non-empty strings")
        self.candidates = None if candidates is None else list(candidates)

    def __reduce__(self) -> tuple:
        """Return the copy and pickle recipe; the constructor takes a code that ``args`` does not hold."""
        return _restore, (type(self), dict(self.__dict__), self.args)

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

        A refusal that carries its own status overrides this; the table tie holds for every other error.

        pre: self.code in BY_CODE
        post: type(self).exit_code is not FleetError.exit_code or __return__ == BY_CODE[self.code]["exit"]
        """
        return BY_CODE[self.code]["exit"]

    @property
    def retryable(self) -> bool:
        """Return whether a corrected or later call can succeed.

        A refusal that carries its own status overrides this; the table tie holds for every other error.

        pre: self.code in BY_CODE
        post: type(self).retryable is not FleetError.retryable or __return__ == BY_CODE[self.code]["retryable"]
        """
        return BY_CODE[self.code]["retryable"]

    def record(self) -> dict:
        """Return the error record, omitting subject, candidates, and remedies when they do not apply.

        pre: self.code in BY_CODE
        post: __return__["code"] == self.code and __return__["message"] == self.message
        post: __return__["retryable"] == self.retryable
        """
        result = {"code": self.code, "message": self.message}
        if self.subject is not None:
            result["subject"] = self.subject
        if self.candidates is not None:
            result["candidates"] = list(self.candidates)
        if self.remedies:
            result["remedies"] = [_copy_remedy(item) for item in self.remedies]
        result["retryable"] = self.retryable
        return result


class UsageError(FleetError):
    """The command line was wrong: code `usage`, exit status 2."""

    def __init__(self, message: str | None = None, subject: str | None = None,
                 remedies: list[dict[str, str | list[str]]] | None = None) -> None:
        super().__init__("usage", message, subject, remedies)


TABLE = load_asset("error-codes.yaml")
BY_CODE = validate(TABLE)
