"""Times typed on the command line: timestamps, dates, and durations.

Satisfies R-FMT-014 (every stored time is local-offset ISO 8601, so every accepted form is converted to it),
R-FLEET-081 (common timestamp forms are accepted), R-FLEET-121 (`--since` and `--until` take a timestamp, a date,
or a duration ago), R-FLEET-240 (`--at` backdates, and a future time is refused), R-STATE-052 (`revisit_at`
takes a timestamp or a duration from now), R-OUT-008 (a bad value is a retryable `time_invalid` error that
shows the accepted forms).

A missing zone is read as the host's local zone, because the stored form is local; a bare date is the start
of that local day.
"""

from __future__ import annotations

import re
from datetime import date, datetime, time, timedelta, timezone, tzinfo

from agent_fleet_lib.errors import FleetError

FORMS = "YYYY-MM-DD[ T]HH:MM[:SS][Z|+HH:MM|+HHMM|+HH], a date YYYY-MM-DD, or a duration such as 90m, 24h, 7d"
_STAMP = re.compile(r"(\d{4})-(\d{2})-(\d{2})(?:[Tt ](\d{2}):(\d{2})(?::(\d{2}))?(?:\.\d{1,9})?)?"
                    r"\s*(Z|z|[+-]\d{2}(?::?\d{2})?)?")
_DURATION = re.compile(r"(\d+)\s*([smhdw])", re.IGNORECASE)
_UNITS = {"s": 1, "m": 60, "h": 3600, "d": 86400, "w": 604800}


def invalid(text: object) -> FleetError:
    """Return the retryable error for a time that no accepted form reads."""
    return FleetError("time_invalid", f"{text!r} is not a time; use {FORMS}", subject=text,
                      accepted=FORMS)


def duration(text: str) -> timedelta | None:
    """Return the length a duration such as `24h` names, or None when the text is not a duration."""
    found = _DURATION.fullmatch(text.strip())
    return timedelta(seconds=int(found.group(1)) * _UNITS[found.group(2).lower()]) if found else None


def _zone(text: str | None, local: tzinfo) -> tzinfo:
    if text is None:
        return local
    if text in ("Z", "z"):
        return timezone.utc
    digits = text[1:].replace(":", "")
    offset = timedelta(hours=int(digits[:2]), minutes=int(digits[2:] or 0))
    return timezone(-offset if text[0] == "-" else offset)


def moment(text: str, local: tzinfo) -> tuple[datetime, bool]:
    """Return the instant a timestamp or date names, and whether the text was only a date."""
    found = _STAMP.fullmatch(text.strip())
    if not found:
        raise invalid(text)
    year, month, day, hour, minute, second, zone = found.groups()
    try:
        stamp = datetime.combine(date(int(year), int(month), int(day)),
                                 time(int(hour or 0), int(minute or 0), int(second or 0)), _zone(zone, local))
    except ValueError as error:
        raise invalid(text) from error
    return stamp, hour is None


def parse(text: str, now: datetime) -> datetime:
    """Return the instant for a timestamp, a date, or a duration counted forward from `now`."""
    length = duration(text)
    return now + length if length is not None else moment(text, now.tzinfo or timezone.utc)[0]


def parse_past(text: str, now: datetime, *, end_of_day: bool = False) -> datetime:
    """Return the instant for a timestamp, a date, or a duration counted back from `now`.

    A bare date is the start of its day, or the last second of it with `end_of_day`.
    """
    length = duration(text)
    if length is not None:
        return now - length
    stamp, only_date = moment(text, now.tzinfo or timezone.utc)
    return stamp + timedelta(days=1, seconds=-1) if only_date and end_of_day else stamp
