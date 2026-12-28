"""Dates, citations, and where day files are (R-WORKLOG-002, R-WORKLOG-006, R-WORKLOG-007)."""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

from agent_fleet_lib.errors import FleetError, UsageError

_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
_FOLDER = re.compile(r"(?P<month>\d{4}-\d{2})-(?P<code>[a-z0-9]+)")
_CITATION = re.compile(r"(?:(?P<day>[^:]+):)?(?P<number>[1-9][0-9]*)")


@dataclass(frozen=True)
class Day:
    """A date, and the zone code of its folder when one was named."""

    date: date
    code: str | None = None

    def __str__(self) -> str:
        return self.date.isoformat() + (f"@{self.code}" if self.code else "")


@dataclass(frozen=True)
class Citation:
    """One entry: its day and its number in that day's file."""

    day: Day
    number: int

    def __str__(self) -> str:
        return f"{self.day}:{self.number}"


@dataclass(frozen=True)
class DayFile:
    """One day file, dated in the zone that its folder's code stands for."""

    root: Path
    date: date
    code: str

    @property
    def path(self) -> Path:
        """Return the file's path."""
        return self.root / f"{self.date:%Y-%m}-{self.code}" / f"{self.date.isoformat()}.yaml"

    @property
    def full_day(self) -> Day:
        """Return the day with its code."""
        return Day(self.date, self.code)


def parse_date(text: str, today: date) -> date:
    """Read YYYY-MM-DD, today, or yesterday."""
    value = text.strip().lower()
    if value in ("today", "yesterday"):
        return today - timedelta(days=value == "yesterday")
    try:
        if _DATE.fullmatch(value):
            return date.fromisoformat(value)
    except ValueError:
        pass
    raise UsageError(f"{text!r} is not a date; write it as YYYY-MM-DD.", text)


def parse_day(text: str, today: date) -> Day:
    """Read a date with an optional @<code>."""
    value, _, code = text.strip().partition("@")
    return Day(parse_date(value, today), code.lower() or None)


def parse_citation(text: str, default: Day, today: date) -> Citation:
    """Read <number>, <date>:<number>, or <date>@<code>:<number>; a bare number is in the default day."""
    match = _CITATION.fullmatch(text.strip())
    if match is None:
        raise UsageError(f"{text!r} is not an entry; write it as <number> or <date>:<number>.", text)
    return Citation(parse_day(match["day"], today) if match["day"] else default, int(match["number"]))


def day_files(root: Path, first: date, last: date, code: str | None = None) -> Iterator[DayFile]:
    """Yield the day files from first to last in date order, whatever zone their folders name."""
    found = [DayFile(root, day, folder_code)
             for month, folder_code, folder in _folders(root)
             if first.isoformat()[:7] <= month <= last.isoformat()[:7] and code in (None, folder_code)
             for day in _days(folder, month) if first <= day <= last]
    yield from sorted(found, key=lambda item: (item.date, item.code))


def newest_first(root: Path) -> list[DayFile]:
    """Return every day file, the newest by its name first."""
    return list(day_files(root, date.min, date.max))[::-1]


def _folders(root: Path) -> Iterator[tuple[str, str, Path]]:
    for folder in root.iterdir() if root.is_dir() else ():
        match = _FOLDER.fullmatch(folder.name)
        if match and folder.is_dir():
            yield match["month"], match["code"], folder


def _days(folder: Path, month: str) -> Iterator[date]:
    """Yield the dates of the day files in a month folder; a file whose name is not a date of that month is a
    validation error (work-log.md#file-format)."""
    for path in folder.glob("*.yaml"):
        try:
            day = date.fromisoformat(path.stem)
        except ValueError:
            day = None
        if day is None or day.isoformat()[:7] != month:
            raise FleetError("validation_failed", f"{path}: the name is not a date of the folder's month {month}.",
                             str(path))
        yield day
