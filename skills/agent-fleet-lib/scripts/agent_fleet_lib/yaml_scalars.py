"""Scalars of the YAML subset: how plain text resolves, how double-quoted text is read, and how a string is written.

Satisfies yaml-lite.md (Scalars, Canonical Scalars), R-FMT-014 (instants stay strings), R-OUT-001 (one document
that standard YAML parsers also read). Plain scalars resolve with the YAML 1.2 core schema; the writer also
quotes what a YAML 1.1 reader would take for something else, so either kind of reader gets the same value.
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
_YAML11 = re.compile(
    r"^([-+]?(\d|\.\d)[\d_.:,eE+-]*|0[xob][0-9a-fA-F_]+|\d{4}-\d{1,2}-\d{1,2}.*|y|n|yes|no|on|off|<<|=)$",
    re.IGNORECASE)
_INDICATORS = frozenset("-?:,[]{}#&*!|>'\"%@`")
NONPRINTABLE = re.compile("[\x00-\x08\x0b-\x1f\x7f-\x9f\u2028\u2029\ufeff\ufffe\uffff\ud800-\udfff]")
_ESCAPES = {"0": "\0", "a": "\a", "b": "\b", "t": "\t", "\t": "\t", "n": "\n", "v": "\v", "f": "\f", "r": "\r",
            "e": "\x1b", " ": " ", '"': '"', "/": "/", "\\": "\\", "N": "\x85", "_": "\xa0", "L": "\u2028",
            "P": "\u2029"}
_HEX_WIDTH = {"x": 2, "u": 4, "U": 8}
_WRITE_ESCAPES = {"\\": "\\\\", '"': '\\"', "\n": "\\n", "\t": "\\t", "\r": "\\r", "\b": "\\b", "\f": "\\f"}


class ScalarError(ValueError):
    """A scalar the subset does not read."""


def resolve(text: str) -> object:
    """Return the value of a plain scalar under the YAML 1.2 core schema; anything else is the string itself."""
    if text in _NULLS:
        return None
    if text in _BOOLS:
        return _BOOLS[text]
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
    return math.nan if _NAN.fullmatch(text) else text


def unescape(body: str) -> str:
    """Return the text of a double-quoted scalar's body, reading every YAML escape."""
    out: list[str] = []
    index = 0
    while index < len(body):
        char = body[index]
        if char != "\\":
            out.append(char)
            index += 1
            continue
        code = body[index + 1:index + 2]
        width = _HEX_WIDTH.get(code, 0)
        digits = body[index + 2:index + 2 + width]
        if code in _ESCAPES:
            out.append(_ESCAPES[code])
            index += 2
        elif width and re.fullmatch(f"[0-9a-fA-F]{{{width}}}", digits) and int(digits, 16) <= 0x10FFFF:
            out.append(chr(int(digits, 16)))
            index += 2 + width
        else:
            raise ScalarError(f"unsupported escape `\\{code}`")
    return "".join(out)


def plain_ok(text: str) -> bool:
    """Return whether text can be written without quotes and be read back as the same string by any reader."""
    return not (
        not text
        or text != text.strip()
        or "\n" in text
        or "\t" in text
        or text[0] in _INDICATORS
        or ": " in text
        or " #" in text
        or text.endswith(":")
        or NONPRINTABLE.search(text)
        or not isinstance(resolve(text), str)
        or _YAML11.match(text)
    )


def double_quote(text: str) -> str:
    """Return text in double quotes, escaping control, C1, DEL, U+2028, U+2029 and the like as `\\uXXXX`."""
    out = []
    for char in text:
        if char in _WRITE_ESCAPES:
            out.append(_WRITE_ESCAPES[char])
        elif NONPRINTABLE.match(char):
            out.append(f"\\u{ord(char):04X}")
        else:
            out.append(char)
    return '"' + "".join(out) + '"'


def quote(text: str) -> str:
    """Return a one-line string as plain, else single-quoted, else (control characters) double-quoted."""
    if plain_ok(text):
        return text
    if "\n" in text or "\r" in text or NONPRINTABLE.search(text):
        return double_quote(text)
    return "'" + text.replace("'", "''") + "'"


def literal_ok(text: str) -> bool:
    """Return whether a multi-line string can be a literal block scalar and read back exactly."""
    body = text[:-1] if text.endswith("\n") else text
    lines = body.split("\n")
    return (
        len(lines) > 1
        and not text.endswith("\n\n")
        and not text.startswith((" ", "\t", "\n"))
        and all(line == line.rstrip() for line in lines)
        and not NONPRINTABLE.search(text)
        and "\r" not in text
    )


def number_text(value: float) -> str:
    """Return a float in the form that reads back as the same float."""
    if math.isnan(value):
        return ".nan"
    if math.isinf(value):
        return ".inf" if value > 0 else "-.inf"
    text = repr(value)
    if "e" in text and "." not in text:  # YAML 1.1 readers need a dot in an exponent form: 1.0e+20
        text = text.replace("e", ".0e", 1)
    return text
