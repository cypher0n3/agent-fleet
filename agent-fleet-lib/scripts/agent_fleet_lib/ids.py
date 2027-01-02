"""Id counters, citations, and the file-envelope field rules that travel with them.

Satisfies R-LIB-013 (counters, absent fields, derived fields, NDJSON, typed references), R-LIB-014 (hex ids
and citations), and R-LIB-015 (`kind` is a file format, and herdr's program switch is the one exception).
Spec: docs/specs/agent-fleet-lib.md, File Envelope (Counters, and kind and type).
"""

from __future__ import annotations

import json
import re

from .closed_lists import KINDS, REF_TYPES
from .errors import FleetError

_THINGS = {
    "task": "T",
    "decision card": "D",
    "ruling": "U",
    "work-log entry": "W",
    "saved message": "M",
}
_LETTERS = frozenset(_THINGS.values())
_COUNTER = re.compile(r"^(?:[0-9a-f]{2})+\Z")
_ID = re.compile(r"^([TDUWM])-((?:[0-9a-f]{2})+)\Z")
_HERDR_PROGRAM_SWITCH = "--kind"


def _require_counter(value: object) -> str:
    """Return `value` when it is a lowercase hex counter in digit pairs."""
    if not isinstance(value, str) or _COUNTER.fullmatch(value) is None:
        raise ValueError("a counter is lowercase hex in digit pairs")
    return value


def _id_ok(item: str) -> bool:
    """Return whether `item` is a prefixed id whose counter is at least 01."""
    match = _ID.fullmatch(item)
    return match is not None and int(match.group(2), 16) > 0


def initial_counter() -> str:
    """Return the counter stored before the first id.

    pre: True
    post: __return__ == "00"
    """
    return "00"


def next_counter(last: object) -> str:
    """Return the next counter after `last`, widening by one digit pair when the width is full.

    After ``ff`` comes ``0100``. The result is lowercase hex, and its length is an even number of digits.

    pre: True
    post: isinstance(__return__, str) and len(__return__) % 2 == 0
    raises: ValueError
    """
    text = _require_counter(last)
    width = len(text)
    widened = f"{int(text, 16) + 1:x}"
    if len(widened) > width:
        width += 2
    return widened.zfill(width)


def format_id(letter: object, counter: object) -> str:
    """Return ``letter-counter``. The counter starts at 01 and is never 00.

    pre: True
    post: isinstance(__return__, str) and "-" in __return__
    raises: ValueError
    """
    if not isinstance(letter, str) or letter not in _LETTERS:
        raise ValueError("an id prefix is T, D, U, W, or M")
    text = _require_counter(counter)
    if not int(text, 16):
        raise ValueError("an id counter starts at 01")
    return f"{letter}-{text}"


def assign(thing: object, last: object) -> tuple[str, str]:
    """Return the next id for `thing` and the counter to store after it.

    `last` is the highest counter already assigned, ``00`` before the first id. The new counter is never
    lower than `last`.

    pre: True
    post: isinstance(__return__, tuple) and len(__return__) == 2
    raises: ValueError
    """
    if not isinstance(thing, str):
        raise ValueError("an id names its thing")
    letter = _THINGS.get(thing)
    if letter is None:
        raise ValueError("an id prefix is unknown")
    counter = next_counter(last)
    return format_id(letter, counter), counter


def stored_counter(current: object, proposed: object) -> str:
    """Return the counter to keep. A lower proposal is ignored, so a counter is never reduced.

    pre: True
    post: isinstance(__return__, str)
    raises: ValueError
    """
    held = _require_counter(current)
    offered = _require_counter(proposed)
    if int(offered, 16) < int(held, 16):
        return held
    return offered


def quoted_counter(counter: object) -> str:
    """Return the counter as a double-quoted YAML scalar, so a leading zero stays text.

    pre: True
    post: __return__.startswith('"') and __return__.endswith('"')
    raises: ValueError
    """
    return f'"{_require_counter(counter)}"'


def split_citation(citation: object) -> tuple[str, str]:
    """Split a citation at its last colon into the scope and the id.

    pre: True
    post: isinstance(__return__, tuple) and len(__return__) == 2
    raises: ValueError
    """
    if not isinstance(citation, str):
        raise ValueError("a citation splits at its last colon")
    scope, mark, item = citation.rpartition(":")
    if mark != ":" or not scope or not _id_ok(item):
        raise ValueError("a citation splits at its last colon")
    return scope, item


