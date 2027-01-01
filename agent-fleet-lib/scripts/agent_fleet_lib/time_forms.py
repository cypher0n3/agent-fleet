"""Stored instants, and the input forms a timestamp accepts.

Satisfies R-LIB-012 (one date-and-time form, stored once, read from a timestamp field). The stored form is
ISO 8601 with the host's local offset and whole seconds, such as 2026-12-27T15:04:05-05:00: never Z, never a
fraction. `now` makes that form. `parse` reads the input forms of `parse_timestamp` and returns the same form
in the host's local offset. An id or a file name may hold the compact form; nothing here reads that form back.
"""

from __future__ import annotations

import re
import unicodedata
from datetime import datetime, timezone
from typing import NamedTuple

ACCEPTED_FORM = "YYYY-MM-DDTHH:MM[:SS[.fraction]][Z|+HH:MM|-HH:MM|+HHMM|+HH]"
_CANONICAL = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}[+-]\d{2}:\d{2}$")
_MINUTE_FRACTION = re.compile(r"\d{2}:\d{2}[.,]\d")
_INPUT = re.compile(
    r"""
    ^
    (?P<date>\d{4}-\d{2}-\d{2})
    (?:
        (?P<sep>[Tt ])
        (?P<clock>\d{2}:\d{2}(?::\d{2}(?:\.\d{1,9})?)?)
        (?P<zone>Z|z|[+-]\d{2}(?::?\d{2})?)?
    )?
    $
    """,
    re.VERBOSE,
)


class Parsed(NamedTuple):
    """A stored instant and the defaulted note a non-canonical input produced."""

    instant: str
    note: dict[str, str] | None


def _usage(text: str, reason: str) -> ValueError:
    """Return a usage error that names the accepted timestamp form."""
    return ValueError(f"{text!r} {reason}; the accepted form is {ACCEPTED_FORM}")


def _colon_zone(zone: str | None) -> str:
    """Return `zone` as ±HH:MM. Z is UTC. None means the input wrote no zone."""
    if zone is None:
        return ""
    if zone in ("Z", "z"):
        return "+00:00"
    body = zone[1:].replace(":", "")
    return f"{zone[0]}{body[:2]}:{body[2:] or '00'}"


def _normalized(stripped: str) -> str | None:
    """Return an ISO text `datetime.fromisoformat` accepts, or None when `stripped` has no time."""
    match = _INPUT.fullmatch(stripped)
    if match and match.group("sep"):
        clock = match.group("clock").split(".")[0]
        return f"{match.group('date')}T{clock}{_colon_zone(match.group('zone'))}"
    if _MINUTE_FRACTION.search(stripped):
        return None
    if "T" in stripped or "t" in stripped or " " in stripped:
        return stripped
    return None


def _from_iso(text: str) -> datetime:
    """Return `datetime.fromisoformat(text)`, which raises ValueError for a text it does not read.

    NFC leaves every text that `fromisoformat` accepts unchanged; the call hands the C reader a concrete `str`,
    which CrossHair's symbolic strings are not.
    """
    return datetime.fromisoformat(unicodedata.normalize("NFC", text))


def _aware(moment: datetime) -> datetime:
    """Return moment with a UTC offset when it had none, and with no fraction of a second."""
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.replace(microsecond=0)


def _to_local(moment: datetime, text: str) -> str:
    """Return moment in the host's local offset to the second.

    Refuses an instant whose UTC or local form is outside years 1 through 9999, and one whose local offset
    has a seconds part (a historical mean-time offset), because the stored form is exactly ±HH:MM.
    """
    try:
        moment.astimezone(timezone.utc)
        local = moment.astimezone()
        offset = local.utcoffset()
    except (OverflowError, OSError, ValueError):
        raise _usage(text, "is outside years 1 through 9999 in UTC or in the host's zone") from None
    if offset is None or offset.total_seconds() % 60:
        raise _usage(text, "has a local offset that is not a whole number of minutes on this host")
    return local.isoformat(timespec="seconds")


def now() -> str:
    """Return the current instant in the stored form: the host's local offset, to the whole second.

    pre: True
    post: _CANONICAL.fullmatch(__return__) is not None
    """
    return _to_local(datetime.now().astimezone(), "now")


def is_stored(text: str) -> bool:
    """Return whether ``text`` is exactly the stored form of a real instant, such as 2026-12-27T15:04:05-05:00.

    pre: isinstance(text, str)
    post: isinstance(__return__, bool)
    """
    if _CANONICAL.fullmatch(text) is None:
        return False
    try:
        _from_iso(text)
    except ValueError:
        return False
    return True


def parse(text: str) -> Parsed:
    """Return the stored form of one input time, and a defaulted note when the input is not canonical.

    Whitespace around the input is ignored. A missing zone is UTC. A fraction of a second is dropped. A date
    alone, an impossible value, an instant outside years 1 through 9999 (in UTC or locally), or a local offset
    that is not whole minutes is a usage error naming the accepted form. A note is returned whenever the stored
    text differs from the input text.

    pre: isinstance(text, str)
    post: _CANONICAL.fullmatch(__return__.instant) is not None
    raises: ValueError
    """
    stripped = text.strip()
    normalized = _normalized(stripped)
    if normalized is None:
        raise _usage(text, "is not a timestamp")
    try:
        moment = _from_iso(normalized)
    except ValueError:
        raise _usage(text, "is not a timestamp") from None
    stored = _to_local(_aware(moment), text)
    if text == stored:
        return Parsed(stored, None)
    return Parsed(stored, {"code": "defaulted", "from": text, "to": stored})
