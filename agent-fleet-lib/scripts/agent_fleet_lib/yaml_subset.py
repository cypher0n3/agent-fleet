"""The YAML subset reader and writer.

Satisfies docs/specs/agent-fleet-lib.md (YAML Lite and Schema Lite, the YAML subset and round trip) and
R-LIB-050. `load` reads one block mapping or sequence. An empty or comment-only document is None. A root
`{}` or `[]` loads empty. UTF-8 text is required, a BOM is dropped, and CRLF is read as LF and remembered
on `yaml_newline`. Flow collections on one line are repaired to block style and their lines listed on
`yaml_repairs`, except `{}` and `[]`, which are kept. Nesting deeper than 64 levels is refused. Anything
outside the subset raises YamlLiteError with the line. `dump` writes a mapping or sequence back and keeps
comments, key order, and spelling where the value is unchanged.
"""

from __future__ import annotations

import math
import re
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path

from . import yaml_header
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

        pre: isinstance(self.root.repairs, list)
        post: __return__ == self.root.repairs
        """
        return self.root.repairs


def _same(left: object, right: object) -> bool:
    """Return whether `right` is still the value `left` was when the source was read."""
    if isinstance(left, (dict, list)) or isinstance(right, (dict, list)):
        return False
    if type(left) is not type(right):
        return False
    if isinstance(left, float) and math.isnan(left):
        return math.isnan(right)
    return left == right


class CommentedMap(_Rooted, dict):
    """A mapping read from a document; it keeps key order, comments, and spelling."""

    def __init__(self) -> None:
        super().__init__()
        self.root = _Root()
        self.entries: dict[str, _Entry] = {}
        self.entry: _Entry | None = None
        self.width = 0

    def __delitem__(self, key: str) -> None:
        super().__delitem__(key)
        self.entries.pop(key, None)

    def pop(self, key: object, *default: object) -> object:
        """Remove `key` and drop the comments and spelling stored for it.

        pre: len(default) <= 1
        post: key not in self
        raises: KeyError
        """
        if key not in self:
            if default:
                return default[0]
            raise KeyError(key)
        value = self[key]
        del self[key]
        return value

    def popitem(self) -> tuple[str, object]:
        """Remove the last key and drop the comments and spelling stored for it.

        pre: len(self) > 0
        post: __return__[0] not in self
        """
        key, value = super().popitem()
        self.entries.pop(key, None)
        return key, value

    def clear(self) -> None:
        """Remove every key and drop the comments and spelling stored for them.

        pre: True
        post: len(self) == 0 and len(self.entries) == 0
        """
        super().clear()
        self.entries.clear()


class CommentedSeq(_Rooted, list):
    """A sequence read from a document; it keeps each item's spelling at that position."""

    def __init__(self) -> None:
        super().__init__()
        self.root = _Root()
        self.items_info: list[_Entry | None] = []
        self.entry: _Entry | None = None
        self.width = 0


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


def dump(data: object) -> str:
    """Write a mapping or sequence as one document, ending in a newline.

    Comments, key order, and spelling stay where the value is unchanged. A changed value is written in
    canonical form. The line end is the one `load` remembered, or LF for a value built in code.

    pre: isinstance(data, (dict, list, tuple))
    post: isinstance(__return__, str) and __return__[-1:] == chr(10)
    raises: YamlLiteError
    """
    if not isinstance(data, (dict, list, tuple)):
        raise YamlLiteError("the document root must be a mapping or a sequence", 0)
    root = getattr(data, "root", _Root())
    body = _Writer().emit(data, 0) if data else [_plain_value(data)]
    return root.newline.join([*root.header, *body, *root.footer]) + root.newline


def dump_file(data: object, path: str | Path, tool: yaml_header.Tool) -> None:
    """Write `data` to `path`, adding the tool comment when the text does not already start with one.

    pre: isinstance(data, (dict, list, tuple)) and isinstance(path, (str, Path))
    pre: isinstance(tool, yaml_header.Tool) and chr(0) not in str(path)
    post: __return__ is None and Path(path).is_file()
    raises: YamlLiteError, OSError
    """
    if Path(path).is_dir():
        raise YamlLiteError(f"{path} is a folder, not a file", 0)
    Path(path).write_text(yaml_header.stamp(dump(data), tool), encoding="utf-8", newline="")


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


