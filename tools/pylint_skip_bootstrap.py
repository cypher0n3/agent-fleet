"""Pylint plugin: the duplicate-code check skips the generated entry bootstrap block of a tool.

Satisfies owner ruling OQ-LINT-2 (one narrow setting so R0801 skips only the marked generated block, with no
inline disable and no repository-wide raise of `min-similarity-lines`).

The lines from the BEGIN marker to the END marker are blanked before pylint's similarity checker compares
files, so a duplicate anywhere else is still reported. The markers are the ones that `scripts/sync_bootstrap.py`
writes around the block generated from `agent-fleet-lib/assets/entry_bootstrap.py`. They must match the
markers of the bootstrap generator (unit G04); change both together.
"""

from pylint.checkers import symilar

BEGIN = "# BEGIN agent-fleet entry bootstrap (generated from agent-fleet-lib/assets/entry_bootstrap.py; do not edit)"
END = "# END agent-fleet entry bootstrap"

_ORIGINAL = symilar.stripped_lines


def blank_generated_block(lines):
    """Return the lines with each complete generated block, markers included, replaced by empty lines.

    A block is a line equal to the full BEGIN marker and a later line equal to the END marker. A BEGIN with
    no END after it blanks nothing, so the rest of the file is still compared.

    pre: lines is a list of strings
    post: len(__return__) == len(lines)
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
    """Make the similarity checker read files with the generated block blanked (called by pylint).

    pre: pylint is loading this plugin
    post: symilar.stripped_lines blanks the generated block before it strips lines
    """
    symilar.stripped_lines = _stripped_lines