def omit_unset(record: object) -> dict:
    """Return `record` without fields that hold no value. Null is never stored.

    pre: True
    post: isinstance(__return__, dict) and all(value is not None for value in __return__.values())
    raises: ValueError
    """
    if not isinstance(record, dict):
        raise ValueError("a record is a mapping")
    return {key: value for key, value in record.items() if value is not None}


def drop_derived(record: object, names: object) -> dict:
    """Return `record` without the fields named in `names`. A derived field is not stored.

    pre: True
    post: isinstance(__return__, dict)
    raises: ValueError
    """
    if not isinstance(record, dict):
        raise ValueError("a record is a mapping")
    if not isinstance(names, frozenset) or any(not isinstance(name, str) for name in names):
        raise ValueError("derived fields are a set of names")
    stored = dict(record)
    for name in names:
        stored.pop(name, None)
    return stored


def typed_reference(ref_type: object, ref_id: object, tracker: object = None, url: object = None,
                    added: object = None) -> dict:
    """Return a typed reference ``{type, id}``, plus tracker and url when they have a value.

    `added` holds reference types the settings add to the built-in list. An unknown type is
    ``unknown_ref_type``. A missing tracker or url is left out.

    pre: True
    post: isinstance(__return__, dict) and "type" in __return__ and "id" in __return__
    raises: FleetError
    raises: ValueError
    """
    extra = frozenset() if added is None else added
    if not isinstance(extra, frozenset) or any(not isinstance(item, str) or not item for item in extra):
        raise ValueError("added reference types are a set of names")
    allowed = set(REF_TYPES) | set(extra)
    if not isinstance(ref_type, str) or ref_type not in allowed:
        subject = ref_type if isinstance(ref_type, str) and ref_type else None
        raise FleetError("unknown_ref_type", subject=subject)
    if not isinstance(ref_id, str) or not ref_id:
        raise ValueError("a reference has an id")
    record = {"type": ref_type, "id": ref_id}
    if tracker is not None:
        if not isinstance(tracker, str) or not tracker:
            raise ValueError("a reference tracker is text")
        record["tracker"] = tracker
    if url is not None:
        if not isinstance(url, str) or not url:
            raise ValueError("a reference url is text")
        record["url"] = url
    return record


_MAX_DEPTH = 64


def _has_text_keys(value: object) -> bool:
    """Return whether every mapping inside `value` has only text keys, nested at most `_MAX_DEPTH` deep."""
    pending = [(value, 0)]
    while pending:
        item, depth = pending.pop()
        if isinstance(item, (dict, list, tuple)) and depth > _MAX_DEPTH:
            return False
        if isinstance(item, dict):
            if any(not isinstance(key, str) for key in item):
                return False
            pending.extend((child, depth + 1) for child in item.values())
        elif isinstance(item, (list, tuple)):
            pending.extend((child, depth + 1) for child in item)
    return True


def ndjson(records: object) -> str:
    """Return one JSON object per line. An empty list is an empty file.

    pre: True
    post: isinstance(__return__, str)
    raises: ValueError
    """
    if not isinstance(records, list) or any(not isinstance(item, dict) for item in records):
        raise ValueError("ndjson is a list of records")
    if not _has_text_keys(records):
        raise ValueError("ndjson holds only JSON values with text keys, nested at most 64 deep")
    try:
        return "".join(json.dumps(item, ensure_ascii=False, allow_nan=False) + "\n" for item in records)
    except (TypeError, ValueError) as error:
        raise ValueError(f"ndjson holds only JSON values: {error}") from error


def category(value: object) -> dict:
    """Return a category record. The field is ``type``, never ``kind``.

    pre: True
    post: __return__ == {"type": value}
    raises: ValueError
    """
    if not isinstance(value, str) or not value:
        raise ValueError("a category has a type")
    return {"type": value}


def check_file_kind(value: object) -> str:
    """Return `value` when it is a file format from the closed list.

    pre: True
    post: __return__ in KINDS
    raises: ValueError
    """
    if not isinstance(value, str) or value not in KINDS:
        raise ValueError("kind names only a file format")
    return value


def herdr_program_switch() -> str:
    """Return the switch herdr uses for an agent program, the one ``kind`` that is not a file format.

    pre: True
    post: __return__ == "--kind"
    """
    return _HERDR_PROGRAM_SWITCH
