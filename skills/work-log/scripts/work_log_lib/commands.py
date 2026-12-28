"""What each command does: it takes checked arguments and returns the document to print."""

from __future__ import annotations

import re
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, time

from agent_fleet_lib import records
from agent_fleet_lib.errors import FleetError, UsageError, remedy
from agent_fleet_lib.text_matcher import Matcher, Options

from . import days, entries, export, refs, zones
from .days import Citation, Day, DayFile
from .store import Store

PROG = "work_log.py"
SHOWN = 20  # items that list prints without --all
_TIME = re.compile(r"([01][0-9]|2[0-3]):([0-5][0-9])")
CASES = {"ignore_case": "ignore", "case_sensitive": "sensitive", "smart_case": "smart"}
_VALUES = ("key", "type", "title", "body", "task")

Arguments = Mapping[str, object]
Document = dict[str, object]


@dataclass
class Commands:
    """The commands on one work log; notes go to the store's list."""

    store: Store
    author: Callable[[], str | None]  # the address of the agent that runs the command
    ref_types: Callable[[], Sequence[str]]  # the types that --ref takes

    def add(self, arguments: Arguments) -> Document:
        """Add an entry to today's file."""
        return self._added(*self.store.add(self._values(arguments)))

    def add_history(self, arguments: Arguments) -> Document:
        """Add an entry to the file of a past day."""
        day = days.parse_date(str(arguments["date"]), self.store.today())
        return self._added(*self.store.add_history(day, _clock_time(arguments.get("time")), self._values(arguments)))

    def _values(self, arguments: Arguments) -> dict:
        return {**{key: str(arguments[key]) for key in _VALUES if key in arguments},
                "agent": arguments.get("agent") or self.author(), "repos": _texts_of(arguments, "repo"),
                "refs": [self._ref(text) for text in _texts_of(arguments, "ref")]}

    def _ref(self, text: str) -> dict[str, str]:
        ref = entries.parse_ref(text)
        known = refs.known_type(ref["type"], self.ref_types())
        if known != ref["type"]:
            self.store.notes.append(records.note("normalized", switch="--ref", old=ref["type"], new=known))
        return {**ref, "type": known}

    def _added(self, file: DayFile, number: int, new: bool) -> Document:
        citation = str(self._cite(file, number))
        return {**_place(file), "id": citation, "created": new,
                "result": records.result_record("created" if new else "unchanged", "work_log_entry", citation,
                                                str(file.path))}

    def append(self, arguments: Arguments) -> Document:
        """Append to an entry in its own day file."""
        citation = self._citation(str(arguments["id"]))
        author = arguments.get("agent") or self.author()
        if not author:
            raise UsageError("No agent's home holds this folder; name who appends with --agent NAME@FLEET.", "--agent")
        file, stamp = self.store.append(citation, {
            "by": author, "type": arguments.get("type"), "text": str(arguments["text"])})
        cited = str(self._cite(file, citation.number))
        return {**_place(file), "id": cited, "at": stamp,
                "result": records.result_record("updated", "work_log_entry", cited, str(file.path))}

    def show(self, arguments: Arguments) -> Document:
        """Return one whole entry."""
        citation = self._citation(str(arguments["id"]), arguments.get("date"))
        file, entry = self.store.locate(citation)
        return {**_place(file), "id": str(self._cite(file, citation.number)), "timezone": self._zone_of(file),
                "entry": entry}

    def list(self, arguments: Arguments) -> Document:
        """Return a summary of each matching entry."""
        files, found = self._matching(arguments)
        items = [self._summary(file, entry) for file, entry in found][-_limit(arguments.get("limit")):]
        count = len(items)
        shown = records.capped(items, count if arguments.get("all") else SHOWN,
                               [PROG, "list", *_switches(arguments), "--all"])
        text = "no entries match" if not count else f"{count} {'entry' if count == 1 else 'entries'} listed"
        return {**_places(files), **shown, "summary": {"entries": count, "text": text}}

    def export(self, arguments: Arguments) -> Document:
        """Return the matching entries as one Markdown text."""
        return {"markdown": export.markdown([(str(self._cite(file, entry["id"])), entry)
                                             for file, entry in self._matching(arguments)[1]])}

    def delete(self, arguments: Arguments) -> Document:
        """Remove entries, or one day's file, for good."""
        named, whole = _texts_of(arguments, "id"), bool(arguments.get("log"))
        if bool(named) == whole:
            raise UsageError("Name the entries to delete, or give --log for a whole day.", "--log")
        if not arguments.get("force"):
            raise _needs_force("A delete is permanent.", ["delete", *named, *_switches(arguments)])
        if whole:
            file = self.store.delete_day(self._day(arguments.get("date")))
            return {**_place(file), "result": records.result_record("removed", "work_log_day", str(file.full_day),
                                                                    str(file.path))}
        citations = [self._citation(text, arguments.get("date")) for text in named]
        cited = {citation: str(self._cite(*self._found(citation))) for citation in citations}
        gone = self.store.delete(citations)
        return {**_places([file for file, _ in gone]),
                "removed": [{"id": name, "title": self._title(gone, citation)} for citation, name in cited.items()]}

    def timezone(self, arguments: Arguments) -> Document:
        """Return the root's zone, or change it."""
        store, given = self.store, arguments.get("name")
        file = {"file": str(store.root_file)}
        if not given:
            return {**file, "timezone": store.stored_zone(),
                    "host_timezone": zones.host_zone(store.env, store.localtime)}
        name = store.table.spelled(str(given))
        if name != given:
            store.notes.append(records.note("normalized", switch="name", old=given, new=name, step="case_fold"))
        store.check_zone(name)
        with store.changing():
            old, fresh = self._current_zone(), store.is_fresh()
            change = name != old or not store.root_is_readable()
            if change and not fresh and not arguments.get("force"):
                raise _needs_force("A new time zone moves every future day boundary.", ["timezone", name])
            if change:
                store.set_zone(name)
        outcome = "created" if fresh else "updated" if change else "unchanged"
        return {**file, "old_timezone": old, "timezone": name,
                "result": records.result_record(outcome, "work_log_root", name, str(store.root_file), [
                    records.change("timezone", old, name)] if name != old else [])}

    def _current_zone(self) -> str | None:
        """Return the root's zone, or None when it can't be known and only the user can set it."""
        try:
            return self.store.stored_zone()
        except FleetError as error:
            if error.code != "timezone_unknown":
                raise
            return None

    # Finding entries

    def _day(self, text: object) -> Day:
        today = self.store.today()
        return days.parse_day(str(text), today) if text else Day(today)

    def _citation(self, text: str, day: object = None) -> Citation:
        return days.parse_citation(text, self._day(day), self.store.today())

    def _found(self, citation: Citation) -> tuple[DayFile, int]:
        return self.store.locate(citation)[0], citation.number

    @staticmethod
    def _title(gone: list[tuple[DayFile, dict]], citation: Citation) -> str:
        day = citation.day
        return next(entry["title"] for file, entry in gone if entry["id"] == citation.number
                    and file.date == day.date and day.code in (None, file.code))

    def _cite(self, file: DayFile, number: int) -> Citation:
        """Return an entry's citation, with the zone's code only when its date has more than one file."""
        alone = len(list(days.day_files(self.store.root, file.date, file.date))) < 2
        return Citation(Day(file.date) if alone else file.full_day, number)

    def _zone_of(self, file: DayFile) -> str | None:
        return self.store.table.main_name(file.code)

    def _range(self, arguments: Arguments) -> tuple[date, date, str | None]:
        first, last, today = arguments.get("from"), arguments.get("to"), self.store.today()
        if arguments.get("date") and (first or last):
            raise UsageError("Give --date for one day, or --from and --to for several, not both.", "--date")
        if last and not first:
            raise UsageError("--to needs --from.", "--from")
        if not first:
            day = self._day(arguments.get("date"))
            return day.date, day.date, day.code
        if not last:
            self.store.notes.append(records.note("defaulted", switch="--to", new=today.isoformat(),
                                                 step="default_filled"))
        start, end = days.parse_date(str(first), today), days.parse_date(str(last or today), today)
        if end < start:
            raise UsageError(f"--from {start} is after --to {end}.", "--from")
        return start, end, None

    def _matching(self, arguments: Arguments) -> tuple[list[DayFile], list[tuple[DayFile, dict]]]:
        """Return the day files read and the entries in them that every filter lets through."""
        matcher = _matcher(arguments)
        read = list(self.store.read(*self._range(arguments), collect=True))
        return [file for file, _ in read], [
            (file, entry) for file, body in read for entry in body["entries"]
            if _passes(entry, arguments) and matcher(entry)]

    def _summary(self, file: DayFile, entry: dict) -> Document:
        kept = {key: entry[key] for key in ("type", "title", "agent", "task", "created") if key in entry}
        history = {key: entry[key] for key in ("historical", "recorded_at") if key in entry}
        return {"id": str(self._cite(file, entry["id"])), **kept, "changed_at": entries.changed_at(entry),
                "appends": len(entry.get("appends", [])), "timezone": self._zone_of(file), **history}


