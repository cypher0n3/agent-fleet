"""Times given to the task tool: read the accepted forms, store the local-offset form, refuse impossible ones.

Satisfies R-FMT-014 (a stored instant is ISO 8601 in the host's local offset, to the second), R-TODOS-110 and
R-TODOS-112 (a backdated time may not be in the future or earlier than the task's last recorded time; a day
without a time is the start of that day), R-TODOS-042 (a due date is a real `YYYY-MM-DD` date).
"""

from __future__ import annotations

from datetime import date, datetime

from agent_fleet_lib import time_forms

from .problems import refuse

DATE_LENGTH = 10


def read_instant(text: str) -> datetime:
    """Return the aware time that text names; a time with no offset is the host's local time."""
    try:
        moment = datetime.fromisoformat(text.strip())
    except ValueError as error:
        raise refuse("time_invalid", f"{text!r} is not a time; write it as 2026-12-27T15:04:05-05:00 or 2026-12-27",
                     subject=text) from error
    return moment if moment.tzinfo else moment.astimezone()


def stored_form(text: str) -> str:
    """Return the stored form of the time in text."""
    return time_forms.format_instant(read_instant(text))


def check_past(moment: datetime, now: datetime, earliest: str | None, subject: object) -> str:
    """Return the stored form of a backdated moment, refusing the future and a time before `earliest`."""
    if moment > now:
        raise refuse("time_invalid", f"{time_forms.format_instant(moment)} is in the future", subject=subject)
    if earliest is not None and moment < time_forms.parse(earliest):
        raise refuse("time_invalid", f"{time_forms.format_instant(moment)} is earlier than the recorded {earliest}",
                     subject=subject)
    return time_forms.format_instant(moment)


def check_due(value: str) -> str:
    """Return value when it is a real calendar date in `YYYY-MM-DD` form."""
    try:
        valid = len(value) == DATE_LENGTH and date.fromisoformat(value).isoformat() == value
    except ValueError:
        valid = False
    if not valid:
        raise refuse("field_invalid", f"{value!r} is not a calendar date; write it as YYYY-MM-DD", subject="due")
    return value
