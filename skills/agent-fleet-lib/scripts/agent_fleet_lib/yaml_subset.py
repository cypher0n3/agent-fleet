"""A round-trip YAML subset reader and writer for the files people read.

Satisfies docs/specs/yaml-lite.md (YAML Subset, Round-Trip Contract, Canonical Scalars), R-OUT-001 (one document
that standard YAML parsers also read), R-FMT-014 (strings such as instants stay strings), R-IMPL-001 (standard
library only).

`loads` returns a `CommentedMap` or `CommentedSeq`, subclasses of `dict` and `list` that carry the comments and
layout of what was read, so `dumps` of an unchanged document reproduces it byte for byte (apart from
whitespace-only lines, which become empty, and a final newline, which is always written). A scalar keeps its
spelling while its value is unchanged; a changed or new value is written in canonical style. CRLF line ends are
remembered in `yaml_newline`; a leading byte order mark is dropped; a flow collection is repaired into block style
and its line is listed in `yaml_repairs`.

The subset: block mappings and sequences, plain, single- and double-quoted scalars resolved with the YAML 1.2
core schema, literal and folded block scalars, `{}` and `[]`, and one-line flow collections. Anchors, aliases,
tags, directives, explicit keys, a second document, tabs for indentation, and anything a full YAML parser would
read differently are refused with an error that names the line.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field

from . import yaml_scalars as scalars
from .yaml_flow import FlowError, flow_end, flow_quote_end, parse_flow

__all__ = ["CommentedMap", "CommentedSeq", "YamlError", "dumps", "loads"]

_KEY = re.compile(r"([^\s#].*?)( *):(?= |$)")
_BLOCK_HEADER = re.compile(r"([|>])([-+]?)")
_NOT_KEY_START = "&*!%@`|>[{,]}"


class YamlError(ValueError):
    """The text is not in the supported subset; `line` is the 1-based line, or 0 for the writer."""

    def __init__(self, message: str, line: int = 0) -> None:
        super().__init__(f"line {line}: {message}" if line else message)
        self.line = line


@dataclass
class _Style:
    """How the source spelled and laid out one entry."""

    key_text: str | None = None
    key_gap: str = ""
    val_gap: str = " "
    block_step: int = 2
    step: int | None = None  # the indentation of the nested block, or of a sequence under its key
    gap: int = 1  # spaces after the dash of a sequence item
    inline: bool = True  # whether a mapping item starts on the dash line


@dataclass
class _Entry:
    """What the source said about one mapping entry or sequence item, beyond its value."""

    lead: list = field(default_factory=list)  # (offset from the entry's column, text) of comments and blank lines
    comment: tuple[str, str] | None = None  # (gap, text) of a trailing comment on the entry's line
    raw: str | None = None  # the scalar as written, or the block scalar's header
    value: object = None
    block: list | None = None  # the lines of a block scalar, without their indentation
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
        """The line end the document was read with, written back by `dumps`."""
        return self.root.newline

    @yaml_newline.setter
    def yaml_newline(self, newline: str) -> None:
        self.root.newline = newline

    @property
    def yaml_repairs(self) -> list[int]:
        """The 1-based lines of flow collections that were repaired into block style."""
        return self.root.repairs


def _both_nan(left: object, right: object) -> bool:
    return isinstance(left, float) and isinstance(right, float) and math.isnan(left) and math.isnan(right)


def _same(left: object, right: object) -> bool:
    """Whether a value is still the one the source held."""
    containers = (dict, list)
    if isinstance(left, containers) or isinstance(right, containers):
        return (isinstance(left, containers) and isinstance(right, containers)
                and isinstance(left, dict) == isinstance(right, dict) and not left and not right)
    return type(left) is type(right) and (left == right or _both_nan(left, right))


class CommentedMap(_Rooted, dict):
    """A mapping that remembers the comments and spelling of the entries it was read with."""

    def __init__(self, *args: object, **kwargs: object) -> None:
        super().__init__(*args, **kwargs)
        self.entries: dict[str, _Entry] = {}
        self.entry: _Entry | None = None  # the item entry, when this mapping is a sequence item
        self.width = 0
        self.parked: dict = {}
        self.root = _Root()

    def __delitem__(self, key: str) -> None:
        super().__delitem__(key)
        self.entries.pop(key, None)

    def pop(self, key: str, *default: object) -> object:
        """Remove a key and its comments and spelling."""
        self.entries.pop(key, None)
        return super().pop(key, *default)

    def popitem(self) -> tuple[str, object]:
        """Remove the last item and its comments and spelling."""
        key, value = super().popitem()
        self.entries.pop(key, None)
        return key, value

    def clear(self) -> None:
        """Remove every key with its comments and spelling."""
        super().clear()
        self.entries.clear()

    def _carry(self, other: CommentedMap) -> CommentedMap:
        other.root, other.width = self.root, self.width
        return other

    def detach(self, *keys: str) -> CommentedMap:
        """Return a copy without `keys`, keeping the layout of the rest; the removed keys wait for `attach`."""
        rest = CommentedMap((key, value) for key, value in self.items() if key not in keys)
        rest.entries = {key: entry for key, entry in self.entries.items() if key not in keys}
        rest.parked = {key: (self[key], self.entries.get(key)) for key in keys if key in self}
        return self._carry(rest)

    def attach(self, first: dict) -> CommentedMap:
        """Return a copy with the items of `first` placed before the others, reusing what `detach` parked."""
        whole = CommentedMap(first)
        for key, value in first.items():
            parked = self.parked.get(key)
            if parked is not None and parked[1] is not None and _same(parked[0], value):
                whole.entries[key] = parked[1]
        whole.update((key, value) for key, value in self.items() if key not in first)
        whole.entries.update(self.entries)
        return self._carry(whole)


class CommentedSeq(_Rooted, list):
    """A sequence that remembers the source style of its items by position."""

    def __init__(self, *args: object) -> None:
        super().__init__(*args)
        self.items_info: list[_Entry | None] = []
        self.entry: _Entry | None = None
        self.width = 0
        self.root = _Root()


def loads(text: str) -> object:
    """Parse one YAML document in the supported subset; empty text is None."""
    return _Reader(text).document()


def dumps(data: object) -> str:
    """Write a mapping or sequence as one YAML document in block style, ending in a newline."""
    if not isinstance(data, (dict, list, tuple)):
        raise YamlError("the document root must be a mapping or a sequence")
    root = getattr(data, "root", _Root())
    newline = root.newline
    body = _Writer().container(data, 0) if data else [_inline(data)]
    lines = [*root.header, *body, *root.footer]
    return newline.join(lines) + newline


def _raw(pending: list[tuple[int, str]]) -> list[str]:
    return [" " * offset + text if text else "" for offset, text in pending]


class _Reader:
    """Cursor over the lines of one document."""

    def __init__(self, text: str) -> None:
        text = text.removeprefix("\ufeff")
        self.newline = "\r\n" if "\r\n" in text else "\n"
        text = text.replace("\r\n", "\n")
        bad = scalars.NONPRINTABLE.search(text)
        if bad:
            raise YamlError(f"the character {bad.group().encode('unicode_escape').decode()} is not printable; "
                            "write it as an escape inside double quotes", text.count("\n", 0, bad.start()) + 1)
        self.lines = text.split("\n")
        if not self.lines[-1]:
            self.lines.pop()
        self.pos = 0
        self.pending: list[tuple[int, str]] = []
        self.repairs: list[int] = []

    # -- lines ---------------------------------------------------------------------------------------------

    def _peek(self) -> int | None:
        """Return the index of the next content line, setting blank and comment lines aside as pending."""
        while self.pos < len(self.lines):
            line = self.lines[self.pos]
            stripped = line.strip(" ")
            if not stripped:
                self.pending.append((0, ""))
            elif stripped.startswith("#"):
                self.pending.append((len(line) - len(line.lstrip(" ")), stripped))
            elif not line.strip():
                raise YamlError("a whitespace-only line holds a tab", self.pos + 1)
            else:
                return self.pos
            self.pos += 1
        return None

    def _take(self, width: int) -> list:
        """Return the pending lines as offsets from `width`, and clear them."""
        taken = [(offset - width if text else 0, text) for offset, text in self.pending]
        self.pending = []
        return taken

    def _indent(self, index: int) -> int:
        line = self.lines[index]
        width = len(line) - len(line.lstrip(" "))
        if line[width:width + 1] == "\t":
            raise YamlError("tabs cannot indent", index + 1)
        return width

    # -- document ------------------------------------------------------------------------------------------

    def document(self) -> object:
        """Return the document's value, refusing anything left after it."""
        index = self._peek()
        header = _raw(self.pending)
        self.pending = []
        if index is not None and self.lines[index].rstrip() == "---":
            header.append("---")
            self.pos = index + 1
            index = self._peek()
            header += _raw(self.pending)
            self.pending = []
        if index is None:
            return None
        if self.lines[index].startswith(("%", "...", "---")):
            raise YamlError("directives, a second document, and `...` are not supported", index + 1)
        if self._indent(index):
            raise YamlError("the document must start at column zero", index + 1)
        value = self._block(0)
        left = self._peek()
        if left is not None:
            raise YamlError("unexpected content after the document", left + 1)
        value.root = _Root(self.newline, self.repairs, header, _raw(self.pending))
        return value

    def _block(self, minimum: int) -> object:
        """Parse the value that starts at the next content line, if it is indented at least `minimum`."""
        index = self._peek()
        if index is None or self._indent(index) < minimum:
            return None
        width = self._indent(index)
        text = self.lines[index][width:]
        if text == "-" or text.startswith("- "):
            return self._sequence(width)
        if self._split_key(text, index + 1) is not None:
            return self._mapping(width)
        if not width and text[0] in "[{" and text.replace(" ", "") in ("[]", "{}"):
            self.pos = index + 1
            return self._flow(text, index + 1, _Entry())
        raise YamlError("expected `key: value` or `- item`", index + 1)

    # -- mappings and sequences ----------------------------------------------------------------------------

    def _mapping(self, width: int) -> CommentedMap:
        result = CommentedMap()
        result.width = width
        while (index := self._peek()) is not None and self._indent(index) == width:
            text = self.lines[index][width:]
            if text == "-" or text.startswith("- "):
                break
            split = self._split_key(text, index + 1)
            if split is None:
                raise YamlError("expected `key: value`", index + 1)
            key, entry, rest = split
            if key in result:
                raise YamlError(f"duplicate key {key!r}", index + 1)
            entry.lead = self._take(width)
            self.pos = index + 1
            result[key] = self._entry_value(rest, index + 1, width, entry)
            result.entries[key] = entry
        return result

    @staticmethod
    def _split_key(text: str, number: int) -> tuple[str, _Entry, str] | None:
        """Split `key: rest`; return the key, an entry that remembers its spelling, and the rest, or None."""
        entry = _Entry()
        if text[0] in "\"'":
            end = _quote_end(text, number)
            if text[end:end + 1] != ":" or text[end + 1:end + 2] not in ("", " "):
                return None
            entry.style.key_text = text[:end]
            return _quoted(entry.style.key_text, number), entry, text[end + 1:]
        match = _KEY.match(text)
        if (match is None or text[0] in _NOT_KEY_START or text.startswith(("- ", "? ")) or text in ("-", "?")
                or " #" in match.group(1)):
            return None
        key = match.group(1)
        if not isinstance(scalars.resolve(key), str):
            raise YamlError(f"the plain key {key!r} is not a string; quote it", number)
        entry.style.key_text, entry.style.key_gap = key, match.group(2)
        return key, entry, text[match.end(2) + 1:]

    def _entry_value(self, rest: str, number: int, width: int, entry: _Entry) -> object:
        """Return the value of a `key:` line whose text after the colon is `rest`."""
        gap = len(rest) - len(rest.lstrip(" "))
        entry.style.val_gap = " " * gap if gap else " "
        text, entry.comment = _split_comment(rest.strip(" "), number, entry.style.val_gap)
        if text:
            return self._inline(text, number, width, entry)
        following = self._peek()
        if following is not None and self._indent(following) == width:
            first = self.lines[following][width:]
            if first == "-" or first.startswith("- "):
                entry.style.step = 0
                return self._sequence(width)
        value = self._block(width + 1)
        if value is None:
            entry.raw, entry.value = "", None
        else:
            entry.style.step = value.width - width
        return value

    def _sequence(self, width: int) -> CommentedSeq:
        result = CommentedSeq()
        result.width = width
        while (index := self._peek()) is not None and self._indent(index) == width:
            text = self.lines[index][width:]
            if text != "-" and not text.startswith("- "):
                break
            entry = _Entry(lead=self._take(width))
            body = text[1:].lstrip(" ")
            self.pos = index + 1
            if not body or body.startswith("#"):
                entry.style.inline = False
                entry.comment = _split_comment(body, index + 1, " ")[1]
                value = self._block(width + 1)
                if value is None:
                    entry.raw, entry.value = "", None
                else:
                    entry.style.step = value.width - width
            elif self._split_key(body, index + 1) is not None:
                entry.style.gap = len(text) - 1 - len(body)
                self.lines[index] = " " * (width + 1 + entry.style.gap) + body
                self.pos = index
                value = self._mapping(width + 1 + entry.style.gap)
            else:
                inner, entry.comment = _split_comment(body, index + 1, " ")
                value = self._inline(inner, index + 1, width, entry)
            if isinstance(value, CommentedSeq) and value:
                raise YamlError("a sequence directly inside a sequence item is not supported", index + 1)
            result.append(value)
            if isinstance(value, CommentedMap):
                value.entry = entry
            result.items_info.append(None if isinstance(value, CommentedMap) else entry)
        return result

    # -- scalars -------------------------------------------------------------------------------------------

    def _inline(self, text: str, number: int, parent: int, entry: _Entry) -> object:
        """Return the value of the inline text of an entry: a scalar, a flow collection, or a block scalar."""
        header = _BLOCK_HEADER.fullmatch(text)
        if header:
            return self._block_scalar(header.group(1), header.group(2), number, parent, entry, text)
        if text[0] in "|>":
            raise YamlError("an indentation indicator on a block scalar is not supported", number)
        if text[0] in "[{":
            return self._flow(text, number, entry)
        entry.raw = text
        entry.value = _scalar(text, number)
        return entry.value

    def _flow(self, text: str, number: int, entry: _Entry) -> object:
        """Parse a flow collection that fills `text`; an empty one is kept, any other is repaired to block style."""
        try:
            value = parse_flow(text, CommentedMap, CommentedSeq)
        except FlowError as error:
            raise YamlError(str(error), number) from error
        if text in ("[]", "{}"):
            entry.raw, entry.value = text, value
        else:
            self.repairs.append(number)
        return value

    def _block_scalar(self, style: str, chomp: str, number: int, parent: int, entry: _Entry, header: str) -> str:
        """Read the lines of a literal or folded block scalar that follow its header."""
        body: list[str] = []
        indent: int | None = None
        index = last = self.pos
        while index < len(self.lines):
            line = self.lines[index]
            if not line.strip(" "):
                if line.strip() or len(line) > (indent if indent is not None else 0):
                    raise YamlError("a whitespace-only line inside a block scalar holds a tab or more spaces than "
                                    "the block's indentation", index + 1)
                body.append("")
            else:
                width = len(line) - len(line.lstrip(" "))
                if width <= parent if indent is None else width < indent:
                    break
                indent = width if indent is None else indent
                body.append(line[indent:])
                last = index + 1
            index += 1
        content = body[:last - self.pos]
        if not content:
            raise YamlError("an empty block scalar", number)
        trailing = len(body) - len(content)
        entry.block, entry.style.block_step, entry.raw = list(content), (indent or 0) - parent, header
        self.pos = last
        if chomp == "+":
            entry.block.extend([""] * trailing)
            self.pos = index
        text = _fold(content) if style == ">" else "\n".join(content)
        text += {"": "\n", "-": "", "+": "\n" + "\n" * trailing}[chomp]
        entry.value = text
        return text


