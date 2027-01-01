"""The shared text search.

Satisfies R-WL-008 (search uses the shared matcher). Work-log list and export, and decision-log ``--search``,
match through it. Flags: ``-e -F -i -s -S -w -x -v -U``. Smart case is the default and ignores case when no
pattern has a capital letter; every letter counts as a possible capital except one right after a backslash.
Of ``-i``, ``-s``, and ``-S``, the last one wins. Each pattern is compiled and searched on its own; a
line matches when any pattern matches. A pattern that will not compile is repaired by the closed rules of
``REPAIR_RULES`` (each escapes the broken character), and ``Matcher.notes`` holds one ``repaired`` note for each
repair, for the caller to print; a pattern no rule fixes is named in a usage error. At most 64 patterns of at most 1,000
characters each are taken; a slow pattern the caller wrote is the caller's own choice. Each line is searched
alone unless ``-U`` (the whole text; ``^`` and ``$`` still mean a line edge, and a match covers every line
it touches). ``-w`` wants a non-word character or the text edge on each side. ``-x`` wants the match to cover
a whole line. ``-v`` selects a text that holds no match.

No pattern makes ``from_args`` return None, which is how list applies no filter. An empty pattern list passed
to ``Matcher``, too many or too long patterns, an unknown case mode, or a pattern the rules cannot fix raises
FleetError with the ``usage`` code (exit 2), and its subject names the pattern or mode.
"""

from __future__ import annotations

import argparse
import re
from dataclasses import dataclass

from .errors import FleetError
from .records import note

CASE_MODES = ("smart", "ignore", "sensitive")
DESTS = ("search", "fixed_strings", "case", "word_regexp", "line_regexp", "invert_match", "multiline")
MAX_PATTERNS = 64
MAX_PATTERN_LENGTH = 1000
SEARCH_HELP = ("Regular expression (Python re) to find, ignoring case when it has no capital letter; "
               "repeat it for any of several")
_ESCAPE = re.compile(r"\\.", re.DOTALL)
# The closed repair rules: the message ``re`` gives, the note step, and the characters that may sit at the
# error position. The broken character is escaped and the pattern is compiled again.
REPAIR_RULES = {
    "missing ), unterminated subpattern": ("escape_open_paren", "("),
    "unbalanced parenthesis": ("escape_close_paren", ")"),
    "unterminated character set": ("escape_open_bracket", "["),
    "bad escape (end of pattern)": ("escape_backslash", "\\"),
    "nothing to repeat": ("escape_quantifier", "*+?"),
    "multiple repeat": ("escape_quantifier", "*+?"),
}
_LEADING_FLAGS = re.compile(r"(?:\(\?[aiLmsux]+\))+")


@dataclass(frozen=True)
class Options:
    """One field per switch: -e patterns, -F, -i/-s/-S, -w, -x, -v, -U."""

    patterns: tuple[str, ...] = ()
    fixed: bool = False
    case: str = "smart"
    word: bool = False
    line: bool = False
    invert: bool = False
    multiline: bool = False


@dataclass(frozen=True)
class Match:
    """One match as the 1-based first and last line it covers."""

    first: int
    last: int


@dataclass(frozen=True)
class Line:
    """One numbered line of a text, and whether a match covers it (else it is context)."""

    number: int
    text: str
    matched: bool


def ignores_case(options: Options) -> bool:
    """Return whether the options match without regard to case.

    ``-i`` ignores case, ``-s`` does not, and smart case ignores case when no pattern has a capital letter.
    Every letter of a pattern counts as a possible capital except one right after a backslash; a fixed string
    is read as it is written.

    pre: isinstance(options, Options)
    post: isinstance(__return__, bool)
    """
    if options.case != "smart":
        return options.case == "ignore"
    shown = options.patterns if options.fixed else [_ESCAPE.sub("", pattern) for pattern in options.patterns]
    return not any(char.isupper() for pattern in shown for char in pattern)


