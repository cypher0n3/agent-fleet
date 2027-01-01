"""The YAML subset reader, `yaml_lite` for the files people read.

Satisfies docs/specs/agent-fleet-lib.md (YAML Lite and Schema Lite, the YAML subset) and R-LIB-050.
`load` reads one block mapping or sequence. An empty or comment-only document is None. A root `{}` or `[]`
loads empty. UTF-8 text is required, a BOM is dropped, and CRLF is read as LF and remembered on `yaml_newline`.
Flow collections on one line are repaired to block style and their lines listed on `yaml_repairs`, except `{}`
and `[]`, which are kept. Nesting deeper than 64 levels is refused. Anything outside the subset raises
YamlLiteError with the line. Comments are skipped; keeping them and writing the document back belong to the
round-trip unit.
"""

from __future__ import annotations

import re
from contextlib import contextmanager
from dataclasses import dataclass, field

from . import yaml_scalars as scalars
from .yaml_flow import MAX_DEPTH, FlowError, flow_end, flow_quote_end, parse_flow

_MARKER = re.compile(r"(---|\.\.\.)(?=[ \t]|$)")
_BLOCK_HEADER = re.compile(r"([|>])([-+]?)")
_NOT_KEY_START = "&*!%@`|>[{,]}"
_RESERVED = "&*!%@`"


class YamlLiteError(ValueError):
    """The text is outside the YAML subset. `line` is the 1-based line."""

    def __init__(self, message: str, line: int) -> None:
        super().__init__(f"line {line}: {message}")
        self.line = line


@dataclass
class _Root:
    """What a whole document remembers: its line ends and the lines of its flow repairs."""

    newline: str = "\n"
    repairs: list = field(default_factory=list)


class _Rooted:
    """Gives a container the document-level attributes of the contract."""

    root: _Root

    @property
    def yaml_newline(self) -> str:
        """Return the line ending the document was read with.

        pre: self.root.newline in ("\\n", "\\r\\n")
        post: __return__ == self.root.newline
        """
        return self.root.newline

    @property
    def yaml_repairs(self) -> list[int]:
        """Return the 1-based lines of flow collections repaired into block style.

        pre: isinstance(self.root.repairs, list)
        post: __return__ == self.root.repairs
        """
        return self.root.repairs


class CommentedMap(_Rooted, dict):
    """A mapping read from a document; it keeps the document's key order and line ending."""

    def __init__(self) -> None:
        super().__init__()
        self.root = _Root()


class CommentedSeq(_Rooted, list):
    """A sequence read from a document; it keeps the document's line ending."""

    def __init__(self) -> None:
        super().__init__()
        self.root = _Root()


def load(source: str | bytes) -> object:
    """Parse one document of the YAML subset.

    An empty or comment-only document is None. Bytes that are not UTF-8 text raise YamlLiteError. A mapping
    comes back as a CommentedMap and a sequence as a CommentedSeq.

    pre: isinstance(source, (str, bytes))
    post: __return__ is None or isinstance(__return__, (dict, list))
    raises: YamlLiteError
    """
    if isinstance(source, bytes):
        try:
            text = source.decode("utf-8")
        except UnicodeDecodeError as error:
            raise YamlLiteError("the file is not UTF-8 text", 1) from error
    else:
        text = source
    return _Reader(text).read()


def _refuse_nonprintable(text: str) -> None:
    """Raise when `text` holds a character the subset only accepts as a double-quoted escape."""
    bad = scalars.NONPRINTABLE.search(text)
    if not bad:
        return
    shown = bad.group().encode("unicode_escape").decode()
    line = text.count("\n", 0, bad.start()) + 1
    raise YamlLiteError(
        f"the character {shown} is not printable; write it as an escape inside double quotes", line)


def _refuse_marker(line: str, number: int) -> None:
    """Raise when `line` is a `---` or `...` marker, which only the document's opening line may be."""
    marker = _MARKER.match(line)
    if marker:
        raise YamlLiteError(
            f"`{marker.group()}` is not supported: a second document and `...` are refused", number)


def _refuse_preamble(text: str, number: int) -> None:
    """Raise when a document starts with a directive, a second document marker, or `...`."""
    if text.startswith("%"):
        raise YamlLiteError("directives, a second document, and `...` are not supported", number)
    _refuse_marker(text, number)


def _refuse_indicator(text: str, number: int) -> None:
    """Raise when a key line starts with a reserved indicator."""
    first = text[:1]
    if first == "%":
        raise YamlLiteError("directives, a second document, and `...` are not supported", number)
    if first in _RESERVED:
        raise YamlLiteError(
            f"`{first}` (an anchor, alias, tag, directive, explicit key, or reserved indicator) is not supported",
            number)


