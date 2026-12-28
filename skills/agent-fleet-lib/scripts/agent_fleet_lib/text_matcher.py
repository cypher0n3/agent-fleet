"""The rg-style text matcher that fleet search uses.

Satisfies R-KEEP-003 (the rg-style switches `-e -F -i -s -S -w -x -v -U`, smart case by default),
R-OUT-008 (a bad pattern is the error `pattern_invalid`).
"""

from __future__ import annotations

import argparse
import re
from dataclasses import dataclass

from .errors import FleetError

CASE_MODES = ("smart", "ignore", "sensitive")
SEARCH_HELP = ("Regular expression (Python re) to find, ignoring case when it has no capital letter; repeat it "
               "for any of several")
_ESCAPE = re.compile(r"\\.", re.DOTALL)


@dataclass(frozen=True)
class Options:
    """One field per rg switch: -e patterns, -F, -i/-s/-S, -w, -x, -v, -U."""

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
    """Return whether the options match without regard to case: -i, or smart case with no capital in the patterns.

    A regex escape such as `\\W` is not a capital letter, so smart case reads the patterns without their escapes.
    """
    if options.case != "smart":
        return options.case == "ignore"
    shown = options.patterns if options.fixed else [_ESCAPE.sub("", pattern) for pattern in options.patterns]
    return not any(char.isupper() for pattern in shown for char in pattern)


def _compile(options: Options) -> re.Pattern[str]:
    if not options.patterns:
        raise FleetError("pattern_invalid", "no pattern given")
    if options.case not in CASE_MODES:
        raise FleetError("pattern_invalid", f"unknown case mode {options.case!r}", subject=options.case,
                         allowed=list(CASE_MODES))
    flags = re.MULTILINE | (re.IGNORECASE if ignores_case(options) else 0)
    parts = []
    for pattern in options.patterns:
        part = re.escape(pattern) if options.fixed else pattern
        try:
            re.compile(part, flags)
        except re.error as error:
            raise FleetError("pattern_invalid", f"invalid pattern {pattern!r}: {error}", subject=pattern) from error
        parts.append(f"(?:{part})")
    body = "|".join(parts)
    if options.word:
        body = rf"(?<!\w)(?:{body})(?!\w)"
    if options.line:
        body = rf"^(?:{body})$"
    return re.compile(body, flags)


class Matcher:
    """Matches texts against options; it holds only the compiled expression."""

    def __init__(self, options: Options) -> None:
        self.options = options
        self._regex = _compile(options)

    def find(self, text: str) -> list[Match]:
        """Return every match in text, in order, ignoring -v; without -U each line is searched alone."""
        if self.options.multiline:
            return [Match(text.count("\n", 0, hit.start()) + 1,
                          text.count("\n", 0, max(hit.start(), hit.end() - 1)) + 1)
                    for hit in self._regex.finditer(text)]
        return [Match(number, number) for number, row in enumerate(text.split("\n"), 1)
                for _ in self._regex.finditer(row)]

    def accepts(self, text: str) -> bool:
        """Return whether text is wanted: it holds a match, or with -v it holds none."""
        return bool(self.find(text)) != self.options.invert

    def lines(self, text: str, context: int = 0) -> list[Line]:
        """Return the matched lines of text with `context` lines around each; none under -v."""
        if self.options.invert:
            return []
        matched = {number for hit in self.find(text) for number in range(hit.first, hit.last + 1)}
        shown = {number for found in matched for number in range(found - context, found + context + 1)}
        rows = text.split("\n")
        return [Line(number, rows[number - 1], number in matched) for number in sorted(shown)
                if 1 <= number <= len(rows)]


def add_arguments(parser: argparse.ArgumentParser, names: tuple[str, ...] = ("--search", "-e", "--regexp"),
                  help_text: str = SEARCH_HELP) -> None:
    """Add the pattern switch under `names`, stored as `search`, and the rg matching switches to parser."""
    parser.add_argument(*names, dest="search", action="append", metavar="PATTERN", help=help_text)
    parser.add_argument("-F", "--fixed-strings", action="store_true", help="Read each pattern as plain text")
    parser.add_argument("-i", "--ignore-case", dest="case", action="store_const", const="ignore", help="Ignore case")
    parser.add_argument("-s", "--case-sensitive", dest="case", action="store_const", const="sensitive",
                        help="Match case")
    parser.add_argument("-S", "--smart-case", dest="case", action="store_const", const="smart",
                        help="Ignore case unless a pattern has a capital letter (the default)")
    parser.add_argument("-w", "--word-regexp", action="store_true", help="Match only whole words")
    parser.add_argument("-x", "--line-regexp", action="store_true", help="Match only whole lines")
    parser.add_argument("-v", "--invert-match", action="store_true", help="Select the items that match no pattern")
    parser.add_argument("-U", "--multiline", action="store_true", help="Let a match span lines")


def from_args(args: argparse.Namespace, extra: tuple[str, ...] = ()) -> Matcher | None:
    """Return the matcher the parsed switches ask for, or None when no pattern was given.

    `extra` holds patterns the tool took another way, such as a positional one.
    """
    patterns = (*extra, *(args.search or ()))
    if not patterns:
        return None
    return Matcher(Options(patterns, args.fixed_strings, args.case or "smart", args.word_regexp, args.line_regexp,
                           args.invert_match, args.multiline))
