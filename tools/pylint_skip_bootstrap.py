"""Pylint plugin: the duplicate-code check skips the generated entry bootstrap block of a tool.

Satisfies owner ruling OQ-LINT-2 (one narrow setting so R0801 skips only the marked generated block, with no
inline disable and no repository-wide raise of `min-similarity-lines`) and R-PKG-004 (the block is the one
generated copy of shared code; docs/specs/packaging.md#one-source-copy-of-shared-code).

The lines from the `# BEGIN agent-fleet entry bootstrap` marker to the `# END agent-fleet entry bootstrap` marker
are blanked before pylint's similarity checker compares files, so a duplicate anywhere else is still reported.
"""

from pylint.checkers import symilar

BEGIN = "# BEGIN agent-fleet entry bootstrap"
END = "# END agent-fleet entry bootstrap"
_ORIGINAL = symilar.stripped_lines


def blank_generated_block(lines):
    """Return the lines with the marked generated block, markers included, replaced by empty lines."""
    inside = False
    result = []
    for line in lines:
        inside = inside or line.startswith(BEGIN)
        result.append("" if inside else line)
        inside = inside and not line.startswith(END)
    return result


def _stripped_lines(lines, *args, **kwargs):
    return _ORIGINAL(blank_generated_block(lines), *args, **kwargs)


def register(_linter):
    """Make the similarity checker read files with the generated block blanked (called by pylint)."""
    symilar.stripped_lines = _stripped_lines