def _wrapped(body: str, options: Options) -> str:
    """Wrap a pattern for ``-w`` and ``-x``, keeping its leading inline global flags ahead of the wrapper."""
    lead = _LEADING_FLAGS.match(body)
    flags = lead.group() if lead else ""
    body = body[len(flags):]
    end = "\n" if "x" in flags else ""
    if options.word:
        body = rf"(?<!\w)(?:{body}{end})(?!\w)"
    if options.line:
        body = rf"(?<![^\n])(?:{body}{end})(?![^\n])"
    return flags + body


def _repair(body: str, error: re.error) -> tuple[str, str] | None:
    """Return the pattern with the broken character escaped and the rule's step, or None when no rule fits."""
    rule = REPAIR_RULES.get(error.msg)
    position = error.pos
    if rule is None or position is None or not 0 <= position < len(body) or body[position] not in rule[1]:
        return None
    if rule[0] == "escape_open_paren" and body[position + 1:position + 2] == "?":
        return None
    return body[:position] + "\\" + body[position:], rule[0]


def _compile_one(pattern: str, options: Options, flags: int, switch: str) -> tuple[re.Pattern[str], list[dict]]:
    """Compile one pattern, repairing it by the closed rules, or raise a usage FleetError naming it."""
    body = re.escape(pattern) if options.fixed else pattern
    notes: list[dict] = []
    while True:  # each repair escapes one more character, so the loop ends
        try:
            re.compile(body, flags)
            return re.compile(_wrapped(body, options), flags), notes
        except RecursionError as error:
            raise FleetError("usage", "A pattern is nested too deeply.", subject=pattern) from error
        except re.error as error:
            repaired = _repair(body, error)
            if repaired is None:
                raise FleetError("usage", "A pattern is not valid.", subject=pattern) from error
            notes.append(note("repaired", switch=switch, old=body, new=repaired[0], step=repaired[1]))
            body = repaired[0]


def _compile(options: Options, switch: str) -> tuple[list[re.Pattern[str]], list[dict]]:
    """Compile each pattern of options on its own, with one note per repair, or raise a usage FleetError."""
    if not options.patterns:
        raise FleetError("usage", "No pattern was given.")
    if len(options.patterns) > MAX_PATTERNS:
        raise FleetError("usage", f"At most {MAX_PATTERNS} patterns are taken.", subject=str(len(options.patterns)))
    if options.case not in CASE_MODES:
        raise FleetError("usage", "The case mode is unknown.", subject=options.case or None)
    flags = re.MULTILINE | (re.IGNORECASE if ignores_case(options) else 0)
    compiled: list[re.Pattern[str]] = []
    notes: list[dict] = []
    for pattern in options.patterns:
        if len(pattern) > MAX_PATTERN_LENGTH:
            raise FleetError("usage", f"A pattern is at most {MAX_PATTERN_LENGTH} characters.", subject=pattern)
        regex, repairs = _compile_one(pattern, options, flags, switch)
        compiled.append(regex)
        notes.extend(repairs)
    return compiled, notes


def _span(text: str, hit: re.Match[str]) -> Match:
    """Return the lines a match touches, without counting a trailing newline as a further line."""
    last = max(hit.start(), hit.end() - 1)
    return Match(text.count("\n", 0, hit.start()) + 1, text.count("\n", 0, last) + 1)