def _passes(entry: dict, arguments: Arguments) -> bool:
    """Return whether an entry has the wanted agent, task, type, repository, and type of append."""
    same = all(not arguments.get(key) or entry.get(key) == str(arguments[key]) for key in ("agent", "task", "type"))
    repo, append = _texts_of(arguments, "repo"), arguments.get("append_type")
    return same and (not repo or bool({*repo} & {*entry.get("repos", [])})) and (
        not append or any(item.get("type") == append for item in entry.get("appends", [])))


def _matcher(arguments: Arguments) -> Callable[[dict], bool]:
    """Return whether an entry's texts are what the search switches ask for; an inverted search wants no match."""
    patterns = tuple(_texts_of(arguments, "search"))
    if not patterns:
        return lambda entry: True
    inverted = bool(arguments.get("invert"))
    matcher = Matcher(Options(patterns=patterns, case=_case(arguments), invert=inverted, **{
        key: bool(arguments.get(key)) for key in ("fixed", "word", "line", "multiline")}))
    chosen = all if inverted else any
    return lambda entry: chosen(matcher.accepts(text) for text in _texts(entry))


def _case(arguments: Arguments) -> str:
    """Return the case mode of the last case switch given."""
    given = [key for key in arguments if key in CASES and arguments[key]]
    return CASES[given[-1]] if given else "smart"


