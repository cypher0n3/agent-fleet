"""Plain and double-quoted scalars of the YAML subset.

Satisfies docs/specs/agent-fleet-lib.md (YAML Lite and Schema Lite, the YAML subset) and R-LIB-050.
Plain scalars resolve with the YAML 1.2 core schema, so a date stays a string. The writer, which quotes a
value back, belongs to the round-trip unit.
"""

from __future__ import annotations

import math
import re

_INT10 = re.compile(r"[-+]?[0-9]+")
_INT8 = re.compile(r"0o[0-7]+")
_INT16 = re.compile(r"0x[0-9a-fA-F]+")
_FLOAT = re.compile(r"[-+]?(\.[0-9]+|[0-9]+(\.[0-9]*)?)([eE][-+]?[0-9]+)?")
_INF = re.compile(r"([-+]?)\.(inf|Inf|INF)")
_NAN = re.compile(r"\.(nan|NaN|NAN)")
_NULLS = frozenset({"null", "Null", "NULL", "~", ""})
_BOOLS = {"true": True, "True": True, "TRUE": True, "false": False, "False": False, "FALSE": False}
_ESCAPES = {
    "0": "\0", "a": "\a", "b": "\b", "t": "\t", "\t": "\t", "n": "\n", "v": "\v", "f": "\f", "r": "\r",
    "e": "\x1b", " ": " ", '"': '"', "/": "/", "\\": "\\", "N": "\x85", "_": "\xa0", "L": "\u2028", "P": "\u2029",
}
_HEX_WIDTH = {"x": 2, "u": 4, "U": 8}
_MISSING = object()
NONPRINTABLE = re.compile("[\x00-\x08\x0b-\x1f\x7f-\x9f\u2028\u2029\ufeff\ufffe\uffff]")


class ScalarError(ValueError):
    """A scalar the subset does not read."""


def resolve(text: str) -> object:
    """Return the value of a plain scalar under the YAML 1.2 core schema.

    pre: isinstance(text, str)
    post: __return__ is None or isinstance(__return__, (str, int, float))
    """
    if text in _NULLS:
        return None
    if text in _BOOLS:
        return _BOOLS[text]
    number = _number(text)
    return text if number is _MISSING else number


def unescape(body: str) -> str:
    """Return the text of a double-quoted scalar body, reading every YAML escape.

    pre: isinstance(body, str)
    post: isinstance(__return__, str)
    raises: ScalarError
    """
    out: list[str] = []
    index = 0
    while index < len(body):
        if body[index] != "\\":
            out.append(body[index])
            index += 1
            continue
        index = _escape(body, index, out)
    return "".join(out)


def _number(text: str) -> object:
    """Return the number `text` spells, or a sentinel when it is not a core-schema number."""
    if _INT10.fullmatch(text):
        return int(text)
    if _INT8.fullmatch(text):
        return int(text[2:], 8)
    if _INT16.fullmatch(text):
        return int(text[2:], 16)
    if _FLOAT.fullmatch(text):
        return float(text)
    infinity = _INF.fullmatch(text)
    if infinity:
        return -math.inf if infinity.group(1) == "-" else math.inf
    if _NAN.fullmatch(text):
        return math.nan
    return _MISSING


def _escape(body: str, index: int, out: list[str]) -> int:
    """Append the character escaped at `index` and return the index just past the escape."""
    code = body[index + 1:index + 2]
    width = _HEX_WIDTH.get(code, 0)
    digits = body[index + 2:index + 2 + width]
    if code in _ESCAPES:
        out.append(_ESCAPES[code])
        return index + 2
    if width and re.fullmatch(f"[0-9a-fA-F]{{{width}}}", digits) and int(digits, 16) <= 0x10FFFF:
        out.append(chr(int(digits, 16)))
        return index + 2 + width
    raise ScalarError(f"unsupported escape `\\{code}`")