def _split_key(text: str, number: int) -> tuple[str, str, str, str] | None:
    """Split `key: rest` into the key, its spelling, the gap before the colon, and the rest."""
    text = text.rstrip(" \t")
    if text[0] in "\"'":
        return _quoted_key(text, number)
    return _plain_key(text, number)


def _quoted_key(text: str, number: int) -> tuple[str, str, str, str] | None:
    """Split a quoted key that is followed directly by its colon."""
    end = _quote_end(text, number)
    if text[end:end + 1] != ":" or text[end + 1:end + 2] not in ("", " "):
        return None
    token = text[:end]
    return _quoted(token, number), token, "", text[end + 1:]


def _plain_key(text: str, number: int) -> tuple[str, str, str, str] | None:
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
    return key, key, text[len(key):colon], text[colon + 1:]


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


def _split_comment(text: str, number: int) -> tuple[str, tuple[str, str] | None]:
    """Return the value text and the trailing `(gap, comment)`, leaving quoted scalars whole."""
    if not text or text[0] == "#":
        return "", ("", text) if text else None
    end = _value_end(text, number)
    tail = text[end:]
    stripped = tail.lstrip(" \t")
    if stripped and not stripped.startswith("#"):
        raise YamlLiteError("text after a quoted scalar or flow collection", number)
    if not stripped:
        return text[:end], None
    return text[:end], (tail[:len(tail) - len(stripped)], stripped)


def _entry_parts(rest: str, number: int) -> tuple[str, str, tuple[str, str] | None]:
    """Return the value text, the gap after the colon, and a trailing comment."""
    gap = len(rest) - len(rest.lstrip(" \t"))
    val_gap = rest[:gap] if gap else " "
    text, comment = _split_comment(rest.strip(" \t"), number)
    if comment is not None and not text:
        comment = (val_gap, comment[1])
    return text, val_gap, comment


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


def _document_start(line: str) -> bool:
    """Return whether `line` opens the document with `---`."""
    return line.startswith("---") and _MARKER.match(line) is not None


def _pending_text(pending: list[tuple[int, str]]) -> list[str]:
    """Return pending comments and blank lines as the text to write back."""
    return [" " * offset + text if text else "" for offset, text in pending]


