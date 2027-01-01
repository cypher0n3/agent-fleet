"""The YAML subset reader, `yaml_lite` for the files people read.

Satisfies docs/specs/agent-fleet-lib.md (YAML Lite and Schema Lite, the YAML subset) and R-LIB-050.
`load` reads one block mapping or sequence. An empty or comment-only document is None. A root `{}` or `[]`
loads empty. UTF-8 text is required, a BOM is dropped, and CRLF is read as LF and remembered on `yaml_newline`.
Flow collections on one line are repaired to block style and their lines listed on `yaml_repairs`, except `{}`
and `[]`, which are kept. Comments stay with the next entry, a trailing comment with its entry, and the comments
before the first and after the last content line are the header and footer. Anything outside the subset raises
YamlLiteError with the line. Writing the document back belongs to the round-trip unit.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from . import yaml_scalars as scalars
from .yaml_flow import FlowError, flow_end, flow_quote_end, parse_flow

_KEY = re.compile(r"([^\s#].*?)( *):(?= |$)")
_BLOCK_HEADER = re.compile(r"([|>])([-+]?)")
_NOT_KEY_START = "&*!%@`|>[{,]}"
_RESERVED = "&*!%@`"


class YamlLiteError(ValueError):
    """The text is outside the YAML subset. `line` is the 1-based line."""

    def __init__(self, message: str, line: int) -> None:
        super().__init__(f"line {line}: {message}")
        self.line = line


@dataclass
class _Style:
    """How the source spelled and laid out one entry."""

    key_text: str | None = None
    key_gap: str = ""
    val_gap: str = " "
    block_step: int = 2
    step: int | None = None
    gap: int = 1
    inline: bool = True


@dataclass
class _Entry:
    """What the source said about one mapping entry or sequence item, beyond its value."""

    lead: list = field(default_factory=list)
    comment: tuple[str, str] | None = None
    raw: str | None = None
    value: object = None
    block: list | None = None
    style: _Style = field(default_factory=_Style)
    line: int = 0


@dataclass
class _Root:
    """What a whole document remembers: its line ends, flow repairs, and the comments around it."""

    newline: str = "\n"
    repairs: list = field(default_factory=list)
    header: list = field(default_factory=list)
    footer: list = field(default_factory=list)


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

        pre: True
        post: __return__ == self.root.repairs
        """
        return self.root.repairs


class CommentedMap(_Rooted, dict):
    """A mapping that remembers the comments and spelling of the entries it was read with."""

    def __init__(self) -> None:
        super().__init__()
        self.entries: dict[str, _Entry] = {}
        self.entry: _Entry | None = None
        self.width = 0
        self.root = _Root()


class CommentedSeq(_Rooted, list):
    """A sequence that remembers the source style of its items by position."""

    def __init__(self) -> None:
        super().__init__()
        self.items_info: list[_Entry | None] = []
        self.entry: _Entry | None = None
        self.width = 0
        self.root = _Root()


