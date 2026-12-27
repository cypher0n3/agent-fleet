"""A small YAML subset reader and writer for the files people read.

Satisfies R-FMT-014 (strings such as instants stay strings), R-OUT-001 (one document that
standard YAML parsers also read), R-FMT-022, R-IMPL-001 (standard library only).

The subset: block mappings with string keys, block sequences, plain, single-quoted and
double-quoted scalars, null, booleans, integers, floats, `[]`, `{}`, and `|` / `|-` literal
block strings. Comments are read and dropped. Anchors, tags, flow collections with content,
folded scalars, and multiple documents are refused with a YamlError that names the line.
"""

from __future__ import annotations

import json
import math
import re

__all__ = ["YamlError", "dumps", "loads"]

_INT = re.compile(r"-?(0|[1-9][0-9]*)")
_FLOAT = re.compile(r"-?(0|[1-9][0-9]*)\.[0-9]+([eE][-+]?[0-9]+)?")
# Strings a YAML 1.1 reader would read as something else: quote them when writing.
_AMBIGUOUS = re.compile(
    r"^([-+]?(\d|\.\d)[\d_.:eE+-]*|0[xob][0-9a-fA-F_]+|\d{4}-\d{2}-\d{2}.*"
    r"|y|n|yes|no|on|off|true|false|null|~)$",
    re.IGNORECASE,
)
_INDICATORS = frozenset("-?:,[]{}#&*!|>'\"%@`.")
_HEX_WIDTH = {"x": 2, "u": 4}
_ESCAPES = {"\\": "\\", '"': '"', "n": "\n", "t": "\t", "r": "\r", "0": "\0", "/": "/"}


class YamlError(ValueError):
    """The text is not in the supported subset; `line` is the 1-based line, or 0 for the writer."""

    def __init__(self, message: str, line: int = 0) -> None:
        super().__init__(f"line {line}: {message}" if line else message)
        self.line = line


def loads(text: str) -> object:
    """Parse one YAML document in the supported subset; empty text is None."""
    return _Reader(text).document()


def dumps(data: object) -> str:
    """Write a mapping or sequence as one YAML document in block style, ending in a newline."""
    if not isinstance(data, (dict, list, tuple)):
        raise YamlError("the document root must be a mapping or a sequence")
    return "\n".join(_emit(data, 0)) + "\n"