def _remember_nested(entry: _Entry, value: object, width: int) -> None:
    """Store the spelling of a missing value, or the indent of a nested block."""
    if value is None:
        entry.raw, entry.value = "", None
        return
    entry.style.step = getattr(value, "width") - width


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
        self.pending: list[tuple[int, str]] = []

    def read(self) -> object:
        """Return the document's value, refusing anything left after it."""
        header = self._header()
        index = self._peek()
        if index is None:
            return None
        _refuse_preamble(self.lines[index], index + 1)
        if self._indent(index):
            raise YamlLiteError("the document must start at column zero", index + 1)
        value = self._block(0)
        self._refuse_tail()
        value.root = _Root(self.newline, self.repairs, header, _pending_text(self.pending))
        return value

    def _header(self) -> list[str]:
        """Return the comments and document marker that sit before the first value."""
        index = self._peek()
        header = _pending_text(self.pending)
        self.pending = []
        if index is None or not _document_start(self.lines[index]):
            return header
        header.append(self.lines[index])
        self._open_document(index)
        self._peek()
        header.extend(_pending_text(self.pending))
        self.pending = []
        return header

    def _refuse_tail(self) -> None:
        """Raise when content follows the document. Comments after it stay pending."""
        left = self._peek()
        if left is None:
            return
        _refuse_marker(self.lines[left], left + 1)
        raise YamlLiteError("unexpected content after the document", left + 1)

    def _open_document(self, index: int) -> None:
        """Step past the opening `---`, which may carry a comment and nothing else."""
        rest = self.lines[index][3:].strip(" \t")
        if rest and not rest.startswith("#"):
            raise YamlLiteError("directives, a second document, and `...` are not supported", index + 1)
        self.pos = index + 1

    def _peek(self) -> int | None:
        """Return the index of the next content line, keeping comments and blanks aside."""
        while self.pos < len(self.lines):
            if not self._hold(self.lines[self.pos]):
                return self.pos
            self.pos += 1
        return None

    def _hold(self, line: str) -> bool:
        """Store a blank or comment and return whether `line` was stored. A tab-only line is refused."""
        stripped = line.strip(" ")
        if not stripped:
            self.pending.append((0, ""))
            return True
        if stripped.startswith("#"):
            self.pending.append((len(line) - len(line.lstrip(" ")), stripped))
            return True
        if not line.strip():
            raise YamlLiteError("a whitespace-only line holds a tab", self.pos + 1)
        return False

    def _take(self, width: int) -> list:
        """Return pending lines as offsets from `width`, and clear them."""
        taken = [(offset - width if text else 0, text) for offset, text in self.pending]
        self.pending = []
        return taken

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
        result.width = width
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
        key, key_text, key_gap, rest = split
        if key in result:
            raise YamlLiteError(
                f"duplicate key {key!r} (first at line {first_lines[key]}, again at line {number})", number)
        first_lines[key] = number
        entry = _Entry(lead=self._take(width), style=_Style(key_text=key_text, key_gap=key_gap))
        self.pos = index + 1
        result[key] = self._entry_value(rest, number, width, entry)
        result.entries[key] = entry

    def _entry_value(self, rest: str, number: int, width: int, entry: _Entry) -> object:
        """Return the value of a `key:` line whose text after the colon is `rest`."""
        text, val_gap, comment = _entry_parts(rest, number)
        entry.style.val_gap = val_gap
        entry.comment = comment
        if text:
            return self._inline(text, number, width, entry)
        return self._key_nested(width, entry)

    def _key_nested(self, width: int, entry: _Entry) -> object:
        """Return the block nested under a key, including a sequence at the key's own column."""
        following = self._peek()
        if self._same_column_sequence(following, width):
            entry.style.step = 0
            return self._sequence(width)
        value = self._block(width + 1)
        _remember_nested(entry, value, width)
        return value

    def _same_column_sequence(self, index: int | None, width: int) -> bool:
        if index is None or self._indent(index) != width:
            return False
        first = self.lines[index][width:]
        return first == "-" or first.startswith("- ")

    def _sequence(self, width: int) -> CommentedSeq:
        result = CommentedSeq()
        result.width = width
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
        entry = _Entry(lead=self._take(width))
        body = text[1:].strip(" \t")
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
            return self._nested_item(body, text, width, entry)
        if _split_key(body, number) is not None:
            return self._inline_mapping(body, text, index, width, entry)
        inner, entry.comment = _split_comment(body, number)
        return self._inline(inner, number, width, entry)

    def _nested_item(self, body: str, text: str, width: int, entry: _Entry) -> object:
        """Return the block nested under a dash whose own line holds no inline value."""
        entry.style.inline = False
        if body.startswith("#"):
            raw = text[1:]
            entry.comment = (raw[:len(raw) - len(raw.lstrip(" \t"))], body)
        value = self._block(width + 1)
        _remember_nested(entry, value, width)
        return value

    def _inline_mapping(self, body: str, text: str, index: int, width: int, entry: _Entry) -> CommentedMap:
        """Return the mapping that starts on a dash line."""
        gap = len(text) - 1 - len(text[1:].lstrip(" \t"))
        entry.style.gap = gap
        self.lines[index] = " " * (width + 1 + gap) + body
        self.pos = index
        return self._mapping(width + 1 + gap)

    def _inline(self, text: str, number: int, parent: int, entry: _Entry) -> object:
        """Return the inline value: a scalar, a flow collection, or a block scalar."""
        header = _BLOCK_HEADER.fullmatch(text)
        if header:
            return self._block_scalar(header.group(1), header.group(2), number, parent, entry)
        if text[0] in "|>":
            raise YamlLiteError("an indentation indicator on a block scalar is not supported", number)
        if text[0] in "[{":
            return self._flow(text, number, entry)
        entry.raw = text
        entry.value = _scalar(text, number)
        return entry.value

    def _flow(self, text: str, number: int, entry: _Entry | None = None) -> object:
        """Parse one flow collection. `{}` and `[]` are kept; every other one is repaired."""
        try:
            value = parse_flow(text, CommentedMap, CommentedSeq)
        except FlowError as error:
            raise YamlLiteError(str(error), number) from error
        if text in ("[]", "{}"):
            if entry is not None:
                entry.raw, entry.value = text, value
            return value
        self.repairs.append(number)
        return value

    def _block_scalar(self, style: str, chomp: str, number: int, parent: int, entry: _Entry) -> str:
        """Read the literal or folded block scalar that follows its header."""
        content, trailing, last, end, indent = self._read_block(parent, number)
        self.pos = end if chomp == "+" else last
        folded = _fold(content) if style == ">" else "\n".join(content)
        value = _chomped(folded, chomp, trailing)
        entry.block = list(content)
        if chomp == "+":
            entry.block.extend([""] * trailing)
        entry.style.block_step = indent - parent
        entry.raw = style + chomp
        entry.value = value
        return value

    def _read_block(self, parent: int, number: int) -> tuple[list[str], int, int, int, int]:
        """Return the block's content lines, trailing blank count, end positions, and indent."""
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
        return content, len(body) - len(content), last, index, indent


