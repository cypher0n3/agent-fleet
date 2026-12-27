"""The work log root: its zone, its day files, and every change to them (R-WORKLOG-004, R-WORKLOG-006)."""

from __future__ import annotations

import shutil
import tempfile
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, field
from datetime import date, datetime, time
from pathlib import Path
from typing import TypeVar
from zoneinfo import ZoneInfo

from agent_fleet_lib import envelope, fileio, locked_file, records, schema_lite, time_forms, yaml_subset
from agent_fleet_lib.errors import FleetError, remedy

from . import days, entries, zones
from .days import Citation, Day, DayFile

ASSETS = Path(__file__).resolve().parents[2] / "assets"
ROOT_SCHEMA = schema_lite.load_schema(ASSETS / "work-log-root-schema.yaml")
DAY_SCHEMA = schema_lite.load_schema(ASSETS / "work-log-day-schema.yaml")

T = TypeVar("T")


@dataclass
class Store:
    """One work log root; notes collects what the store repaired or created."""

    root: Path
    env: Mapping[str, str]
    clock: Callable[[], datetime]
    table: zones.ZoneTable = field(default_factory=zones.ZoneTable.load)
    localtime: Path = zones.LOCALTIME
    notes: list[dict] = field(default_factory=list)

    @property
    def root_file(self) -> Path:
        """Return the path of the file that holds the root's zone."""
        return self.root / "work-log.yaml"

    # The root's zone

    def is_fresh(self) -> bool:
        """Return whether the root has no root file and no day file, so a zone set now moves nothing."""
        return not self.root_file.exists() and not days.newest_first(self.root)

    def root_is_readable(self) -> bool:
        """Return whether the root file is there and parses."""
        try:
            return self.root_file.exists() and yaml_subset.loads(fileio.read_text(self.root_file)) is not None
        except (UnicodeError, yaml_subset.YamlError):
            return False

    def stored_zone(self, *, write: bool) -> str | None:
        """Return the root's zone; without a readable root file it is the zone of the newest day file's folder."""
        if self.root_is_readable():
            return envelope.load(self.root_file, ROOT_SCHEMA, self.notes)["timezone"]
        files = days.newest_first(self.root)
        if not files and not self.root_file.exists():
            return None
        for file in files:
            name = self.table.main_name(file.code)
            if name is not None:
                break
        else:
            raise FleetError("timezone_unknown", "No day file's folder has a known zone code, so the root's time zone "
                             "is unknown.", str(self.root), [remedy(
                                 "set the zone, after the user approves",
                                 ["work_log.py", "timezone", "NAME", "--force"])])
        if write:
            self._save_root(name)
        self._note("created" if write else "would_create", name, str(file.path))
        return name

    def zone(self, *, write: bool = False) -> ZoneInfo:
        """Return the zone that dates the root; the first write fixes it to the host's zone."""
        name = self.stored_zone(write=write)
        if name is None:
            name = zones.host_zone(self.env, self.localtime)
            if write:
                if name is None:
                    raise FleetError("timezone_unknown", "This host's time zone has no name; set one with the timezone "
                                     "command.", str(self.root))
                self.table.code(name)
                self._save_root(name)
                self._note("created", name)
        return zones.load_zone(name or "UTC")

    def _note(self, code: str, name: str, source: str | None = None) -> None:
        """Report one thing done to the root file, or that a changing command would do."""
        self._drop_plan()
        self.notes.append(records.note(code, file=str(self.root_file), old=source, new=name))

    def _drop_plan(self) -> None:
        """Forget what would be done to the root file, before it is reported again or done."""
        self.notes[:] = [note for note in self.notes if note["code"] != "would_create"]

    def set_zone(self, name: str) -> None:
        """Change the root's zone; no folder or file already there moves."""
        zones.load_zone(name)
        self.table.code(name)
        self._save_root(name)

    def _save_root(self, name: str) -> None:
        stamp = _instant(self.clock().astimezone(zones.load_zone(name)))

        def change(body: dict) -> None:
            body["meta"]["updated"] = stamp
            body["timezone"] = name

        self._drop_plan()
        self.root.mkdir(parents=True, exist_ok=True)
        with locked_file.locked(self.root_file):
            if self.root_file.exists() and not self.root_is_readable():
                self._set_aside()
            envelope.update(self.root_file, ROOT_SCHEMA, change,
                            create=lambda: {"meta": {"created": stamp, "updated": stamp}, "timezone": name})

    def _set_aside(self) -> None:
        """Move an unreadable root file to the temporary folder."""
        copy = Path(tempfile.mkdtemp(prefix="work-log-")) / self.root_file.name
        shutil.copyfile(self.root_file, copy)
        self.root_file.unlink()
        self.notes.append(records.note("saved_original", file=str(self.root_file), new=str(copy)))

    def stamp(self, zone: ZoneInfo) -> str:
        """Return the current time in the root's zone."""
        return _instant(self.clock().astimezone(zone))

    def today(self) -> date:
        """Return today's date in the root's zone."""
        return self.clock().astimezone(self.zone()).date()

    # Reading

    def load(self, file: DayFile) -> dict:
        """Return a day file's content after every check."""
        return self._checked(file, envelope.load(file.path, DAY_SCHEMA, self.notes))

    def _checked(self, file: DayFile, body: dict) -> dict:
        if self.table.main_name(file.code) is None:
            raise FleetError("timezone_unknown", f"No time zone has the folder code {file.code}.", str(file.path))
        wrong = entries.problem(body)
        if wrong:
            raise FleetError("validation_failed", f"{file.path}: {wrong}.", str(file.path))
        return body

    def read(self, first: date, last: date, code: str | None = None) -> Iterator[tuple[DayFile, dict]]:
        """Yield the day files of a range in date order; two files of one date come in the order they were created."""
        loaded = [(file, self.load(file)) for file in days.day_files(self.root, first, last, code)]
        yield from sorted(loaded, key=lambda item: (item[0].date, time_forms.parse(item[1]["meta"]["created"])))

    def locate(self, citation: Citation) -> tuple[DayFile, dict]:
        """Return the one file and entry that a citation names."""
        day = citation.day
        found = [(file, entry) for file, body in self.read(day.date, day.date, day.code)
                 for entry in body["entries"] if entry["id"] == citation.number]
        if not found:
            raise FleetError("entry_missing", f"There is no entry {citation}.", str(citation))
        if len(found) > 1:
            raise FleetError("entry_ambiguous", f"{citation} is in more than one file.", str(citation),
                             candidates=[str(Citation(file.full_day, citation.number)) for file, _ in found])
        return found[0]

    # Changing

    def add(self, values: dict) -> tuple[DayFile, int, bool]:
        """Add an entry to today's file."""
        zone = self.zone(write=True)
        stamp = self.stamp(zone)
        return self._add(self.clock().astimezone(zone).date(), {**values, "created": stamp}, zone, stamp)

    def add_history(self, day: date, at: time | None, values: dict) -> tuple[DayFile, int, bool]:
        """Add an entry to the file of a past day or today, marked as written later (R-WORKLOG-008)."""
        if day > self.today():
            raise FleetError("date_in_future", f"{day} is after today, {self.today()}.", str(day))
        zone = self.zone(write=True)
        stamp = self.stamp(zone)
        created = _instant(datetime.combine(day, at or time(), zone))
        return self._add(day, {**values, "created": created, "historical": True, "recorded_at": stamp}, zone, stamp)

    def _add(self, day: date, values: dict, zone: ZoneInfo, stamp: str) -> tuple[DayFile, int, bool]:
        file = DayFile(self.root, day, self.table.code(zone.key))
        file.path.parent.mkdir(parents=True, exist_ok=True)
        number, new = self._change(file, lambda body: entries.add(body, values, stamp), create=lambda: {
            "meta": {"created": stamp, "updated": stamp, "last_entry": 0}, "entries": []})
        return file, number, new

    def append(self, citation: Citation, item: dict) -> tuple[DayFile, str]:
        """Append to an entry in its own day file, at the current time."""
        file, _ = self.locate(citation)
        stamp = self.stamp(self.zone())

        def change(body: dict) -> None:
            entry = next((entry for entry in body["entries"] if entry["id"] == citation.number), None)
            if entry is None:
                raise FleetError("entry_missing", f"There is no entry {citation}.", str(citation))
            entries.append(entry, {"at": stamp, **item})
            body["meta"]["updated"] = stamp

        self._change(file, change)
        return file, stamp

    def delete(self, citations: list[Citation]) -> list[tuple[DayFile, dict]]:
        """Remove entries for good; when any is missing, nothing is removed (R-WORKLOG-003)."""
        numbers: dict[DayFile, set[int]] = {}
        for citation in citations:
            numbers.setdefault(self.locate(citation)[0], set()).add(citation.number)
        stamp = self.stamp(self.zone())
        removed = []
        for file, wanted in numbers.items():
            for entry in self._change(file, lambda body, wanted=wanted: entries.remove(body, wanted, stamp)):
                removed.append((file, entry))
        return removed

    def delete_day(self, day: Day) -> DayFile:
        """Remove one day's file, keeping its folder and lock file for a writer that waits."""
        found = list(days.day_files(self.root, day.date, day.date, day.code))
        if not found:
            raise FleetError("day_missing", f"There is no work log for {day}.", str(day))
        if len(found) > 1:
            raise FleetError("day_ambiguous", f"{day} has more than one file.", str(day),
                             candidates=[str(file.full_day) for file in found])
        with locked_file.locked(found[0].path):
            found[0].path.unlink(missing_ok=True)
        return found[0]

    def _change(self, file: DayFile, action: Callable[[dict], T], create: Callable[[], dict] | None = None) -> T:
        """Run action on a day file's content under its lock and return what it returned."""
        results: list[T] = []

        def change(body: dict) -> None:
            results.append(action(self._checked(file, body)))
            self._checked(file, body)

        envelope.update(file.path, DAY_SCHEMA, change, create=create, notes=self.notes)
        return results[-1]


def _instant(moment: datetime) -> str:
    """Return a time in the stored form with the root's offset, where the shared helper gives the host's."""
    return moment.isoformat(timespec="seconds")
