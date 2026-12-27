"""Lettered options and the references that name them.

Satisfies R-FLEET-086 (an answer resolves an option reference and adds an option when the operator chose
something new), R-FLEET-087 (option input is cleaned: a letter prefix is stripped, equal texts collapse),
R-FLEET-085 (each fix is noted), R-FMT-029 (options keep their lettered ids), R-OUT-008 (a reference that names
no option is a retryable refusal that lists the card's options).

A reference is resolved by exact rules and never by closeness: a letter names an option the card holds, a text
names the option whose text equals it ignoring case and surrounding space, and anything else names nothing.
"""

from __future__ import annotations

import re
import string
from dataclasses import dataclass

from agent_fleet_lib.errors import FleetError, remedy

from .fixes import refuse
from .session import Session

MAX_OPTIONS = 26
_PREFIX = re.compile(r"(?:\(\s*([A-Za-z])\s*\)\s*"
                     r"|([A-Za-z])[).:\-](?=\s|$)\s*"
                     r"|option\s+([A-Za-z])(?:[).:\-](?=\s|$)|(?=\s|$))\s*)", re.IGNORECASE)


@dataclass(frozen=True)
class Resolved:
    """The option a reference names: its id, and its text when the reference added it."""

    option: str
    added_text: str | None = None


def split_prefix(value: str) -> tuple[str | None, str]:
    """Return the letter a leading `(b)`, `b)`, `b.`, `option b` prefix names, and the text after it."""
    trimmed = value.strip()
    found = _PREFIX.match(trimmed)
    if not found:
        return None, trimmed
    return next(group for group in found.groups() if group).upper(), trimmed[found.end():].strip()


def same(left: str, right: str) -> bool:
    """Return whether two option texts are equal ignoring case and surrounding space."""
    return left.strip().casefold() == right.strip().casefold()


def clean_texts(session: Session, texts: list[str]) -> list[str]:
    """Return option texts with letter prefixes stripped and equal texts collapsed into the first, noting each fix."""
    cleaned: list[str] = []
    for given in texts:
        letter, rest = split_prefix(given)
        if letter and rest:
            session.note("normalized", "--option", given, rest)
        text = rest if letter and rest else given.strip()
        if any(same(text, kept) for kept in cleaned):
            session.note("dropped", "--option", given, None)
        else:
            cleaned.append(text)
    if len(cleaned) > MAX_OPTIONS:
        raise refuse(f"a card holds at most {MAX_OPTIONS} options; {len(cleaned)} were given", len(cleaned))
    return cleaned


def lettered(texts: list[str]) -> list[dict]:
    """Return the options `A`, `B`, ... for the texts in order."""
    return [{"id": string.ascii_uppercase[index], "text": text} for index, text in enumerate(texts)]


def listing(options: list[dict]) -> str:
    """Return `A (text), B (text)` for an error message."""
    return ", ".join(f"{option['id']} ({option['text']})" for option in options)


def _unknown(options: list[dict], given: str, switch: str) -> FleetError:
    first = options[0]["id"] if options else "A"
    return FleetError("option_unknown", f"{switch} {given!r} names no option; options are {listing(options)}",
                      subject=given, switch=switch, candidates=[o["id"] for o in options],
                      remedies=[remedy(f"name an option by its letter, such as {first}", [switch, first])])


def resolve(session: Session, options: list[dict], given: str, switch: str, *, may_add: bool) -> Resolved:
    """Return the option `given` names, or, with `may_add`, the new option its text would add."""
    letter, rest = split_prefix(given)
    reference = letter if letter and not rest else (rest.upper() if len(rest) == 1 and rest.isalpha() else None)
    text = rest
    ids = [option["id"] for option in options]
    if reference in ids:
        if reference != given:
            session.note("normalized", switch, given, reference)
        return Resolved(reference)
    equal = [option["id"] for option in options if same(option["text"], text)] if text else []
    if len(equal) > 1:
        raise FleetError("option_ambiguous", f"{switch} {given!r} equals the text of options {', '.join(equal)}",
                         subject=given, candidates=equal, switch=switch)
    if equal:
        session.note("normalized", switch, given, equal[0])
        return Resolved(equal[0])
    if reference or not may_add or not text:
        raise _unknown(options, given, switch)
    return add(session, options, text)


def add(session: Session, options: list[dict], text: str) -> Resolved:
    """Return the option that `text` adds after the last id; refuse a card that holds the most."""
    if len(options) >= MAX_OPTIONS:
        raise refuse(f"the card already holds {MAX_OPTIONS} options, so no option can be added", text)
    identifier = string.ascii_uppercase[len(options)]
    session.note("created", "--option", None, f"{identifier}: {text}")
    return Resolved(identifier, text)
