"""Stored times: seconds since the epoch in code, ISO 8601 with the local offset in files (R-FMT-014)."""

from __future__ import annotations

from datetime import datetime

from agent_fleet_lib import time_forms


def moment(seconds: float) -> datetime:
    """Return the aware local datetime of `seconds` since the epoch."""
    return datetime.fromtimestamp(seconds).astimezone()


def instant(seconds: float) -> str:
    """Return `seconds` as a stored instant, such as `2026-12-27T15:04:05-05:00`."""
    return time_forms.format_instant(moment(seconds))


def seconds_of(text: str) -> float:
    """Return the seconds since the epoch of a stored instant."""
    return time_forms.parse(text).timestamp()