def _quote_end(text: str, number: int) -> int:
    """Return the index just past the closing quote, or raise pointing at a block scalar."""
    try:
        return flow_quote_end(text)
    except FlowError as error:
        raise YamlLiteError(
            "unterminated quoted scalar; use a block scalar for text over several lines", number) from error


def _quoted(text: str, number: int) -> str:
    """Return the value of one quoted scalar."""
    try:
        if text[0] == '"':
            return scalars.unescape(text[1:-1])
        return text[1:-1].replace("''", "'")
    except scalars.ScalarError as error:
        raise YamlLiteError(str(error), number) from error


def _split_key(text: str, number: int) -> tuple[str, str] | None:
    """Split `key: rest`, or return None when `text` is not a key. Tabs and spaces at the end are dropped."""
    text = text.rstrip(" \t")
    if text[0] in "\"'":
        return _quoted_key(text, number)
    return _plain_key(text, number)


def _quoted_key(text: str, number: int) -> tuple[str, str] | None:
    """Split a quoted key that is followed directly by its colon."""
    end = _quote_end(text, number)
    if text[end:end + 1] != ":" or text[end + 1:end + 2] not in ("", " "):
        return None
    return _quoted(text[:end], number), text[end + 1:]


def _plain_key(text: str, number: int) -> tuple[str, str] | None:
    """Split a plain key. Spaces and tabs before the colon are not part of the key."""
    if text[0] in _NOT_KEY_START or text.startswith(("- ", "? ")) or text in ("-", "?"):
        return None
    colon = _key_colon(text)
    if colon < 1 or text[0] in " \t#":
        return None
    key = text[:colon].rstrip(" \t")
    if " #" in key:
        return None
    if not isinstance(scalars.resolve(key), str):
        raise YamlLiteError(f"the plain key {key!r} is not a string; quote it", number)
    return key, text[colon + 1:]


def _key_colon(text: str) -> int:
    """Return the index of the first `:` followed by a space or the end, or -1 when there is none."""
    colon = text.find(":")
    while colon != -1 and text[colon + 1:colon + 2] not in ("", " "):
        colon = text.find(":", colon + 1)
    return colon


def _value_end(text: str, number: int) -> int:
    """Return the index where the inline value ends and a trailing comment may start."""
    if text[0] in "\"'":
        return _quote_end(text, number)
    if text[0] in "[{":
        try:
            return flow_end(text)
        except FlowError as error:
            raise YamlLiteError(str(error), number) from error
    cut = re.search(r"[ \t]+#", text)
    return cut.start() if cut else len(text)


def _value_text(text: str, number: int) -> str:
    """Return the value of an entry without its trailing comment, leaving quoted scalars whole."""
    if not text or text[0] == "#":
        return ""
    end = _value_end(text, number)
    tail = text[end:].lstrip(" \t")
    if tail and not tail.startswith("#"):
        raise YamlLiteError("text after a quoted scalar or flow collection", number)
    return text[:end]


def _reject_plain(text: str, number: int) -> None:
    """Raise when a plain scalar uses an indicator the subset refuses."""
    if text[:2] in ("- ", "? ") or text in ("-", "?"):
        raise YamlLiteError(
            "a sequence directly inside a sequence item or an explicit key is not supported", number)
    first = text[0]
    if first in _RESERVED:
        raise YamlLiteError(
            f"`{first}` (an anchor, alias, tag, directive, explicit key, or reserved indicator) is not supported",
            number)
    if first in ",]}":
        raise YamlLiteError(f"a plain scalar cannot start with `{first}`", number)
    if ": " in text or text.endswith(":"):
        raise YamlLiteError("a plain scalar cannot hold `: `; quote it", number)


def _scalar(text: str, number: int) -> object:
    """Return the Python value of one inline scalar."""
    if text[0] in "\"'":
        return _quoted(text, number)
    _reject_plain(text, number)
    return scalars.resolve(text)


def _content_width(line: str, number: int) -> int:
    """Return the count of leading spaces, refusing a tab used to indent."""
    width = len(line) - len(line.lstrip(" "))
    if line[width:width + 1] == "\t":
        raise YamlLiteError("tabs cannot indent", number)
    return width


def _blank_block_line(line: str, indent: int | None, number: int) -> bool:
    """Return whether `line` is a blank line of a block scalar, refusing a tab or too much space.

    A whitespace-only line before the first content line is refused, because the indentation is not known yet.
    """
    if line.strip():
        return False
    if "\t" in line or indent is None or len(line) > indent:
        raise YamlLiteError(
            "a whitespace-only line inside a block scalar holds a tab or more spaces than the block's indentation",
            number)
    return True