def _quote_end(text: str, number: int) -> int:
    """Return the index just past the closing quote of the quoted scalar that starts text."""
    try:
        return flow_quote_end(text)
    except FlowError as error:
        raise YamlError("unterminated quoted scalar; use a block scalar for text over several lines",
                        number) from error


def _quoted(text: str, number: int) -> str:
    try:
        return scalars.unescape(text[1:-1]) if text[0] == '"' else text[1:-1].replace("''", "'")
    except scalars.ScalarError as error:
        raise YamlError(str(error), number) from error


def _split_comment(text: str, number: int, lead_gap: str) -> tuple[str, tuple[str, str] | None]:
    """Split the text of an entry into its value and its trailing comment, leaving quoted scalars whole.

    A comment with no value before it takes `lead_gap` as its gap.
    """
    if not text:
        return "", None
    if text[0] == "#":
        return "", (lead_gap, text)
    if text[0] in "\"'":
        end = _quote_end(text, number)
    elif text[0] in "[{":
        try:
            end = flow_end(text)
        except FlowError as error:
            raise YamlError(str(error), number) from error
    else:
        cut = re.search(r"[ \t]+#", text)
        end = cut.start() if cut else len(text)
    tail = text[end:]
    stripped = tail.lstrip(" \t")
    if stripped and not stripped.startswith("#"):
        raise YamlError("text after a quoted scalar or flow collection", number)
    return text[:end], (tail[:len(tail) - len(stripped)], stripped) if stripped else None


