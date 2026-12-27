"""Stored times and the compact time in ids and file names.

Satisfies R-FMT-014 (ISO 8601, the host's local offset, to the second, never `Z`), R-FMT-035 (compact local
time `YYYYMMDDTHHMMSS+HHMM`, `-<n>` from `-2` when the second is taken), R-FMT-016 and R-FMT-017 (a time is read from
a field, so nothing here reads the compact form back).
"""

from __future__ import annotations

from collections.abc import Container
from datetime import datetime, timedelta, timezone, tzinfo

from .errors import FleetError


def now_datetime() -> datetime:
    """Return the current instant as a timezone-aware datetime."""
    return datetime.now().astimezone()


def format_instant(moment: datetime, offset: tzinfo | timedelta | None = None) -> str:
    """Return moment to the second, such as `2026-12-27T15:04:05-05:00`.

    The offset is the host's local one, or `offset` (a timezone or a timedelta from UTC) when a tool writes its
    root's offset.
    """
    if moment.tzinfo is None:
        raise ValueError("an instant needs a timezone offset")
    zone = timezone(offset) if isinstance(offset, timedelta) else offset
    return moment.astimezone(zone).isoformat(timespec="seconds")


def now() -> str:
    """Return the current instant in the stored form."""
    return format_instant(now_datetime())


def parse(text: str) -> datetime:
    """Return the aware datetime in an ISO 8601 text; a time without an offset is refused with `time_invalid`."""
    try:
        moment = datetime.fromisoformat(text)
    except (TypeError, ValueError) as error:
        raise FleetError("time_invalid", f"{text!r} is not an ISO 8601 time", subject=text) from error
    if moment.tzinfo is None:
        raise FleetError("time_invalid", f"{text!r} has no timezone offset", subject=text)
    return moment


def compact_local(moment: datetime) -> str:
    """Return moment as `YYYYMMDDTHHMMSS+HHMM` in the host's local offset."""
    return moment.astimezone().strftime("%Y%m%dT%H%M%S%z")


def unique_compact(moment: datetime, taken: Container[str]) -> str:
    """Return the compact time, or the compact time with `-2`, `-3`, ... when `taken` already holds it."""
    base = compact_local(moment)
    candidate, number = base, 1
    while candidate in taken:
        number += 1
        candidate = f"{base}-{number}"
    return candidate