class Matcher:
    """Matches texts against options; it holds the options, the compiled expressions, and the repair notes."""

    def __init__(self, options: Options, switch: str = "--search") -> None:
        """Compile options; ``notes`` holds one ``repaired`` note for each repair of a pattern.

        ``switch`` is the switch the caller read the patterns from, and each note names it.

        pre: isinstance(options, Options) and isinstance(switch, str) and bool(switch)
        post: self.options is options and isinstance(self.notes, list)
        raises: FleetError
        """
        self.options = options
        self._regexes, self.notes = _compile(options, switch)

    def find(self, text: str) -> list[Match]:
        """Return every match in text, in order.

        ``-v`` does not apply. Without ``-U`` each line is searched alone and is one match when any pattern
        matches it.

        pre: isinstance(text, str)
        post: all(hit.last >= hit.first >= 1 for hit in __return__)
        """
        if self.options.multiline:
            spans = [_span(text, hit) for regex in self._regexes for hit in regex.finditer(text)]
        else:
            spans = [Match(number, number) for number, row in enumerate(text.split("\n"), 1)
                     for regex in self._regexes if regex.search(row)]
        found: list[Match] = []
        for hit in sorted(spans, key=lambda span: (span.first, span.last)):
            if not found or found[-1] != hit:
                found.append(hit)
        return found

    def accepts(self, text: str) -> bool:
        """Return whether text is wanted: it holds a match, or with ``-v`` it holds none.

        pre: isinstance(text, str)
        post: isinstance(__return__, bool)
        """
        return bool(self.find(text)) != self.options.invert

    def lines(self, text: str, context: int = 0) -> list[Line]:
        """Return the matched lines of text with context lines around each, and none under ``-v``.

        pre: isinstance(text, str) and isinstance(context, int) and context >= 0
        post: all(row.number >= 1 for row in __return__)
        """
        if self.options.invert:
            return []
        matched = {number for hit in self.find(text) for number in range(hit.first, hit.last + 1)}
        shown = {number for found in matched for number in range(found - context, found + context + 1)}
        rows = text.split("\n")
        return [Line(number, rows[number - 1], number in matched) for number in sorted(shown)
                if 1 <= number <= len(rows)]


def add_arguments(parser: argparse.ArgumentParser, names: tuple[str, ...] = ("--search", "-e", "--regexp"),
                  help_text: str = SEARCH_HELP) -> None:
    """Add the pattern switch under names, stored as ``search``, and the other matching switches.

    pre: isinstance(parser, argparse.ArgumentParser) and isinstance(names, tuple) and isinstance(help_text, str)
    post: __return__ is None
    """
    parser.add_argument(*names, dest="search", action="append", metavar="PATTERN", help=help_text)
    parser.add_argument("-F", "--fixed-strings", action="store_true", help="Read each pattern as plain text")
    parser.add_argument("-i", "--ignore-case", dest="case", action="store_const", const="ignore", help="Ignore case")
    parser.add_argument("-s", "--case-sensitive", dest="case", action="store_const", const="sensitive",
                        help="Match case")
    parser.add_argument("-S", "--smart-case", dest="case", action="store_const", const="smart",
                        help="Ignore case unless a pattern has a capital letter (the default)")
    parser.add_argument("-w", "--word-regexp", action="store_true", help="Match only whole words")
    parser.add_argument("-x", "--line-regexp", action="store_true", help="Match only whole lines")
    parser.add_argument("-v", "--invert-match", action="store_true", help="Select the texts that match nothing")
    parser.add_argument("-U", "--multiline", action="store_true", help="Let a match span lines")


def _takes(args: object, extra: object, switch: object) -> bool:
    """Return whether from_args can read these: a parsed namespace with every switch, a tuple, and a name."""
    return (isinstance(args, argparse.Namespace) and isinstance(extra, tuple) and isinstance(switch, str)
            and bool(switch) and all(hasattr(args, name) for name in DESTS))


def from_args(args: argparse.Namespace, extra: tuple[str, ...] = (), switch: str = "--search") -> Matcher | None:
    """Return the matcher the parsed switches ask for, or None when no pattern was given.

    ``extra`` holds patterns the tool took another way, such as a positional one, and those come first.
    ``switch`` is the switch name the notes give for the patterns.

    pre: _takes(args, extra, switch)
    post: __return__ is None or isinstance(__return__, Matcher)
    raises: FleetError
    """
    patterns = (*extra, *(args.search or ()))
    if not patterns:
        return None
    return Matcher(Options(patterns, args.fixed_strings, args.case or "smart", args.word_regexp, args.line_regexp,
                           args.invert_match, args.multiline), switch)