def _scalar(text: str, number: int) -> object:
    """Return the Python value of one inline scalar."""
    first = text[0]
    if first in "\"'":
        return _quoted(text, number)
    if text[:2] in ("- ", "? ") or text in ("-", "?"):
        raise YamlError("a sequence directly inside a sequence item or an explicit key is not supported", number)
    if first in "&*!%@`":
        raise YamlError(f"`{first}` (an anchor, alias, tag, directive, explicit key, or reserved indicator) "
                        "is not supported", number)
    if first in ",]}":
        raise YamlError(f"a plain scalar cannot start with `{first}`", number)
    if ": " in text or text.endswith(":"):
        raise YamlError("a plain scalar cannot hold `: `; quote it", number)
    return scalars.resolve(text)


def _fold(lines: list[str]) -> str:
    """Return the text of a folded block scalar's lines: line breaks between ordinary lines become spaces."""
    out = ""
    blanks = 0
    previous: str | None = None
    for line in lines:
        if not line:
            blanks += 1
            continue
        if previous is None:
            out = "\n" * blanks + line
        else:
            more = line[0] in " \t" or previous[0] in " \t"
            out += "\n" * (blanks + 1) if more else "\n" * blanks if blanks else " "
            out += line
        previous, blanks = line, 0
    return out


