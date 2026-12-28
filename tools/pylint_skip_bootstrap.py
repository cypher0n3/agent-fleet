"""Pylint plugin: the duplicate-code check skips the generated entry bootstrap block of a tool.

Satisfies owner ruling OQ-LINT-2 (one narrow setting so R0801 skips only the marked generated block, with no
inline disable and no repository-wide raise of `min-similarity-lines`) and R-PKG-004 (the block is the one
generated copy of shared code; docs/specs/packaging.md#one-source-copy-of-shared-code).

The lines from the BEGIN marker to the END marker of `bootstrap_blocks` (full text, one source) are blanked
before pylint's similarity checker compares files, so a duplicate anywhere else is still reported.
"""

from agent_fleet_lib.bootstrap_blocks import BEGIN, END
from pylint.checkers import symilar

_ORIGINAL = symilar.stripped_lines


def blank_generated_block(lines):
    """Return the lines with each complete generated block, markers included, replaced by empty lines.

    A block is a line equal to the full BEGIN marker of `bootstrap_blocks` and the next line equal to the END
    marker. A BEGIN with no END after it blanks nothing, so the rest of the file is still compared.
    """
    result = list(lines)
    start = None
    for index, line in enumerate(result):
        if line.rstrip() == BEGIN and start is None:
            start = index
        elif line.rstrip() == END and start is not None:
            result[start:index + 1] = [""] * (index + 1 - start)
            start = None
    return result


def _stripped_lines(lines, *args, **kwargs):
    return _ORIGINAL(blank_generated_block(lines), *args, **kwargs)


def register(_linter):
    """Make the similarity checker read files with the generated block blanked (called by pylint)."""
    symilar.stripped_lines = _stripped_lines