class _Reader:
    """Cursor over the lines of one document."""

    def __init__(self, text: str) -> None:
        self.lines = text.removeprefix("\ufeff").splitlines()
        self.pos = 0

    def document(self) -> object:
        """Return the document's value, refusing anything left after it."""
        if self._peek() is not None and self.lines[self._peek()].strip() == "---":
            self.pos = self._peek() + 1
        value = self._block(0)
        left = self._peek()
        if left is not None:
            raise YamlError("unexpected content after the document", left + 1)
        return value

    def _peek(self) -> int | None:
        """Return the index of the next line with content, skipping blanks and comments."""
        index = self.pos
        while index < len(self.lines):
            stripped = self.lines[index].strip()
            if stripped and not stripped.startswith("#"):
                return index
            index += 1
        return None

    def _spaces(self, index: int) -> int:
        line = self.lines[index]
        return len(line) - len(line.lstrip(" "))

    def _indent(self, index: int) -> int:
        width = self._spaces(index)
        if self.lines[index][width:width + 1] == "\t":
            raise YamlError("tabs cannot indent", index + 1)
        return width

    def _block(self, minimum: int) -> object:
        """Parse the value that starts at the next content line, if it is indented at least `minimum`."""
        index = self._peek()
        if index is None or self._indent(index) < minimum:
            return None
        width = self._indent(index)
        text = self.lines[index][width:]
        if text == "-" or text.startswith("- "):
            return self._sequence(width)
        if _split_key(text, index + 1) is not None:
            return self._mapping(width)
        self.pos = index + 1
        return self._value(_strip_comment(text, index + 1), index + 1, width - 1)

    def _mapping(self, width: int) -> dict:
        result: dict = {}
        while (index := self._peek()) is not None and self._indent(index) == width:
            text = self.lines[index][width:]
            if text == "-" or text.startswith("- "):
                break
            split = _split_key(text, index + 1)
            if split is None:
                raise YamlError("expected `key: value`", index + 1)
            key, rest = split
            if key in result:
                raise YamlError(f"duplicate key {key!r}", index + 1)
            self.pos = index + 1
            result[key] = self._entry_value(rest, index + 1, width)
        return result

    def _entry_value(self, rest: str, number: int, width: int) -> object:
        """Return the value of a `key:` line whose text after the colon is `rest`."""
        rest = _strip_comment(rest, number)
        if rest:
            return self._value(rest, number, width)
        following = self._peek()
        if following is not None and self._indent(following) == width:
            text = self.lines[following][width:]
            if text == "-" or text.startswith("- "):
                return self._sequence(width)
        return self._block(width + 1)

    def _sequence(self, width: int) -> list:
        result: list = []
        while (index := self._peek()) is not None and self._indent(index) == width:
            text = self.lines[index][width:]
            if text != "-" and not text.startswith("- "):
                break
            inner = text[1:]
            gap = len(inner) - len(inner.lstrip(" "))
            body = inner.lstrip(" ")
            if not body or body.startswith("#"):
                self.pos = index + 1
                result.append(self._block(width + 1))
            elif _split_key(body, index + 1) is not None:
                self.lines[index] = " " * (width + 1 + gap) + body
                result.append(self._mapping(width + 1 + gap))
            else:
                self.pos = index + 1
                result.append(self._value(_strip_comment(body, index + 1), index + 1, width))
        return result

    def _value(self, text: str, number: int, parent: int) -> object:
        """Return the scalar in `text`; a literal block header reads the lines that follow it."""
        if text in ("|", "|-"):
            return self._literal(text == "|", number, parent)
        if text[0] in "|>":
            raise YamlError("only `|` and `|-` block scalars are supported", number)
        return _scalar(text, number)

    def _literal(self, keep_newline: bool, number: int, parent: int) -> str:
        body: list[str] = []
        indent: int | None = None
        while self.pos < len(self.lines):
            line = self.lines[self.pos]
            if line.strip():
                width = self._spaces(self.pos)
                if indent is None:
                    if width <= parent:
                        break
                    indent = width
                elif width < indent:
                    break
                body.append(line[indent:])
            elif indent is not None:
                body.append("")
            self.pos += 1
        while body and not body[-1]:
            body.pop()
        if not body:
            raise YamlError("an empty block scalar", number)
        return "\n".join(body) + ("\n" if keep_newline else "")


def _strip_comment(text: str, number: int) -> str:
    """Return text without a trailing ` # comment`, leaving quoted scalars whole."""
    text = text.strip()
    if text.startswith(("\"", "'")):
        end = _quote_end(text, number)
        tail = text[end:].strip()
        if tail and not tail.startswith("#"):
            raise YamlError("text after a quoted scalar", number)
        return text[:end]
    cut = re.search(r"\s#", text)
    return (text[: cut.start()] if cut else text).strip()


def _quote_end(text: str, number: int) -> int:
    """Return the index just past the closing quote of the quoted scalar that starts text."""
    quote = text[0]
    index = 1
    while index < len(text):
        char = text[index]
        if quote == '"' and char == "\\":
            index += 2
            continue
        if char == quote:
            if quote == "'" and text[index + 1:index + 2] == "'":
                index += 2
                continue
            return index + 1
        index += 1
    raise YamlError("unterminated quoted scalar", number)


