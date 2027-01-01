"""One-line flow collections of the YAML subset.

Satisfies docs/specs/agent-fleet-lib.md (YAML Lite and Schema Lite, the YAML subset) and R-LIB-050.
A flow sequence or mapping may hold scalars and nested flow collections. Quoted scalars may hold commas, colons,
brackets, braces, and `#`. A plain scalar may not, and may not start with `-` or `?` and a space. A mapping entry
is `key: value` with a space after the colon, or `key:` for null. A trailing comma is allowed. A sequence directly
inside a sequence, a `key: value` pair inside a sequence, an empty entry, a duplicate or non-string key, a comment,
a collection that does not finish on its line, and nesting deeper than MAX_DEPTH levels are refused.
"""

from __future__ import annotations

import re
from collections.abc import Callable

from . import yaml_scalars as scalars


MAX_DEPTH = 64


class FlowError(ValueError):
    """A flow collection the subset does not read."""


def flow_end(text: str, start: int = 0) -> int:
    """Return the index just past the bracket that closes the flow collection starting at `text[start]`.

    pre: isinstance(text, str) and 0 <= start < len(text)
    post: start < __return__ <= len(text)
    raises: FlowError
    """
    depth, index, previous = 0, start, ""
    while index < len(text):
        char = text[index]
        if char in "\"'" and previous in ("", "[", "{", ",", ":"):
            index = flow_quote_end(text, index)
            previous = char
            continue
        if char in "[{":
            depth += 1
        elif char in "]}":
            depth -= 1
            if not depth:
                return index + 1
        if char != " ":
            previous = char
        index += 1
    raise FlowError("a flow collection must open and close on one line")


def flow_quote_end(text: str, start: int = 0) -> int:
    """Return the index just past the quoted scalar that starts at `text[start]`.

    pre: isinstance(text, str) and 0 <= start < len(text) and text[start] in "\"'"
    post: start + 1 < __return__ <= len(text)
    raises: FlowError
    """
    quote, index = text[start], start + 1
    while index < len(text):
        if quote == '"' and text[index] == "\\":
            index += 2
            continue
        if text[index] == quote:
            if quote == "'" and text[index + 1:index + 2] == "'":
                index += 2
                continue
            return index + 1
        index += 1
    raise FlowError("an unterminated quoted scalar")


def parse_flow(text: str, map_class: Callable[[], dict], seq_class: Callable[[], list]) -> object:
    """Return the collection written in `text`, built from the two container factories.

    Each factory takes no argument and returns an empty `dict` or `list` (or a subclass).

    pre: isinstance(text, str) and callable(map_class) and callable(seq_class)
    post: isinstance(__return__, (dict, list))
    raises: FlowError
    """
    if text[:1] not in ("[", "{"):
        raise FlowError("not a flow collection")
    return _Parser(text, map_class, seq_class).read()


class _Parser:
    """Recursive-descent reader over the text of one flow collection."""

    def __init__(self, text: str, map_class: Callable[[], dict], seq_class: Callable[[], list]) -> None:
        self.text, self.index, self.depth = text, 0, 0
        self.map_class, self.seq_class = map_class, seq_class

    def read(self) -> object:
        """Return the collection the whole text holds."""
        value = self._value(False)
        if self._peek():
            raise FlowError("text after a flow collection")
        return value

    def _skip(self) -> None:
        while self.index < len(self.text) and self.text[self.index] == " ":
            self.index += 1

    def _peek(self) -> str:
        self._skip()
        return self.text[self.index:self.index + 1]

    def _value(self, in_sequence: bool) -> object:
        char = self._peek()
        if char == "[":
            if in_sequence:
                raise FlowError("a sequence directly inside a sequence is not supported")
            return self._nested(self._sequence)
        if char == "{":
            return self._nested(self._mapping)
        if char in ('"', "'"):
            return self._quoted()
        return self._plain(",]}")

    def _nested(self, read_collection) -> object:
        """Read one collection one level deeper, refusing one past the nesting ceiling."""
        self.depth += 1
        if self.depth > MAX_DEPTH:
            raise FlowError(f"nesting deeper than {MAX_DEPTH} levels")
        value = read_collection()
        self.depth -= 1
        return value

    def _quoted(self) -> str:
        start = self.index
        self.index = flow_quote_end(self.text, start)
        body = self.text[start:self.index]
        try:
            if body[0] == '"':
                return scalars.unescape(body[1:-1])
            return body[1:-1].replace("''", "'")
        except scalars.ScalarError as error:
            raise FlowError(str(error)) from error

    def _plain(self, stops: str) -> object:
        start = self.index
        while self.index < len(self.text) and self.text[self.index] not in stops:
            self.index += 1
        word = self.text[start:self.index].strip()
        if not word:
            raise FlowError("an empty entry in a flow collection")
        if any(char in word for char in ":[]{},"):
            raise FlowError(f"{word!r} holds a flow indicator; quote it")
        if word[0] in "&*!%@`|>#" or word[:2] in ("- ", "? ") or word in ("-", "?"):
            raise FlowError(f"`{word[0]}` is not supported in a flow collection")
        if re.search(r"[ \t]#", word):
            raise FlowError("a comment inside a flow collection is not supported; quote a `#` that is text")
        return scalars.resolve(word)

    def _sequence(self) -> object:
        result = self.seq_class()
        self.index += 1
        while self._peek() != "]":
            result.append(self._value(True))
            if self._peek() == ":":
                raise FlowError("a `key: value` pair inside a flow sequence is not supported")
            self._separator("]")
        self.index += 1
        return result

    def _separator(self, close: str) -> None:
        char = self._peek()
        if char == ",":
            self.index += 1
            return
        if char != close:
            detail = f"expected `,` or `{close}`" if char else "a flow collection must close on its line"
            raise FlowError(detail)

    def _mapping(self) -> object:
        result = self.map_class()
        self.index += 1
        while self._peek() != "}":
            key = self._key()
            if key in result:
                raise FlowError(f"duplicate key {key!r}")
            result[key] = self._entry_value()
            self._separator("}")
        self.index += 1
        return result

    def _key(self) -> str:
        if self._peek() in ('"', "'"):
            key = self._quoted()
        else:
            key = self._plain(",:}]")
            if not isinstance(key, str):
                raise FlowError(f"the plain key {key!r} is not a string; quote it")
        if self._peek() != ":":
            raise FlowError(f"the entry {key!r} needs `key: value`")
        self.index += 1
        if self.text[self.index:self.index + 1] not in ("", " ", ",", "}"):
            raise FlowError("a flow mapping entry needs a space after the colon")
        return key

    def _entry_value(self) -> object:
        if self._peek() in (",", "}"):
            return None
        return self._value(False)
