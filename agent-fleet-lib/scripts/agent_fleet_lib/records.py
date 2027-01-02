"""Records a command prints besides an error: results, notes, warnings, refusals, and service logs.

Satisfies R-LIB-021 (a field has one type; notes, outcomes, and refusals are records with codes) and R-LIB-022
(a reader does not take meaning from message wording; a service log line and a check report are records).
"""

from __future__ import annotations

from .closed_lists import NOTE_CODES, OUTCOMES, REPAIR_STEPS
from .errors import BY_CODE, CODE_NAME, one_sentence


def change(field: str, old: object, new: object) -> dict:
    """Return one changed field with its old value and its new value.

    pre: isinstance(field, str) and field != ""
    post: __return__ == {"field": field, "old": old, "new": new}
    """
    if not isinstance(field, str) or not field:
        raise ValueError("a change names its field")
    return {"field": field, "old": old, "new": new}


def _copy_changes(changes: object) -> list:
    """Return a copy of a change list, or raise ValueError when `changes` is not one."""
    if changes is None:
        return []
    if isinstance(changes, list) and all(isinstance(item, dict) for item in changes):
        return [dict(item) for item in changes]
    raise ValueError("changes is a list of records")


def result_record(outcome: str, record_type: str, item_id: object, path: str,
                  changes: list | None = None) -> dict:
    """Return the result record of a command that changes something.

    pre: isinstance(outcome, str) and isinstance(record_type, str) and record_type != ""
    post: __return__["outcome"] == outcome and __return__["type"] == record_type
    post: __return__["id"] == item_id and __return__["path"] == path
    raises: ValueError
    """
    if outcome not in OUTCOMES:
        raise ValueError(f"outcome {outcome!r} is not in the closed list")
    if not isinstance(record_type, str) or not record_type:
        raise ValueError("a result names its type")
    return {
        "outcome": outcome,
        "type": record_type,
        "id": item_id,
        "path": path,
        "changes": _copy_changes(changes),
    }


def note(code: str, switch: str | None = None, path: str | None = None, old: object = None,
         new: object = None, step: str | None = None) -> dict:
    """Return a note for a value the tool defaulted, repaired, or created.

    `path` is stored as `file`. `old` and `new` are stored as `from` and `to`, each only when it has a value.

    pre: isinstance(code, str)
    post: __return__["code"] == code
    post: step is None or __return__["step"] == step
    raises: ValueError
    """
    if code not in NOTE_CODES:
        raise ValueError(f"note {code!r} is not in the closed list")
    if step is not None and step not in REPAIR_STEPS:
        raise ValueError(f"step {step!r} is not in the closed list")
    record = {"code": code}
    if step is not None:
        record["step"] = step
    if switch is not None:
        record["switch"] = switch
    if path is not None:
        record["file"] = path
    if old is not None:
        record["from"] = old
    if new is not None:
        record["to"] = new
    return record


def warning(code: str, subject: str, message: str) -> dict:
    """Return a warning: a condition that does not fail the command.

    pre: isinstance(code, str) and isinstance(subject, str) and isinstance(message, str)
    post: set(__return__) == {"code", "subject", "message"}
    raises: ValueError
    """
    if not isinstance(code, str) or CODE_NAME.fullmatch(code) is None:
        raise ValueError(f"warning {code!r} is not a code")
    if not isinstance(subject, str) or not subject:
        raise ValueError("a warning names its subject")
    if not one_sentence(message):
        raise ValueError("a warning message must be one sentence")
    return {"code": code, "subject": subject, "message": message}


def missing_value(status: str = "unknown") -> dict:
    """Return a status record for a value that is absent, with no value field.

    pre: isinstance(status, str) and status != ""
    post: __return__ == {"status": status}
    post: "value" not in __return__
    """
    if not isinstance(status, str) or not status:
        raise ValueError("a missing value has a status")
    return {"status": status}


def _copy_command(remedy_record: dict) -> dict:
    """Return `remedy_record` with its command list copied, or raise ValueError when the command is not one."""
    copied = dict(remedy_record)
    if "command" not in copied:
        return copied
    command = copied["command"]
    if not isinstance(command, list) or not command or any(
            not isinstance(part, str) or not part for part in command):
        raise ValueError("a remedy command is a list of arguments")
    copied["command"] = list(command)
    return copied


