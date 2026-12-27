"""Deterministic repair of typed input: each fix is exact, never fuzzy, and is noted.

Satisfies R-FLEET-085 (clear intent is fixed and reported), R-FLEET-089 (an escaped line break is a line
break), R-FLEET-077 to R-FLEET-079 (letters and enumerated values are case-folded), R-FMT-029 (an evidence
`where` is a kind and a reference; a typed reference holds a kind and an id), R-OUT-008 and R-OUT-009 (a
refusal that remains is retryable and names the input and the remedy), OQ-05 (repair first, then refuse).
"""

from __future__ import annotations

import re
from collections.abc import Iterable

from agent_fleet_lib.closed_lists import ALL
from agent_fleet_lib.errors import FleetError, remedy

from .session import Session

_ESCAPED_BREAK = re.compile(r"(?<!\\)\\n")
_PANE_WORDS = re.compile(r"(?:herdr\s+)?pane[\s:]+(\S+)", re.IGNORECASE)
_KIND_SPLIT = re.compile(r"([A-Za-z]+)[\s:]\s*(\S.*)")
_URL = re.compile(r"https?://\S+")
DEFAULT_REF_KIND = "task"


def refuse(message: str, subject: object = None, remedies: list[dict] | None = None, **details: object) -> FleetError:
    """Return a retryable `input_invalid` error that names the input and, in `remedies`, the way out."""
    return FleetError("input_invalid", message, subject=subject, remedies=remedies, **details)


def require(value: object, switch: str, example: str) -> None:
    """Refuse, retryably, a missing switch, showing one example value."""
    if not value:
        raise refuse(f"{switch} is needed", switch, [remedy(f"add {switch}", [switch, example])], switch=switch)


def text(session: Session, switch: str, value: str) -> str:
    """Return free text with each escaped `\\n` read as a line break, noting the change."""
    fixed = _ESCAPED_BREAK.sub("\n", value)
    if fixed != value:
        session.note("normalized", switch, value, fixed)
    return fixed


def choice(session: Session, switch: str, value: str, choices: Iterable[str]) -> str:
    """Return the one choice that equals `value`, ignoring case; a value that is none is refused with the list."""
    options = list(choices)
    if value in options:
        return value
    folded = [name for name in options if name.casefold() == value.strip().casefold()]
    if len(folded) != 1:
        raise refuse(f"{switch} {value!r} is not one of {', '.join(options)}", value, switch=switch,
                     candidates=options)
    session.note("repaired", switch, value, folded[0], "case_fold")
    return folded[0]


def letter(session: Session, switch: str, value: str) -> str:
    """Return a card letter, upper-cased, from a letter or a `<log-id>:<letter>` citation of this log."""
    given = value.strip()
    prefix, separator, rest = given.rpartition(":")
    if separator and prefix != session.log_id:
        raise FleetError("log_mismatch", f"{given!r} cites log {prefix!r}, not {session.log_id!r}", subject=given,
                         switch=switch)
    name = (rest if separator else given).upper()
    if not re.fullmatch(r"[A-Z]+", name):
        raise refuse(f"{switch} {given!r} is not a card letter such as A or {session.log_id or 'log'}:A", given,
                     switch=switch)
    if name != value:
        session.note("normalized", switch, value, name)
    return name


def ruling(session: Session, value: str) -> int:
    """Return a ruling number from a number or a `<log-id>:<number>` citation of this log."""
    given = value.strip()
    prefix, separator, rest = given.rpartition(":")
    if separator and prefix != session.log_id:
        raise FleetError("log_mismatch", f"{given!r} cites log {prefix!r}, not {session.log_id!r}", subject=given,
                         switch="--ruling")
    if not rest.isdigit():
        raise refuse(f"--ruling {given!r} is not a ruling number such as 12 or {session.log_id or 'log'}:12", given)
    if separator:
        session.note("normalized", "--ruling", value, int(rest))
    return int(rest)


def evidence_where(session: Session, value: str) -> dict:
    """Return the `{kind, ref}` record of an evidence place typed as `KIND:REF`, or in a form that is exactly one."""
    kinds = ALL["evidence_kinds"]
    given = value.strip()
    pane = _PANE_WORDS.fullmatch(given)
    found = _KIND_SPLIT.fullmatch(given)
    if _URL.fullmatch(given):
        record = {"kind": "url", "ref": given}
    elif pane:
        record = {"kind": "pane", "ref": pane.group(1)}
    elif found and found.group(1).lower() in kinds:
        record = {"kind": found.group(1).lower(), "ref": found.group(2).strip()}
    else:
        raise refuse(f"--evidence-where {value!r} must be KIND:REF with KIND one of {', '.join(kinds)}", value,
                     [remedy("give the place as KIND:REF", ["--evidence-where", f"{kinds[0]}:REF"])],
                     candidates=list(kinds))
    shown = f"{record['kind']}:{record['ref']}"
    if shown != value:
        session.note("normalized", "--evidence-where", value, shown)
    return record


def reference(session: Session, value: str) -> dict:
    """Return the typed reference `{kind, id}` of `KIND:ID`, or of a bare id, which is a task."""
    given = value.strip()
    kind, separator, ident = given.partition(":")
    kinds = ALL["card_ref_kinds"]
    if separator and kind.lower() in kinds and ident:
        record = {"kind": kind.lower(), "id": ident}
    elif given and not (separator and kind.isalpha() and not ident):
        record = {"kind": DEFAULT_REF_KIND, "id": given}
    else:
        raise refuse(f"--blocks {value!r} must be KIND:ID with KIND one of {', '.join(kinds)}, or a task id", value,
                     candidates=list(kinds))
    shown = f"{record['kind']}:{record['id']}"
    if shown != value:
        session.note("normalized", "--blocks", value, shown)
    return record
