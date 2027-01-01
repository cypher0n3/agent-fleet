"""Stored instants, and the input forms a timestamp accepts.

Satisfies R-LIB-012 (one date-and-time form, stored once, read from a timestamp field). The stored form is
ISO 8601 with the host's local offset and whole seconds, such as 2026-12-27T15:04:05-05:00: never Z, never a
fraction. `now` makes that form. `parse` reads the input forms of `parse_timestamp` and returns the same form
in the host's local offset. An id or a file name may hold the compact form; nothing here reads that form back.
"""

from __future__ import annotations

import re
from collections.abc import Container
from datetime import datetime, timedelta, timezone, tzinfo
from typing import NamedTuple

ACCEPTED_FORM = "YYYY-MM-DDTHH:MM[:SS[.fraction]][Z|+HH:MM|-HH:MM|+HHMM|+HH]"
_CANONICAL = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}[+-]\d{2}:\d{2}$")
_INPUT = re.compile(
    r"""
    ^
    (?P<date>\d{4}-\d{2}-\d{2})
    (?:
        (?P<sep>[Tt ])
        (?P<clock>\d{2}:\d{2}(?::\d{2})?)
        (?:\.(?P<fraction>\d{1,9}))?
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
        return f"{match.group('date')}T{match.group('clock')}{_colon_zone(match.group('zone'))}"
    if "T" in stripped or "t" in stripped or " " in stripped:
        return stripped
    return None


def _aware(moment: datetime) -> datetime:
    """Return moment with a UTC offset when it had none, and with no fraction of a second."""
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.replace(microsecond=0)


def _to_local(moment: datetime, text: str) -> str:
    """Return moment in the host's local offset to the second, or raise when its UTC year is out of range."""
    try:
        moment.astimezone(timezone.utc)
    except (OverflowError, OSError, ValueError):
        raise _usage(text, "is outside years 1 through 9999") from None
    return moment.astimezone().isoformat(timespec="seconds")


def now() -> str:
    """Return the current instant in the stored form: the host's local offset, to the whole second.

    pre: True
    post: __return__[10] == "T" and "." not in __return__ and "Z" not in __return__
    """
    return format_instant(datetime.now().astimezone())


def format_instant(moment: datetime, offset: tzinfo | timedelta | None = None) -> str:
    """Return `moment` to the second with `offset`, or with the host's local offset when `offset` is None.

    The work log passes its root's zone offset. UTC is `+00:00`, never `Z`.

    pre: isinstance(moment, datetime) and moment.tzinfo is not None and (
        offset is None or isinstance(offset, (tzinfo, timedelta)))
    post: "T" in __return__ and "." not in __return__ and "Z" not in __return__
    """
    if moment.tzinfo is None:
        raise ValueError("an instant needs a timezone offset")
    zone = timezone(offset) if isinstance(offset, timedelta) else offset
    return moment.astimezone(zone).isoformat(timespec="seconds")


def parse(text: str) -> Parsed:
    """Return the stored form of one input time, and a defaulted note when the input is not canonical.

    Whitespace around the input is ignored. A missing zone is UTC. A fraction of a second is dropped. A date
    alone, an impossible value, or a UTC year outside 1 through 9999 is a usage error naming the accepted form.

    pre: isinstance(text, str)
    post: "T" in __return__.instant and "." not in __return__.instant and "Z" not in __return__.instant
    """
    stripped = text.strip()
    normalized = _normalized(stripped)
    if normalized is None:
        raise _usage(text, "is not a timestamp")
    try:
        moment = datetime.fromisoformat(normalized)
    except ValueError:
        raise _usage(text, "is not a timestamp") from None
    stored = _to_local(_aware(moment), text)
    if _CANONICAL.fullmatch(stripped):
        return Parsed(stored, None)
    return Parsed(stored, {"code": "defaulted", "from": text, "to": stored})


def compact_local(moment: datetime) -> str:
    """Return `moment` as `YYYYMMDDTHHMMSS+HHMM` or with a minus, in the host's local offset.

    pre: isinstance(moment, datetime) and moment.tzinfo is not None
    post: len(__return__) == 20 and "T" in __return__
    """
    if moment.tzinfo is None:
        raise ValueError("an instant needs a timezone offset")
    return moment.astimezone().strftime("%Y%m%dT%H%M%S%z")


def unique_compact(moment: datetime, taken: Container[str]) -> str:
    """Return the compact form, or that form plus `-2`, `-3`, ... when `taken` already holds it.

    pre: isinstance(moment, datetime) and moment.tzinfo is not None and isinstance(taken, Container) and not
        isinstance(taken, (str, bytes))
    post: __return__ == compact_local(moment) or __return__.startswith(compact_local(moment) + "-")
    """
    base = compact_local(moment)
    candidate, number = base, 1
    while candidate in taken:
        number += 1
        candidate = f"{base}-{number}"
    return candidate


def read_moment(record: dict) -> str:
    """Return the record's timestamp field. A missing or null time is refused; the name and the id are not read.

    pre: isinstance(record, dict)
    post: __return__ == record["timestamp"]
    """
    value = record["timestamp"] if "timestamp" in record else None
    if not isinstance(value, str):
        raise ValueError(f"a required time is never null; the accepted form is {ACCEPTED_FORM}")
    parse(value)
    return value