def _texts(entry: dict) -> Iterator[str]:
    yield entry["title"]
    if "body" in entry:
        yield entry["body"]
    yield from (item["text"] for item in entry.get("appends", []))


def _texts_of(arguments: Arguments, key: str) -> list[str]:
    """Return the values of a switch that repeats; a document may give one value alone."""
    value = arguments.get(key)
    return [] if value is None else [str(item) for item in (value if isinstance(value, list) else [value])]


def _clock_time(text: object) -> time | None:
    if text is None:
        return None
    match = _TIME.fullmatch(str(text).strip())
    if match is None:
        raise UsageError(f"{text!r} is not a time of day; write it as HH:MM.", "--time")
    return time(int(match[1]), int(match[2]))


def _limit(text: object) -> int:
    """Return how many of the newest entries to keep; 0 keeps all."""
    if text is None:
        return 0
    count = int(str(text)) if str(text).isdecimal() else 0
    if not count:
        raise UsageError(f"{text!r} is not a count; give a whole number above 0.", "--limit")
    return count


def _needs_force(why: str, command: list[str]) -> FleetError:
    return FleetError("force_required", f"{why} Get the user's explicit approval, then add --force.", remedies=[
        remedy("run this only after the user approves", [PROG, *command, "--force"])])


def _switches(arguments: Arguments) -> list[str]:
    """Return the switches that name the same entries again."""
    found: list[str] = []
    for key, value in arguments.items():
        if key in ("id", "all", "force") or value in (None, False, []):
            continue
        switch = f"--{key.replace('_', '-')}"
        for item in value if isinstance(value, list) else [value]:
            found += [switch] if item is True else [switch, str(item)]
    return found


def _place(file: DayFile) -> Document:
    return {"file": str(file.path), "log": file.date.isoformat()}


def _places(files: Sequence[DayFile]) -> Document:
    unique = list(dict.fromkeys(files))
    return _place(unique[0]) if len(unique) == 1 else {"files": [str(file.path) for file in unique]}
