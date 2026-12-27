"""One-line flow collections of the YAML subset, read so they can be repaired into block style.

Satisfies yaml-lite.md (Flow Collection Repair): a flow sequence or mapping may hold scalars and nested flow
mappings; quoted scalars may hold commas, colons, brackets, braces and `#`; a plain scalar may not hold `:`, `,`,
a bracket or a brace; a mapping entry is `key: value` or `key:` for null; a trailing comma is allowed. A sequence
directly inside a sequence, a `key: value` pair inside a sequence, an empty entry, and a duplicate or non-string
key are refused.
"""

from __future__ import annotations

from . import yaml_scalars as scalars


class FlowError(ValueError):
    """A flow collection the subset does not read."""


def flow_end(text: str) -> int:
    """Return the index just past the bracket that closes the flow collection starting at text[0]."""
    depth, index, previous = 0, 0, ""
    while index < len(text):
        char = text[index]
        if char in "\"'" and previous in ("", "[", "{", ",", ":"):
            index += flow_quote_end(text[index:])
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


class _Parser:
    """Recursive-descent reader over the text of one flow collection."""

    def __init__(self, text: str, map_class: type, seq_class: type) -> None:
        self.text, self.index = text, 0
        self.map_class, self.seq_class = map_class, seq_class

    def _skip(self) -> None:
        while self.index < len(self.text) and self.text[self.index] == " ":
            self.index += 1

    def _peek(self) -> str:
        self._skip()
        return self.text[self.index:self.index + 1]

    def parse(self) -> object:
        """Return the collection the whole text holds."""
        value = self._value(False)
        if self._peek():
            raise FlowError("text after a flow collection")
        return value

    def _value(self, in_sequence: bool) -> object:
        char = self._peek()
        if char == "[":
            if in_sequence:
                raise FlowError("a sequence directly inside a sequence is not supported")
            return self._sequence()
        if char == "{":
            return self._mapping()
        if char in ("\"", "'"):
            return self._quoted()
        return self._plain(",]}")

    def _quoted(self) -> str:
        start = self.index
        self.index += flow_quote_end(self.text[start:])
        body = self.text[start:self.index]
        try:
            return scalars.unescape(body[1:-1]) if body[0] == '"' else body[1:-1].replace("''", "'")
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
        if word[0] in "&*!%@`|>#":
            raise FlowError(f"`{word[0]}` is not supported in a flow collection")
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
        elif char != close:
            raise FlowError(f"expected `,` or `{close}`" if char else "a flow collection must close on its line")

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
        if self._peek() in ("\"", "'"):
            key = self._quoted()
        else:
            key = self._plain(",:]}")
            if not isinstance(key, str):
                raise FlowError(f"the plain key {key!r} is not a string; quote it")
        if self._peek() != ":":
            raise FlowError(f"the entry {key!r} needs `key: value`")
        self.index += 1
        if self.text[self.index:self.index + 1] not in ("", " ", ",", "}"):
            raise FlowError("a flow mapping entry needs a space after the colon")
        return key

    def _entry_value(self) -> object:
        return None if self._peek() in (",", "}") else self._value(False)


def flow_quote_end(text: str) -> int:
    """Return the length of the quoted scalar that starts text."""
    quote, index = text[0], 1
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
    raise FlowError("an unterminated quoted scalar")


def parse_flow(text: str, map_class: type, seq_class: type) -> object:
    """Return the collection written in `text`, built from the two container classes."""
    if text[:1] not in ("[", "{"):
        raise FlowError("not a flow collection")
    return _Parser(text, map_class, seq_class).parse()