def _lead(entry: _Entry | None, indent: int) -> list[str]:
    """Return the comment and blank lines that belong ahead of one entry."""
    if entry is None:
        return []
    return [" " * max(indent + offset, 0) + text if text else "" for offset, text in entry.lead]


def _trail(entry: _Entry | None) -> str:
    """Return the trailing comment of one entry, including the gap before it."""
    if entry is None or entry.comment is None:
        return ""
    gap, text = entry.comment
    return f"{gap}{text}"


def _spelled(token: str) -> str:
    """Return the key a stored spelling still names."""
    if token[:1] in "\"'":
        return _quoted(token, 0)
    return token


def _key_spelling(entry: _Entry | None, key: str) -> tuple[str, str]:
    """Return the spelling and the gap before the colon to write for `key`."""
    if entry is None or _spelled(entry.style.key_text or "") != key:
        if scalars.plain_ok(key):
            return key, ""
        return scalars.quote(key), ""
    return entry.style.key_text or "", entry.style.key_gap


def _filled(value: object) -> bool:
    """Return whether `value` is a container that has at least one item."""
    return isinstance(value, (dict, list, tuple)) and bool(value)


def _keep_raw(entry: _Entry | None, value: object) -> bool:
    """Return whether an inline scalar should be written with its original spelling."""
    return bool(
        entry is not None and entry.raw is not None and entry.block is None and _same(entry.value, value))


def _plain_value(value: object) -> str:
    """Return the canonical one-line form of a scalar or an empty container."""
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        return scalars.number_text(value)
    if isinstance(value, str):
        return value if scalars.plain_ok(value) else scalars.quote(value)
    if isinstance(value, (dict, list, tuple)):
        return "{}" if isinstance(value, dict) else "[]"
    raise YamlLiteError(f"cannot write a value of type {type(value).__name__}", 0)


def _same_block(entry: _Entry | None, value: object) -> bool:
    """Return whether a block scalar is unchanged and can be copied from the source."""
    return bool(
        isinstance(value, str) and entry is not None and entry.block is not None and entry.value == value)


def _indented(rows: list[str], pad: int) -> list[str]:
    """Return block-scalar lines indented by `pad` spaces, with empty rows staying empty."""
    return [" " * pad + row if row else "" for row in rows]


def _reprint(head: str, indent: int, entry: _Entry) -> list[str]:
    """Return a block scalar copied from the source, including its header comment."""
    lines = [f"{head}{entry.style.val_gap}{entry.raw}{_trail(entry)}"]
    lines.extend(_indented(entry.block or [], indent + entry.style.block_step))
    return lines