def _split_key(text: str, number: int) -> tuple[str, str] | None:
    """Split `key: rest` into the key and the rest, or return None when text is not a mapping entry."""
    if text[0] in "\"'":
        end = _quote_end(text, number)
        if text[end:end + 1] != ":" or text[end + 1:end + 2] not in ("", " "):
            return None
        return _scalar(text[:end], number), text[end + 1:]
    match = re.match(r"([^\s#].*?)(:)(\s|$)", text)
    if match is None or text[0] in "[{&*!|>%@`":
        return None
    return match.group(1).rstrip(), text[match.end(2):]


def _scalar(text: str, number: int) -> object:
    """Return the Python value of one inline scalar."""
    first = text[0]
    if first == '"':
        return _double_quoted(text[1:-1], number)
    if first == "'":
        return text[1:-1].replace("''", "'")
    if text in ("[]", "{}"):
        return [] if first == "[" else {}
    if first in "[{&*!":
        raise YamlError("flow collections, anchors, aliases, and tags are not supported", number)
    if text in ("null", "~"):
        return None
    if text in ("true", "false"):
        return text == "true"
    if _INT.fullmatch(text):
        return int(text)
    if _FLOAT.fullmatch(text):
        return float(text)
    return text


def _double_quoted(body: str, number: int) -> str:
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
        elif width and re.fullmatch(f"[0-9a-fA-F]{{{width}}}", digits):
            out.append(chr(int(digits, 16)))
            index += 2 + width
        else:
            raise YamlError(f"unsupported escape `\\{code}`", number)
    return "".join(out)


def _plain_ok(text: str) -> bool:
    """Return whether text can be written without quotes and be read back as the same string."""
    return not (
        not text
        or text != text.strip()
        or text[0] in _INDICATORS
        or ": " in text
        or " #" in text
        or text.endswith(":")
        or any(ord(char) < 32 or ord(char) == 127 for char in text)
        or _AMBIGUOUS.match(text)
    )


def _quote(text: str) -> str:
    return text if _plain_ok(text) else json.dumps(text, ensure_ascii=False)


def _literal_ok(text: str) -> bool:
    body = text[:-1] if text.endswith("\n") else text
    return (
        "\n" in body
        and not text.endswith("\n\n")
        and not text.startswith((" ", "\n"))
        and all(not row or row.strip() for row in body.split("\n"))
        and all(char in "\n\t" or ord(char) >= 32 and ord(char) != 127 for char in text)
    )


def _inline(value: object) -> str:
    """Return the one-line form of a scalar or empty container."""
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        if not math.isfinite(value):
            raise YamlError("a float must be finite")
        return repr(value)
    if isinstance(value, str):
        return _quote(value)
    if isinstance(value, (dict, list, tuple)) and not value:
        return "{}" if isinstance(value, dict) else "[]"
    raise YamlError(f"cannot write a value of type {type(value).__name__}")


def _entry(head: str, value: object, indent: int) -> list[str]:
    """Return the lines for `head` (`key:` or `-`) holding value, nested below `indent`."""
    pad = " " * indent
    if isinstance(value, str) and _literal_ok(value):
        marker = "|" if value.endswith("\n") else "|-"
        body = value.removesuffix("\n").split("\n")
        return [f"{pad}{head} {marker}", *(f"{pad}  {row}" if row else "" for row in body)]
    if isinstance(value, (dict, list, tuple)) and value:
        return [f"{pad}{head}", *_emit(value, indent + 2)]
    return [f"{pad}{head} {_inline(value)}"]


def _emit(value: dict | list | tuple, indent: int) -> list[str]:
    lines: list[str] = []
    if isinstance(value, dict):
        for key, item in value.items():
            if not isinstance(key, str):
                raise YamlError(f"mapping keys must be strings, not {key!r}")
            lines.extend(_entry(f"{_quote(key)}:", item, indent))
        return lines
    for item in value:
        if isinstance(item, dict) and item:
            inner = _emit(item, indent + 2)
            lines.append(" " * indent + "- " + inner[0].lstrip(" "))
            lines.extend(inner[1:])
        else:
            lines.extend(_entry("-", item, indent))
    return lines