def _ends_block(width: int, indent: int | None, parent: int) -> bool:
    """Return whether a content line at `width` is past the block and back in the parent."""
    if indent is None:
        return width <= parent
    return width < indent


def _fold_break(previous: str, line: str, blanks: int, started: bool) -> str:
    """Return the break to write before `line` of a folded block scalar."""
    if not started:
        return ""
    if line[:1] in (" ", "\t") or previous[:1] in (" ", "\t"):
        return "\n" * (blanks + 1)
    if blanks:
        return "\n" * blanks
    return " "


def _fold(lines: list[str]) -> str:
    """Return the text of a folded block: breaks between ordinary lines become spaces."""
    out = ""
    blanks = 0
    previous = ""
    started = False
    for line in lines:
        if not line:
            blanks += 1
            continue
        out += _fold_break(previous, line, blanks, started) + line
        previous, blanks, started = line, 0, True
    return out


def _chomped(text: str, chomp: str, trailing: int) -> str:
    """Return `text` with the block scalar's chomping applied."""
    if chomp == "-":
        return text
    extra = trailing if chomp == "+" else 0
    return text + "\n" + ("\n" * extra)


def _root_flow(text: str, width: int) -> bool:
    """Return whether `text` is an empty flow collection at column zero."""
    return not width and text[:1] in ("[", "{") and text.replace(" ", "") in ("[]", "{}")


def _is_skipped(line: str, number: int) -> bool:
    """Return whether `line` is blank or a comment, refusing a whitespace-only line that holds a tab."""
    stripped = line.strip(" ")
    if not stripped or stripped.startswith("#"):
        return True
    if not line.strip():
        raise YamlLiteError("a whitespace-only line holds a tab", number)
    return False


