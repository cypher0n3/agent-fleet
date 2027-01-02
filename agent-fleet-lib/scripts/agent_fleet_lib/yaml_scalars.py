"""Plain, quoted, and canonical scalars of the YAML subset.

Satisfies docs/specs/agent-fleet-lib.md (YAML Lite and Schema Lite, the YAML subset and round trip) and R-LIB-050.
Plain scalars resolve with the YAML 1.2 core schema, so a date stays a string. `quote` writes a string back so a
YAML 1.1 reader sees the same value, and `literal_ok` says when a multi-line string can be a literal block.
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
_INDICATORS = frozenset("-?:,[]{}#&*!|>'\"%@`")
_SHORT = {"\\": "\\\\", '"': '\\"', "\n": "\\n", "\t": "\\t", "\r": "\\r", "\b": "\\b", "\f": "\\f"}
_YAML11_BOOL = frozenset({
    "y", "Y", "yes", "Yes", "YES", "n", "N", "no", "No", "NO", "on", "On", "ON", "off", "Off", "OFF",
    "true", "True", "TRUE", "false", "False", "FALSE",
})
_YAML11_NULL = frozenset({"~", "null", "Null", "NULL"})
_YAML11_NUMBER = (
    re.compile(r"[-+]?0x[0-9a-fA-F_]+"),
    re.compile(r"[-+]?0o[0-7_]+"),
    re.compile(r"[-+]?(?:[0-9][0-9_]*)?(?:\.[0-9_]*)(?:[eE][-+]?[0-9]+)?"),
    re.compile(r"[-+]?[0-9][0-9_]*(?:[eE][-+]?[0-9]+)?"),
    re.compile(r"[-+]?\.inf", re.IGNORECASE),
    re.compile(r"[-+]?\.nan", re.IGNORECASE),
)
_DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")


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


def plain_ok(text: str) -> bool:
    """Return whether `text` is unambiguous as a plain scalar, including to a YAML 1.1 reader.

    pre: isinstance(text, str)
    post: isinstance(__return__, bool)
    """
    if _blocked_plain(text) or text in _YAML11_BOOL or text in _YAML11_NULL or _DATE.fullmatch(text):
        return False
    return not any(pattern.fullmatch(text) for pattern in _YAML11_NUMBER)


def quote(text: str) -> str:
    """Return `text` as one single or double quoted scalar.

    pre: isinstance(text, str)
    post: isinstance(__return__, str) and len(__return__) >= 2
    """
    if _needs_double(text):
        return '"' + "".join(_SHORT.get(char) or _unit(char) for char in text) + '"'
    return "'" + text.replace("'", "''") + "'"


def literal_ok(text: str) -> bool:
    """Return whether a literal block can hold `text` without losing edge whitespace or trailing breaks.

    pre: isinstance(text, str)
    post: isinstance(__return__, bool)
    """
    if "\n" not in text or text.startswith("\n") or text.endswith("\n\n"):
        return False
    body = text[:-1] if text.endswith("\n") else text
    if body[:1] in " \t" or body[-1:] in " \t":
        return False
    if any(line and not line.strip(" \t") for line in text.split("\n")):
        return False
    return not _needs_double(body.replace("\n", ""))


def number_text(value: float) -> str:
    """Return the canonical spelling of a float, with a dot so it cannot be read as an integer.

    pre: isinstance(value, float)
    post: isinstance(__return__, str) and __return__ != ""
    """
    if math.isnan(value):
        return ".nan"
    if math.isinf(value):
        return "-.inf" if value < 0 else ".inf"
    text = repr(value)
    if "e" in text and "." not in text.split("e", 1)[0]:
        number, exponent = text.split("e", 1)
        return f"{number}.0e{exponent}"
    return text


def _blocked_plain(text: str) -> bool:
    """Return whether `text` is empty, edged with space, or holds an indicator or a control character."""
    if not text or text[0] in " \t" or text[-1] in " \t" or text[0] in _INDICATORS:
        return True
    return ":" in text or "#" in text or _needs_double(text)


def _needs_double(text: str) -> bool:
    """Return whether `text` holds a character a single-quoted one-line scalar cannot keep."""
    return any(char in _SHORT or NONPRINTABLE.search(char) for char in text)


def _unit(char: str) -> str:
    """Return `char`, or a `\\u` escape when it is not printable."""
    if NONPRINTABLE.search(char):
        return f"\\u{ord(char):04X}"
    return char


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