def refusal(reason: str, remedy_record: object) -> dict:
    """Return a refusal: a closed reason code and the remedy in its own field.

    pre: isinstance(reason, str)
    post: set(__return__) == {"reason", "remedy"} and __return__["reason"] == reason
    raises: ValueError
    """
    if reason not in BY_CODE:
        raise ValueError(f"reason {reason!r} is not in the closed list")
    if not isinstance(remedy_record, dict):
        raise ValueError("a refusal remedy is its own record")
    label = remedy_record.get("label")
    if not isinstance(label, str) or not label:
        raise ValueError("a refusal remedy is its own record")
    return {"reason": reason, "remedy": _copy_command(remedy_record)}


def _without_message(value: object) -> object:
    """Return `value` with every `message` field removed."""
    if isinstance(value, dict):
        return {key: _without_message(item) for key, item in value.items() if key != "message"}
    if isinstance(value, list):
        return [_without_message(item) for item in value]
    return value


def same_aside_from_message(left: dict[str, str | int | None], right: dict[str, str | int | None]) -> bool:
    """Return whether two records are the same once message wording is ignored.

    pre: isinstance(left, dict) and isinstance(right, dict)
    post: isinstance(__return__, bool)
    post: not __return__ or set(left) - {"message"} == set(right) - {"message"}
    """
    if not isinstance(left, dict) or not isinstance(right, dict):
        raise ValueError("records are mappings")
    return _without_message(left) == _without_message(right)


RESERVED_LOG_FIELDS = frozenset({"component", "event", "message"})


def _one_line(text: str) -> bool:
    """Return whether `text` holds only printable characters and tabs.

    That leaves out every character `str.splitlines` splits on (\\r, \\u2028, and the rest) and the control
    characters YAML does not allow, so a quoted value stays on one valid line.
    """
    return all(char == "\t" or char.isprintable() for char in text)


def _flow_scalar(value: object) -> str:
    """Return one YAML flow scalar for a log field."""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, str):
        if not _one_line(value):
            raise ValueError("a log field holds one line")
        return "'" + value.replace("'", "''") + "'"
    raise ValueError(f"a log field holds a string, an integer, or a boolean, not {type(value).__name__}")


def _log_fields(fields: object) -> list[tuple[str, object]]:
    """Return the named log fields in order, or raise ValueError when they are not a mapping of names."""
    if fields is None:
        return []
    if not isinstance(fields, dict):
        raise ValueError("log fields are a mapping")
    pairs = []
    for key in sorted(fields):
        if not isinstance(key, str) or CODE_NAME.fullmatch(key) is None:
            raise ValueError(f"log field {key!r} is not a name")
        if key in RESERVED_LOG_FIELDS:
            raise ValueError(f"log field {key!r} is reserved")
        pairs.append((key, fields[key]))
    return pairs


def service_log_line(component: str, event: str, events: object, fields: dict | None = None,
                     message: str | None = None) -> str:
    """Return one service-log line: a YAML flow mapping with component, event, fields, and an optional message.

    `events` is the closed event list of the tool that is logging.

    pre: isinstance(component, str) and component != "" and isinstance(event, str)
    post: "\\n" not in __return__ and __return__.startswith("{") and __return__.endswith("}")
    raises: ValueError
    """
    if not isinstance(component, str) or not component or not _one_line(component):
        raise ValueError("component is one non-empty line")
    if not isinstance(events, (set, frozenset, list, tuple)) or event not in events:
        raise ValueError(f"event {event!r} is not in the closed list")
    body = [("component", component), ("event", event), *_log_fields(fields)]
    if message is not None:
        if not isinstance(message, str):
            raise ValueError("a log message is text")
        body.append(("message", message))
    return "{" + ", ".join(f"{key}: {_flow_scalar(value)}" for key, value in body) + "}"


def check_document(findings: object) -> dict:
    """Return a check report whose findings are records in the document.

    pre: isinstance(findings, list)
    post: list(__return__) == ["findings"] and isinstance(__return__["findings"], list)
    raises: ValueError
    """
    if not isinstance(findings, list) or any(not isinstance(item, dict) for item in findings):
        raise ValueError("findings are a list of records")
    return {"findings": [dict(item) for item in findings]}
