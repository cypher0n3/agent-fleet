"""The text of a message: checked, fitted to its delivery path, and given its sender header.

Satisfies R-FLEET-017 (the header names the sender, the role when known, and the pane, and says it is not the
operator; a reply wanted is marked), R-SEND-014 (a later line that looks like a header is refused where line breaks
are kept), R-SEND-015 (a path that cannot keep line breaks folds them into ` / ` with a note), R-OUT-011 (each
repair of the text is a note), R-FLEET-016 (`--no-header` takes only a slash command), R-FMT-019 (a stored sender is
`name@fleet`), owner ruling OQ-05 (a carriage return becomes a line feed, repaired first and noted).
"""

from __future__ import annotations

import re

from agent_fleet_lib.records import note

from .outcomes import refuse

# A later line that could pose as a sender's header.
HEADER_LOOKALIKE = re.compile(r"\s*\[(agent|operator)", re.IGNORECASE)
# A slash command needs a command token; its free arguments arrive unlabelled.
SLASH_COMMAND = re.compile(r"/[A-Za-z][\w:.-]*( .*)?")
EXTERNAL_ORIGIN = "ext"


def validate(text: str) -> str:
    """Return `text` without its surrounding whitespace; refuse empty text and control characters."""
    stripped = text.strip()
    if not stripped:
        raise refuse("invalid_input", "the message is only whitespace" if text else "the message text is empty")
    if any(not char.isprintable() and char not in " \t\n\r" for char in text):
        raise refuse("invalid_input", "the message contains non-printable characters")
    return stripped


def unify(text: str, notes: list[dict]) -> str:
    """Return `text` with each carriage return read as a line feed, adding a note when one was."""
    unified = text.replace("\r\n", "\n").replace("\r", "\n")
    if unified != text:
        notes.append(note("normalized", switch="text", old="carriage return", new="line feed"))
    return unified


def fit_line_breaks(unified: str, keep: bool, notes: list[dict]) -> str:
    """Return `unified` text ready for its delivery path, adding a note for each repair.

    A path that keeps line breaks refuses a later line that imitates a header; any other path folds the line
    breaks into one line.
    """
    if keep:
        for number, line in enumerate(unified.split("\n")[1:], start=2):
            if HEADER_LOOKALIKE.match(line):
                raise refuse("header_lookalike", f"line {number} of the message starts like a message header "
                                                 "([agent or [operator); only the first line holds the header")
        return unified
    folded = fold_breaks(unified)
    if folded != unified:
        notes.append(note("folded_breaks", switch="text", old="line breaks", new="' / '"))
    return folded


def fold_breaks(text: str) -> str:
    """Return `text` with every line break, and the space around it, read as ` / `."""
    return re.sub(r"[ \t]*\n[ \t]*", " / ", text)


def headerless(text: str) -> str:
    """Return the one slash command line a `--no-header` message may be; anything else is refused."""
    line = text.removesuffix("\n")
    if SLASH_COMMAND.fullmatch(line):
        return line
    raise refuse("no_header_not_slash_command", "--no-header takes only a slash command: '/' then a command name, "
                                                "then optional arguments, such as '/name builder'")


def format_message(text: str, sender: str | None, role: str | None, origin: str | None, reply: bool) -> str:
    """Return `text` behind its header: `[agent name@fleet (role)@origin, not operator, reply wanted] text`.

    `origin` is the sender's pane id, or `ext` for an external caller.
    """
    if not sender or not origin:
        raise refuse("missing_header_part", "the header needs the sender and its pane (HERDR_PANE_ID)")
    if role is not None and not role.isprintable():
        raise refuse("invalid_input", "the configured role must be printable on one header line")
    job = f" ({role})" if role else ""
    wanted = ", reply wanted" if reply else ""
    return f"[agent {sender}{job}@{origin}, not operator{wanted}] {text}"