def load(source: str | bytes) -> object:
    """Parse one document of the YAML subset.

    An empty or comment-only document is None. Bytes that are not UTF-8 text raise YamlLiteError. A mapping
    comes back as a CommentedMap and a sequence as a CommentedSeq.

    pre: isinstance(source, (str, bytes))
    post: __return__ is None or isinstance(__return__, (dict, list))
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


def _refuse_preamble(text: str, number: int) -> None:
    """Raise when a document starts with a directive, a second document marker, or `...`."""
    if text.startswith(("%", "...", "---")):
        raise YamlLiteError("directives, a second document, and `...` are not supported", number)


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


def _split_key(text: str, number: int) -> tuple[str, _Entry, str] | None:
    """Split `key: rest`, or return None when `text` is not a key."""
    if text[0] in "\"'":
        return _quoted_key(text, number)
    return _plain_key(text, number)


def _quoted_key(text: str, number: int) -> tuple[str, _Entry, str] | None:
    """Split a quoted key that is followed directly by its colon."""
    end = _quote_end(text, number)
    if text[end:end + 1] != ":" or text[end + 1:end + 2] not in ("", " "):
        return None
    entry = _Entry(line=number)
    entry.style.key_text = text[:end]
    return _quoted(entry.style.key_text, number), entry, text[end + 1:]


def _plain_key(text: str, number: int) -> tuple[str, _Entry, str] | None:
    """Split a plain key. Spaces before the colon are not part of the key."""
    if text[0] in _NOT_KEY_START or text.startswith(("- ", "? ")) or text in ("-", "?"):
        return None
    match = _KEY.match(text)
    if match is None or " #" in match.group(1):
        return None
    key = match.group(1)
    if not isinstance(scalars.resolve(key), str):
        raise YamlLiteError(f"the plain key {key!r} is not a string; quote it", number)
    entry = _Entry(line=number)
    entry.style.key_text = key
    entry.style.key_gap = match.group(2)
    return key, entry, text[match.end(2) + 1:]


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


def _split_comment(text: str, number: int, lead_gap: str) -> tuple[str, tuple[str, str] | None]:
    """Split an entry into its value and its trailing comment, leaving quoted scalars whole."""
    if not text:
        return "", None
    if text[0] == "#":
        return "", (lead_gap, text)
    end = _value_end(text, number)
    tail = text[end:]
    stripped = tail.lstrip(" \t")
    if stripped and not stripped.startswith("#"):
        raise YamlLiteError("text after a quoted scalar or flow collection", number)
    comment = (tail[:len(tail) - len(stripped)], stripped) if stripped else None
    return text[:end], comment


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


def _line_kind(line: str, number: int) -> tuple[int, str] | None:
    """Return a pending comment or blank, or None when `line` is content."""
    stripped = line.strip(" ")
    if not stripped:
        return (0, "")
    if stripped.startswith("#"):
        return (len(line) - len(line.lstrip(" ")), stripped)
    if not line.strip():
        raise YamlLiteError("a whitespace-only line holds a tab", number)
    return None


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
        self.pending: list[tuple[int, str]] = []
        self.repairs: list[int] = []

    def read(self) -> object:
        """Return the document's value, refusing anything left after it."""
        index = self._peek()
        header = self._take_raw()
        if index is not None and self.lines[index].rstrip() == "---":
            header.append("---")
            self.pos = index + 1
            index = self._peek()
            header.extend(self._take_raw())
        if index is None:
            return None
        _refuse_preamble(self.lines[index], index + 1)
        if self._indent(index):
            raise YamlLiteError("the document must start at column zero", index + 1)
        value = self._block(0)
        left = self._peek()
        if left is not None:
            raise YamlLiteError("unexpected content after the document", left + 1)
        value.root = _Root(self.newline, self.repairs, header, self._take_raw())
        return value

    def _peek(self) -> int | None:
        """Return the index of the next content line, keeping comments and blanks pending."""
        while self.pos < len(self.lines):
            kind = _line_kind(self.lines[self.pos], self.pos + 1)
            if kind is None:
                return self.pos
            self.pending.append(kind)
            self.pos += 1
        return None

    def _take(self, width: int) -> list:
        """Return the pending lines as offsets from `width`, and clear them."""
        taken = [(offset - width if text else 0, text) for offset, text in self.pending]
        self.pending = []
        return taken

    def _take_raw(self) -> list[str]:
        """Return the pending lines as source text, and clear them."""
        raw = [" " * offset + text if text else "" for offset, text in self.pending]
        self.pending = []
        return raw

    def _indent(self, index: int) -> int:
        return _content_width(self.lines[index], index + 1)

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
            return self._flow(text, index + 1, _Entry())
        raise YamlLiteError("expected `key: value` or `- item`", index + 1)

    def _mapping(self, width: int) -> CommentedMap:
        result = CommentedMap()
        result.width = width
        while True:
            index = self._peek()
            if index is None or self._indent(index) != width:
                return result
            text = self.lines[index][width:]
            if text == "-" or text.startswith("- "):
                return result
            self._add_entry(result, text, index, width)

    def _add_entry(self, result: CommentedMap, text: str, index: int, width: int) -> None:
        number = index + 1
        _refuse_indicator(text, number)
        split = _split_key(text, number)
        if split is None:
            raise YamlLiteError("expected `key: value`", number)
        key, entry, rest = split
        if key in result:
            first = result.entries[key].line
            raise YamlLiteError(f"duplicate key {key!r} (first at line {first}, again at line {number})", number)
        entry.lead = self._take(width)
        self.pos = index + 1
        result[key] = self._entry_value(rest, number, width, entry)
        result.entries[key] = entry

    def _entry_value(self, rest: str, number: int, width: int, entry: _Entry) -> object:
        """Return the value of a `key:` line whose text after the colon is `rest`."""
        gap = len(rest) - len(rest.lstrip(" "))
        entry.style.val_gap = " " * gap if gap else " "
        text, entry.comment = _split_comment(rest.strip(" "), number, entry.style.val_gap)
        if text:
            return self._inline(text, number, width, entry)
        return self._key_nested(width, entry)

    def _key_nested(self, width: int, entry: _Entry) -> object:
        """Return the block nested under a key, including a sequence at the key's own column."""
        following = self._peek()
        if self._same_column_sequence(following, width):
            entry.style.step = 0
            return self._sequence(width)
        return self._indented(width, entry)

    def _same_column_sequence(self, index: int | None, width: int) -> bool:
        if index is None or self._indent(index) != width:
            return False
        first = self.lines[index][width:]
        return first == "-" or first.startswith("- ")

    def _indented(self, width: int, entry: _Entry) -> object:
        value = self._block(width + 1)
        if value is None:
            entry.raw = ""
            entry.value = None
            return None
        entry.style.step = value.width - width
        return value

    def _sequence(self, width: int) -> CommentedSeq:
        result = CommentedSeq()
        result.width = width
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
        entry = _Entry(lead=self._take(width), line=number)
        body = text[1:].lstrip(" ")
        self.pos = index + 1
        value = self._item_value(body, text, index, width, entry)
        if isinstance(value, CommentedSeq):
            raise YamlLiteError("a sequence directly inside a sequence item is not supported", number)
        result.append(value)
        if isinstance(value, CommentedMap):
            value.entry = entry
            result.items_info.append(None)
            return
        result.items_info.append(entry)

    def _item_value(self, body: str, text: str, index: int, width: int, entry: _Entry) -> object:
        number = index + 1
        if not body or body.startswith("#"):
            entry.style.inline = False
            entry.comment = _split_comment(body, number, " ")[1]
            return self._indented(width, entry)
        if _split_key(body, number) is not None:
            entry.style.gap = len(text) - 1 - len(body)
            self.lines[index] = " " * (width + 1 + entry.style.gap) + body
            self.pos = index
            return self._mapping(width + 1 + entry.style.gap)
        inner, entry.comment = _split_comment(body, number, " ")
        return self._inline(inner, number, width, entry)

    def _inline(self, text: str, number: int, parent: int, entry: _Entry) -> object:
        """Return the inline value: a scalar, a flow collection, or a block scalar."""
        header = _BLOCK_HEADER.fullmatch(text)
        if header:
            return self._block_scalar(header.group(1), header.group(2), number, parent, entry, text)
        if text[0] in "|>":
            raise YamlLiteError("an indentation indicator on a block scalar is not supported", number)
        if text[0] in "[{":
            return self._flow(text, number, entry)
        entry.raw = text
        entry.value = _scalar(text, number)
        return entry.value

    def _flow(self, text: str, number: int, entry: _Entry) -> object:
        """Parse one flow collection. `{}` and `[]` are kept; every other one is repaired."""
        try:
            value = parse_flow(text, CommentedMap, CommentedSeq)
        except FlowError as error:
            raise YamlLiteError(str(error), number) from error
        if text in ("[]", "{}"):
            entry.raw = text
            entry.value = value
        else:
            self.repairs.append(number)
        return value

    def _block_scalar(self, style: str, chomp: str, number: int, parent: int, entry: _Entry, header: str) -> str:
        """Read the literal or folded block scalar that follows its header."""
        content, indent, trailing, last, end = self._read_block(parent, number)
        entry.block = list(content)
        entry.style.block_step = indent - parent
        entry.raw = header
        if chomp == "+":
            entry.block.extend([""] * trailing)
            self.pos = end
        else:
            self.pos = last
        text = _fold(content) if style == ">" else "\n".join(content)
        entry.value = _chomped(text, chomp, trailing)
        return entry.value

    def _read_block(self, parent: int, number: int) -> tuple[list[str], int, int, int, int]:
        """Return the block's content lines, indent, trailing blanks, and the two end positions."""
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
        return content, indent, len(body) - len(content), last, index