class _Writer:
    """Emits lines for a value, reusing the layout of what was read where the value is unchanged."""

    def __init__(self) -> None:
        self.seq_step = 2

    def container(self, value: dict | list | tuple, indent: int) -> list[str]:
        """Return the lines of a container whose entries sit at `indent`."""
        return self._mapping(value, indent) if isinstance(value, dict) else self._sequence(value, indent)

    @staticmethod
    def _lead(entry: _Entry | None, indent: int) -> list[str]:
        if entry is None:
            return []
        return [" " * max(indent + offset, 0) + text if text else "" for offset, text in entry.lead]

    def _mapping(self, value: dict, indent: int) -> list[str]:
        lines: list[str] = []
        known = getattr(value, "entries", {})
        for key, item in value.items():
            if not isinstance(key, str):
                raise YamlError(f"mapping keys must be strings, not {key!r}")
            entry = known.get(key)
            lines.extend(self._lead(entry, indent))
            kept = entry is not None and entry.style.key_text is not None and _key_same(entry.style.key_text, key)
            token = entry.style.key_text if kept else scalars.quote(key)
            gap = entry.style.key_gap if kept else ""
            lines.extend(self._entry(" " * indent + token + gap + ":", item, indent, entry))
        return lines

    def _sequence(self, value: list | tuple, indent: int) -> list[str]:
        lines: list[str] = []
        known = getattr(value, "items_info", [])
        for position, item in enumerate(value):
            if isinstance(item, (dict, list, tuple)) and item:
                entry = getattr(item, "entry", None)
                lines.extend(self._lead(entry, indent))
                lines.extend(self._item(item, indent, entry))
                continue
            entry = known[position] if position < len(known) else None
            entry = entry if entry is not None and _same(entry.value, item) else None
            lines.extend(self._lead(entry, indent))
            lines.extend(self._entry(" " * indent + "-", item, indent, entry))
        return lines

    def _item(self, item: dict | list | tuple, indent: int, entry: _Entry | None) -> list[str]:
        if not isinstance(item, dict):
            raise YamlError("a sequence directly inside a sequence item cannot be written")
        if entry is not None and not entry.style.inline:
            return [" " * indent + "-" + _trail(entry), *self._mapping(item, indent + (entry.style.step or 2))]
        gap = entry.style.gap if entry else 1
        inner = self._mapping(item, indent + 1 + gap)
        first = next(index for index, line in enumerate(inner) if line.strip() and not line.lstrip().startswith("#"))
        return [*inner[:first], " " * indent + "-" + " " * gap + inner[first].lstrip(" "), *inner[first + 1:]]

    def _entry(self, head: str, value: object, indent: int, entry: _Entry | None) -> list[str]:
        """Return the lines of `head` (`key:` or `-`) holding value."""
        gap = entry.style.val_gap if entry else " "
        comment = _trail(entry)
        if isinstance(value, (dict, list, tuple)) and value:
            step = entry.style.step if entry is not None else None
            if isinstance(value, dict):
                return [head + comment, *self._mapping(value, indent + (step or 2))]
            if step is not None:
                self.seq_step = step
            return [head + comment, *self._sequence(value, indent + self.seq_step)]
        if isinstance(value, str) and entry is not None and entry.block is not None and entry.value == value:
            body = [" " * (indent + entry.style.block_step) + row if row else "" for row in entry.block]
            return [f"{head}{gap}{entry.raw}{comment}", *body]
        if isinstance(value, str) and scalars.literal_ok(value):
            marker = "|" if value.endswith("\n") else "|-"
            rows = value.removesuffix("\n").split("\n")
            return [f"{head} {marker}{comment}", *(" " * (indent + 2) + row if row else "" for row in rows)]
        kept = entry is not None and entry.raw is not None and entry.block is None and _same(entry.value, value)
        text = entry.raw if kept else _inline(value)
        return [f"{head}{gap if text else ''}{text}{comment}"]


def _key_same(token: str, key: str) -> bool:
    return (_quoted(token, 0) if token[0] in "\"'" else token) == key


def _trail(entry: _Entry | None) -> str:
    return f"{entry.comment[0]}{entry.comment[1]}" if entry is not None and entry.comment else ""


def _inline(value: object) -> str:
    """Return the one-line form of a scalar or empty container."""
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        return scalars.number_text(value)
    if isinstance(value, str):
        return scalars.quote(value)
    if isinstance(value, (dict, list, tuple)) and not value:
        return "{}" if isinstance(value, dict) else "[]"
    raise YamlError(f"cannot write a value of type {type(value).__name__}")