def _fresh_block(head: str, indent: int, value: str, entry: _Entry | None) -> list[str]:
    """Return a new literal block for a multi-line string."""
    marker = "|" if value.endswith("\n") else "|-"
    rows = value.removesuffix("\n").split("\n")
    lines = [f"{head} {marker}{_trail(entry)}"]
    lines.extend(_indented(rows, indent + 2))
    return lines


def _scalar_line(head: str, value: object, entry: _Entry | None) -> str:
    """Return one `key:` or `-` line holding a scalar or an empty container."""
    gap = " " if entry is None else entry.style.val_gap
    text = entry.raw if _keep_raw(entry, value) and entry is not None else _plain_value(value)
    if text:
        return f"{head}{gap}{text}{_trail(entry)}"
    return f"{head}{_trail(entry)}"


class _Writer:
    """Writes one document, reusing the read layout where the value is unchanged."""

    def __init__(self) -> None:
        self.seq_step = 2

    def emit(self, value: dict | list | tuple, indent: int) -> list[str]:
        """Return the lines of `value` with its entries at `indent`."""
        if isinstance(value, dict):
            return self._mapping(value, indent)
        return self._sequence(value, indent)

    def _mapping(self, value: dict, indent: int) -> list[str]:
        lines: list[str] = []
        known = getattr(value, "entries", {})
        for key, item in value.items():
            if not isinstance(key, str):
                raise YamlLiteError(f"mapping keys must be strings, not {key!r}", 0)
            entry = known.get(key)
            token, gap = _key_spelling(entry, key)
            lines.extend(_lead(entry, indent))
            head = " " * indent + token + gap + ":"
            lines.extend(self._entry_lines(head, item, indent, entry))
        return lines

    def _sequence(self, value: list | tuple, indent: int) -> list[str]:
        lines: list[str] = []
        known = getattr(value, "items_info", [])
        for position, item in enumerate(value):
            lines.extend(self._sequence_item(item, indent, known, position))
        return lines

    def _sequence_item(self, item: object, indent: int, known: list, position: int) -> list[str]:
        entry = getattr(item, "entry", None)
        if _filled(item):
            return [*_lead(entry, indent), *self._placed(item, indent, entry)]
        if entry is None and position < len(known):
            stored = known[position]
            if stored is not None and _same(stored.value, item):
                entry = stored
        return [*_lead(entry, indent), *self._entry_lines(" " * indent + "-", item, indent, entry)]

    def _placed(self, item: object, indent: int, entry: _Entry | None) -> list[str]:
        if not isinstance(item, dict):
            raise YamlLiteError("a sequence directly inside a sequence item cannot be written", 0)
        if entry is not None and not entry.style.inline:
            return self._block_item(item, indent, entry)
        gap = entry.style.gap if entry is not None else 1
        inner = self._mapping(item, indent + 1 + gap)
        head = " " * indent + "-" + (" " * gap) + inner[0].lstrip(" ")
        return [head, *inner[1:]]

    def _block_item(self, item: dict, indent: int, entry: _Entry) -> list[str]:
        pad = indent + (entry.style.step if entry.style.step is not None else 2)
        return [" " * indent + "-" + _trail(entry), *self._mapping(item, pad)]

    def _entry_lines(self, head: str, value: object, indent: int, entry: _Entry | None) -> list[str]:
        if _filled(value):
            return self._nested_lines(head, value, indent, entry)
        if _same_block(entry, value):
            return _reprint(head, indent, entry)
        if isinstance(value, str) and scalars.literal_ok(value):
            return _fresh_block(head, indent, value, entry)
        return [_scalar_line(head, value, entry)]

    def _nested_lines(self, head: str, value: dict | list | tuple, indent: int,
                      entry: _Entry | None) -> list[str]:
        comment = _trail(entry)
        step = entry.style.step if entry is not None else None
        if isinstance(value, dict):
            return [head + comment, *self._mapping(value, indent + (step or 2))]
        if step is not None:
            self.seq_step = step
        return [head + comment, *self._sequence(value, indent + self.seq_step)]
