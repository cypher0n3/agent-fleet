"""One inert line of text: the renderer for text from herdr, a pane, or the board that goes into a wake or a card.

Satisfies docs/specs/cli-tolerance.md#single-line-text (`one_line(value)` replaces each control character and each
maximal run of line breaks, spaces, and tabs by one space and trims the ends).
"""

from __future__ import annotations

import unicodedata

CONTROL = ("Cc", "Cf", "Zl", "Zp")


def one_line(value: object) -> str:
    """Return `value` as text on one line: control characters and runs of white space become single spaces."""
    text = "".join(" " if unicodedata.category(char) in CONTROL else char for char in str(value))
    return " ".join(text.split())