class _Reader:
    """Cursor over the lines of one document."""

    def __init__(self, text: str) -> None:
        text = text.removeprefix("\ufeff")
        self.newline = "\r\n" if "\r\n" in text else "\n"
        text = text.replace("\r\n", "\n")
        _refuse_nonprintable(text)
        self.lines = text.split("\n")
        if not self.lines[-1]:
            self.lines.pop()
        self.pos = 0
        self.depth = 0
        self.repairs: list[int] = []

    def read(self) -> object:
        """Return the document's value, refusing anything left after it."""
        index = self._peek()
        if index is not None and self.lines[index].startswith("---") and _MARKER.match(self.lines[index]):
            self._open_document(index)
            index = self._peek()
        if index is None:
            return None
        _refuse_preamble(self.lines[index], index + 1)
        if self._indent(index):
            raise YamlLiteError("the document must start at column zero", index + 1)
        value = self._block(0)
        left = self._peek()
        if left is not None:
            _refuse_marker(self.lines[left], left + 1)
            raise YamlLiteError("unexpected content after the document", left + 1)
        value.root = _Root(self.newline, self.repairs)
        return value

    def _open_document(self, index: int) -> None:
        """Step past the opening `---`, which may carry a comment and nothing else."""
        rest = self.lines[index][3:].strip(" \t")
        if rest and not rest.startswith("#"):
            raise YamlLiteError("directives, a second document, and `...` are not supported", index + 1)
        self.pos = index + 1

    def _peek(self) -> int | None:
        """Return the index of the next content line, skipping comments and blanks."""
        while self.pos < len(self.lines):
            if not _is_skipped(self.lines[self.pos], self.pos + 1):
                return self.pos
            self.pos += 1
        return None

    def _indent(self, index: int) -> int:
        return _content_width(self.lines[index], index + 1)

    @contextmanager
    def _level(self):
        """Count one more open block collection, refusing one past the nesting ceiling."""
        self.depth += 1
        if self.depth > MAX_DEPTH:
            raise YamlLiteError(f"nesting deeper than {MAX_DEPTH} levels", self._peek() + 1)
        yield
        self.depth -= 1

    def _block(self, minimum: int) -> object:
        """Parse the value at the next content line when it is indented at least `minimum`."""
        index = self._peek()
        if index is None or self._indent(index) < minimum:
            return None
        width = self._indent(index)
        text = self.lines[index][width:]
        if text == "-" or text.startswith("- "):
            return self._sequence(width)
        if _split_key(text, index + 1) is not None:
            return self._mapping(width)
        if _root_flow(text, width):
            self.pos = index + 1
            return self._flow(text, index + 1)
        raise YamlLiteError("expected `key: value` or `- item`", index + 1)

    def _mapping(self, width: int) -> CommentedMap:
        result = CommentedMap()
        first_lines: dict[str, int] = {}
        with self._level():
            while True:
                index = self._peek()
                if index is None or self._indent(index) != width:
                    return result
                text = self.lines[index][width:]
                if text == "-" or text.startswith("- "):
                    return result
                self._add_entry(result, first_lines, text, index, width)

    def _add_entry(self, result: CommentedMap, first_lines: dict[str, int], text: str, index: int,
                   width: int) -> None:
        number = index + 1
        _refuse_marker(self.lines[index], number)
        _refuse_indicator(text, number)
        split = _split_key(text, number)
        if split is None:
            raise YamlLiteError("expected `key: value`", number)
        key, rest = split
        if key in result:
            raise YamlLiteError(
                f"duplicate key {key!r} (first at line {first_lines[key]}, again at line {number})", number)
        first_lines[key] = number
        self.pos = index + 1
        result[key] = self._entry_value(rest, number, width)

    def _entry_value(self, rest: str, number: int, width: int) -> object:
        """Return the value of a `key:` line whose text after the colon is `rest`."""
        text = _value_text(rest.strip(" \t"), number)
        if text:
            return self._inline(text, number, width)
        return self._key_nested(width)

    def _key_nested(self, width: int) -> object:
        """Return the block nested under a key, including a sequence at the key's own column."""
        following = self._peek()
        if self._same_column_sequence(following, width):
            return self._sequence(width)
        return self._block(width + 1)

    def _same_column_sequence(self, index: int | None, width: int) -> bool:
        if index is None or self._indent(index) != width:
            return False
        first = self.lines[index][width:]
        return first == "-" or first.startswith("- ")

    def _sequence(self, width: int) -> CommentedSeq:
        result = CommentedSeq()
        with self._level():
            while True:
                index = self._peek()
                if index is None or self._indent(index) != width:
                    return result
                text = self.lines[index][width:]
                if text != "-" and not text.startswith("- "):
                    return result
                self._add_item(result, text, index, width)

    def _add_item(self, result: CommentedSeq, text: str, index: int, width: int) -> None:
        number = index + 1
        body = text[1:].strip(" \t")
        self.pos = index + 1
        value = self._item_value(body, text, index, width)
        if isinstance(value, CommentedSeq):
            raise YamlLiteError("a sequence directly inside a sequence item is not supported", number)
        result.append(value)

    def _item_value(self, body: str, text: str, index: int, width: int) -> object:
        number = index + 1
        if not body or body.startswith("#"):
            return self._block(width + 1)
        if _split_key(body, number) is not None:
            gap = len(text) - 1 - len(text[1:].lstrip(" \t"))
            self.lines[index] = " " * (width + 1 + gap) + body
            self.pos = index
            return self._mapping(width + 1 + gap)
        return self._inline(_value_text(body, number), number, width)

    def _inline(self, text: str, number: int, parent: int) -> object:
        """Return the inline value: a scalar, a flow collection, or a block scalar."""
        header = _BLOCK_HEADER.fullmatch(text)
        if header:
            return self._block_scalar(header.group(1), header.group(2), number, parent)
        if text[0] in "|>":
            raise YamlLiteError("an indentation indicator on a block scalar is not supported", number)
        if text[0] in "[{":
            return self._flow(text, number)
        return _scalar(text, number)

    def _flow(self, text: str, number: int) -> object:
        """Parse one flow collection. `{}` and `[]` are kept; every other one is repaired."""
        try:
            value = parse_flow(text, CommentedMap, CommentedSeq)
        except FlowError as error:
            raise YamlLiteError(str(error), number) from error
        if text not in ("[]", "{}"):
            self.repairs.append(number)
        return value

    def _block_scalar(self, style: str, chomp: str, number: int, parent: int) -> str:
        """Read the literal or folded block scalar that follows its header."""
        content, trailing, last, end = self._read_block(parent, number)
        self.pos = end if chomp == "+" else last
        text = _fold(content) if style == ">" else "\n".join(content)
        return _chomped(text, chomp, trailing)

    def _read_block(self, parent: int, number: int) -> tuple[list[str], int, int, int]:
        """Return the block's content lines, trailing blank count, and the two end positions."""
        body: list[str] = []
        indent: int | None = None
        index = last = self.pos
        while index < len(self.lines):
            line = self.lines[index]
            if _blank_block_line(line, indent, index + 1):
                body.append("")
            else:
                width = _content_width(line, index + 1)
                if _ends_block(width, indent, parent):
                    break
                if indent is None:
                    indent = width
                body.append(line[indent:])
                last = index + 1
            index += 1
        content = body[:last - self.pos]
        if not content or indent is None:
            raise YamlLiteError("an empty block scalar", number)
        return content, len(body) - len(content), last, index
