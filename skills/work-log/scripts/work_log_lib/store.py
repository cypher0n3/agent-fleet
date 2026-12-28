"""The work log root: its zone, its day files, and every change to them (R-WORKLOG-004, R-WORKLOG-006)."""

from __future__ import annotations

from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import date, datetime, time
from pathlib import Path
from typing import TypeVar
from zoneinfo import ZoneInfo

from agent_fleet_lib import envelope, fileio, locked_file, records, repair_copy, schema_lite, time_forms, yaml_subset
from agent_fleet_lib.errors import FleetError, UsageError, remedy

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
    moment: datetime  # the one time of the command that uses the store
    table: zones.ZoneTable = field(default_factory=zones.ZoneTable.load)
    localtime: Path = zones.LOCALTIME
    notes: list[dict] = field(default_factory=list)
    refused: list[FleetError] = field(default_factory=list)  # old-format files a range read went past

    @property
    def root_file(self) -> Path:
        """Return the path of the file that holds the root's zone."""
        return self.root / "work-log.yaml"

    # The files, with every repair reported (R-FLEET-094 to R-FLEET-096)

    @property
    def _copying(self) -> repair_copy.RepairCopy:
        local = zones.load_zone(zones.host_zone(self.env, self.localtime) or "UTC")
        return repair_copy.RepairCopy("work_log", self.env, self.moment.astimezone(local))

    def _load(self, path: Path, schema: schema_lite.Schema) -> dict:
        """Return a file's body, repaired in memory only."""
        found: list[dict] = []
        body = envelope.load(path, schema, found)
        self._report(path, found)
        return body

    def _update(self, path: Path, schema: schema_lite.Schema, change: Callable[[dict], None],
                create: Callable[[], dict] | None) -> None:
        """Change a file under its lock."""
        found: list[dict] = []
        envelope.update(path, schema, change, create=create, notes=found, copying=self._copying)
        self._report(path, found)

    def _report(self, path: Path, found: list[dict]) -> None:
        """Take over the notes on a file, each naming the file unless it names another."""
        self.notes.extend({"file": str(path), **note} for note in found)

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

    def stored_zone(self) -> str | None:
        """Return the root's zone, or None on a new root, and note a root file that a change would make again."""
        name, source = self._find_zone()
        if source:
            self._note("would_create", name, source)
        return name

    def _find_zone(self) -> tuple[str | None, str | None]:
        """Return the root's zone; without a readable root file, the last day file's zone and that file's path."""
        if self.root_is_readable():
            return self._load(self.root_file, ROOT_SCHEMA)["timezone"], None
        if self.is_fresh():
            return None, None
        file = self._last_file()
        name = self.table.main_name(file.code) if file else None
        if name is None:
            raise FleetError("timezone_unknown", "The day files do not say which time zone the root was last in.",
                             str(self.root), [remedy("set the zone, after the user approves",
                                                     ["work_log.py", "timezone", "NAME", "--force"])])
        return name, str(file.path)

    def _last_file(self) -> DayFile | None:
        """Return the newest day file; of two for one date, the one created last, or None when that is not known.

        A date has two files when the zone changed on it, and the order of their codes says nothing about that.
        """
        files = days.newest_first(self.root)
        day = next((file.date for file in files if self.table.main_name(file.code)), None)
        last = [file for file in files if file.date == day]
        if len(last) < 2:
            return last[0] if last else None
        try:
            created = {file: time_forms.parse(envelope.load(file.path, DAY_SCHEMA)["meta"]["created"]) for file in last}
        except FleetError:
            return None
        newest = [file for file in last if created[file] == max(created.values())]
        return newest[0] if len(newest) == 1 else None

    def zone(self, *, write: bool = False) -> ZoneInfo:
        """Return the zone that dates the root; a changing command also makes a missing or unreadable root file."""
        name = self.stored_zone() or zones.host_zone(self.env, self.localtime)
        if write and not self.root_is_readable():
            name = self._settle_zone(name)
        return zones.load_zone(name or "UTC")

    def _settle_zone(self, name: str | None) -> str:
        """Write the root file with the zone found, unless another writer has made it meanwhile."""
        if name is None:
            raise FleetError("timezone_unknown", "This host's time zone has no name; set one with the timezone "
                             "command.", str(self.root))
        self.check_zone(name)
        with self.changing():
            found, source = self._find_zone()
            self._drop_plan()
            if self.root_is_readable():
                return str(found)
            self._save_root(found or name)
            self._note("created", found or name, source)
            return found or name

    @contextmanager
    def changing(self) -> Iterator[None]:
        """Hold the root file's lock, so what is read inside still holds at the write."""
        self.root.mkdir(parents=True, exist_ok=True)
        with locked_file.locked(self.root_file):
            yield

    def _note(self, code: str, name: str | None, source: str | None = None) -> None:
        """Report one thing done to the root file, or that a changing command would do."""
        self._drop_plan()
        self.notes.append(records.note(code, file=str(self.root_file), old=source, new=name))

    def _drop_plan(self) -> None:
        """Forget what would be done to the root file, before it is reported again or done."""
        self.notes[:] = [note for note in self.notes if note["code"] != "would_create"]

    def check_zone(self, name: str) -> None:
        """Refuse a zone that this host or the table does not know."""
        zones.load_zone(name)
        self.table.code(name)

    def set_zone(self, name: str) -> None:
        """Change the root's zone, whatever it was; no folder or file already there moves."""
        self.check_zone(name)
        with self.changing():
            self._drop_plan()
            self._save_root(name)

    def _save_root(self, name: str) -> None:
        """Write the root file; the caller holds its lock."""
        stamp = time_forms.format_instant(self.moment, zones.load_zone(name))

        def change(body: dict) -> None:
            body["meta"]["updated"] = stamp
            body["timezone"] = name

        if self.root_file.exists() and not self.root_is_readable():
            self.notes.append(repair_copy.save_original(self.root_file, self._copying))
            self.root_file.unlink()
        self._update(self.root_file, ROOT_SCHEMA, change,
                     create=lambda: {"meta": {"created": stamp, "updated": stamp}, "timezone": name})

    def stamp(self, zone: ZoneInfo) -> str:
        """Return the current time in the root's zone."""
        return time_forms.format_instant(self.moment, zone)

    def today(self) -> date:
        """Return today's date in the root's zone."""
        return self.moment.astimezone(self.zone()).date()

    # Reading

    def load(self, file: DayFile) -> dict:
        """Return a day file's content after every check."""
        return self._checked(file, self._load(file.path, DAY_SCHEMA))

    def _checked(self, file: DayFile, body: dict) -> dict:
        if self.table.main_name(file.code) is None:
            raise FleetError("timezone_unknown", f"No time zone has the folder code {file.code}.", str(file.path))
        wrong = entries.problem(body)
        if wrong:
            raise FleetError("validation_failed", f"{file.path}: {wrong}.", str(file.path))
        return body

    def read(self, first: date, last: date, code: str | None = None,
             collect: bool = False) -> Iterator[tuple[DayFile, dict]]:
        """Yield the day files of a range in date order; two files of one date come in the order they were created.

        With `collect`, a file in the old format is put in `refused` and the rest are read, as old-format-refusal.md
        says of a command that reads many files.
        """
        loaded = []
        for file in days.day_files(self.root, first, last, code):
            try:
                loaded.append((file, self.load(file)))
            except FleetError as error:
                if not collect or error.code != "old_format":
                    raise
                self.refused.append(error)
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
        return self._add(self.moment.astimezone(zone).date(), {**values, "created": stamp}, zone, stamp)

    def add_history(self, day: date, at: time | None, values: dict) -> tuple[DayFile, int, bool]:
        """Add an entry to the file of a past day or today, marked as written later (R-WORKLOG-008)."""
        if day > self.today():
            raise FleetError("date_in_future", f"{day} is after today, {self.today()}.", str(day))
        zone = self.zone(write=True)
        stamp = self.stamp(zone)
        created = time_forms.format_instant(datetime.combine(day, at or time(), zone), zone)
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
        stamp = self.stamp(self.zone(write=True))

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
        stamp = self.stamp(self.zone(write=True))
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
            forms = ", ".join(sorted(str(file.full_day) for file in found))
            raise UsageError(f"{day} has more than one file; name one of {forms} with --date.", str(day))
        self.zone(write=True)  # while the file is there to repair the root from
        with locked_file.locked(found[0].path):
            found[0].path.unlink(missing_ok=True)
        return found[0]

    def _change(self, file: DayFile, action: Callable[[dict], T], create: Callable[[], dict] | None = None) -> T:
        """Run action on a day file's content under its lock and return what it returned."""
        results: list[T] = []

        def change(body: dict) -> None:
            results.append(action(self._checked(file, body)))
            self._checked(file, body)

        self._update(file.path, DAY_SCHEMA, change, create)
        return results[-1]
