"""Tests for the work log root and its day files (R-WORKLOG-001 to R-WORKLOG-004, R-WORKLOG-006 to R-WORKLOG-008)."""

from __future__ import annotations

import unittest
import unittest.mock
from datetime import date, time

from agent_fleet_lib import envelope, file_kinds, schema_lite
from agent_fleet_lib.errors import FleetError
from work_log_lib import store as store_module
from work_log_lib.days import Citation, Day
from work_log_lib.entries import changed_at
from tests.work_log_support import StoreCase

MONDAY = date(2026, 5, 4)


class StoreTest(StoreCase):
    """The store: day files, the root's zone, and every change."""

    def refused(self, code: str, action: object, *args: object) -> FleetError:
        """Check that an action is refused with a code, and return the error."""
        with self.assertRaises(FleetError) as caught:
            action(*args)
        self.assertEqual(caught.exception.code, code)
        return caught.exception

    def entry(self, number: int, day: date = MONDAY) -> dict:
        """Return a stored entry."""
        return self.store.locate(Citation(Day(day), number))[1]

    def test_first_entry_creates_the_root_and_the_day_file(self) -> None:
        self.assertEqual(self.store.today(), MONDAY)
        self.assertFalse(self.root.exists())
        path, number, new = self.add(body="", agent="alice@harbor", repos=[])
        self.assertEqual((path, number, new), (self.root / "2026-05-usnyc" / "2026-05-04.yaml", 1, True))
        stamp = "2026-05-04T09:30:00-04:00"
        self.assertEqual(envelope.load(path, store_module.DAY_SCHEMA), {
            "meta": {"created": stamp, "updated": stamp, "last_entry": 1},
            "entries": [{"id": 1, "type": "done", "title": "Built it", "agent": "alice@harbor", "created": stamp}]})
        self.assertEqual(self.store.stored_zone(), "America/New_York")
        self.assertEqual([note["code"] for note in self.store.notes], ["created"])

    def test_day_follows_the_root_zone_and_not_the_host(self) -> None:
        self.add()
        self.wait(hours=14)
        self.store = self.open({"TZ": "Asia/Tokyo"})
        self.assertEqual(self.add("Later")[0].name, "2026-05-04.yaml")
        self.wait(hours=1)
        self.assertEqual(self.add("Next day")[0].name, "2026-05-05.yaml")

    def test_repeats(self) -> None:
        self.assertEqual(self.add()[1:], (1, True))
        self.assertEqual(self.add()[1:], (1, False))
        self.assertEqual(self.add(key="k")[1:], (2, True))
        self.assertEqual(self.add("Other", key="k")[1:], (2, False))
        self.assertEqual(self.add(task="T-1")[1:], (3, True))

    def test_append(self) -> None:
        self.add()
        self.wait(days=1)
        file, stamp = self.store.append(Citation(Day(MONDAY), 1), {"by": "bob@harbor", "type": None, "text": "More"})
        self.assertEqual((file.date, stamp), (MONDAY, "2026-05-05T09:30:00-04:00"))
        entry = self.entry(1)
        self.assertEqual(entry["appends"], [{"at": stamp, "by": "bob@harbor", "text": "More"}])
        self.assertEqual(changed_at(entry), stamp)
        self.wait(minutes=-1)
        self.refused("clock_moved_back", self.store.append, Citation(Day(MONDAY), 1), {"by": "b@h", "text": "x"})
        self.refused("entry_missing", self.store.append, Citation(Day(MONDAY), 9), {"by": "b@h", "text": "x"})

    def test_append_to_an_entry_deleted_meanwhile(self) -> None:
        self.add()
        citation = Citation(Day(MONDAY), 1)
        found = self.store.locate(citation)
        self.store.delete([citation])
        self.store.locate = lambda _: found
        self.refused("entry_missing", self.store.append, citation, {"by": "b@h", "text": "x"})

    def test_history(self) -> None:
        day = date(2026, 1, 2)
        values = {"type": "note", "title": "Old"}
        file, number, _ = self.store.add_history(day, time(8, 15), values)
        self.assertEqual((file.path.parent.name, number), ("2026-01-usnyc", 1))
        entry = self.entry(1, day)
        self.assertEqual((entry["created"], entry["historical"], entry["recorded_at"]),
                         ("2026-01-02T08:15:00-05:00", True, "2026-05-04T09:30:00-04:00"))
        self.assertEqual(changed_at(entry), entry["created"])
        self.assertEqual(self.store.add_history(day, None, values)[1:], (1, False))
        self.store.add_history(MONDAY, None, values)
        self.assertEqual(self.entry(1)["created"], "2026-05-04T00:00:00-04:00")
        self.assertEqual(self.add("Old", type="note")[1:], (2, True))
        self.wait(minutes=-1)
        self.refused("clock_moved_back", self.store.append, Citation(Day(day), 1), {"by": "b@h", "text": "x"})
        self.refused("date_in_future", self.store.add_history, date(2026, 5, 5), None, values)

    def test_delete_never_reuses_a_number(self) -> None:
        for title in ("a", "b", "c"):
            self.add(title)
        self.refused("entry_missing", self.store.delete, [Citation(Day(MONDAY), 1), Citation(Day(MONDAY), 9)])
        removed = self.store.delete([Citation(Day(MONDAY), 2), Citation(Day(MONDAY), 3)])
        self.assertEqual([entry["title"] for _, entry in removed], ["b", "c"])
        self.assertEqual(self.add("d")[1], 4)

    def test_delete_a_day(self) -> None:
        path, _, _ = self.add()
        self.assertEqual(self.store.delete_day(Day(MONDAY)).path, path)
        self.assertFalse(path.exists())
        self.assertTrue(path.parent.is_dir())
        self.refused("day_missing", self.store.delete_day, Day(MONDAY))

    def test_zone_change_leaves_two_files_for_a_date(self) -> None:
        self.add()
        self.store.set_zone("Europe/Paris")
        self.assertEqual(self.store.stored_zone(), "Europe/Paris")
        self.wait(minutes=5)
        self.assertEqual(self.add("Second")[0].parent.name, "2026-05-frpar")
        self.assertEqual([file.code for file, _ in self.store.read(MONDAY, MONDAY)], ["usnyc", "frpar"])
        error = self.refused("entry_ambiguous", self.store.locate, Citation(Day(MONDAY), 1))
        self.assertEqual(error.candidates, ["2026-05-04@usnyc:1", "2026-05-04@frpar:1"])
        self.assertEqual(self.store.locate(Citation(Day(MONDAY, "frpar"), 1))[1]["title"], "Second")
        error = self.refused("day_ambiguous", self.store.delete_day, Day(MONDAY))
        self.assertEqual(sorted(error.candidates), ["2026-05-04@frpar", "2026-05-04@usnyc"])
        self.refused("timezone_unknown", self.store.set_zone, "Mars/Base")

    def test_missing_root_file_is_rebuilt_from_the_newest_folder(self) -> None:
        self.add()
        self.store.root_file.unlink()
        self.store = self.open({"TZ": "Asia/Tokyo"})
        self.assertEqual(self.store.today(), MONDAY)
        self.assertFalse(self.store.root_file.exists())
        self.assertEqual([note["code"] for note in self.store.notes], ["would_create"])
        self.assertEqual(self.add("Second")[1], 2)
        self.assertEqual([note["code"] for note in self.store.notes], ["created"])

    def test_root_repair_on_the_day_of_a_zone_change(self) -> None:
        self.add()
        self.store.set_zone("Europe/London")
        self.wait(minutes=5)
        london, _, _ = self.add("Second")
        for text in (None, "a: [\n"):
            self.store.root_file.unlink()
            if text:
                self.store.root_file.write_text(text, encoding="utf-8")
            with self.subTest(text=text):
                self.assertEqual(self.open().stored_zone(), "Europe/London")
                self.assertEqual(self.add("Second")[0], london)
        good = london.read_text(encoding="utf-8")
        self.store.root_file.unlink()
        for text in ("a: [\n", good.replace("T14:35:00+01:00", "T14:30:00+01:00")):
            london.write_text(text, encoding="utf-8")
            with self.subTest(text=text):
                error = self.refused("timezone_unknown", self.add, "Third")
                self.assertEqual(error.remedies[0]["command"], ["work_log.py", "timezone", "NAME", "--force"])
                self.assertFalse(self.store.root_file.exists())

    def test_a_zone_written_by_another_host_meanwhile_is_kept(self) -> None:
        other = self.open({"TZ": "Asia/Tokyo"})
        original = other.changing

        def late() -> object:
            if not self.store.root_file.exists():
                self.add()
            return original()

        with unittest.mock.patch.object(other, "changing", late):
            file, _, _ = other.add({"type": "done", "title": "Tokyo"})
        self.assertEqual((file.code, other.stored_zone()), ("usnyc", "America/New_York"))
        self.assertEqual(other.notes, [])

    def test_append_and_delete_repair_the_root_file(self) -> None:
        for title in ("a", "b"):
            self.add(title)
        for action in (lambda: self.store.append(Citation(Day(MONDAY), 1), {"by": "b@h", "text": "x"}),
                       lambda: self.store.delete([Citation(Day(MONDAY), 2)]),
                       lambda: self.store.delete_day(Day(MONDAY))):
            self.store.root_file.unlink()
            action()
            self.assertEqual(envelope.load(self.store.root_file, store_module.ROOT_SCHEMA)["timezone"],
                             "America/New_York")

    def test_the_schema_index_names_the_schemas(self) -> None:
        for schema in (store_module.ROOT_SCHEMA, store_module.DAY_SCHEMA):
            with self.subTest(kind=schema.kind):
                self.assertEqual(schema_lite.load_schema(file_kinds.schema_file(schema.kind)), schema)

    def test_unknown_folder_code(self) -> None:
        path, _, _ = self.add()
        path.parent.rename(self.root / "2026-05-nowhere")
        self.refused("timezone_unknown", self.store.locate, Citation(Day(MONDAY), 1))
        self.store.root_file.unlink()
        self.refused("timezone_unknown", self.store.today)

    def test_host_without_a_zone_name(self) -> None:
        self.store = self.open({})
        self.assertEqual(self.store.today(), MONDAY)
        self.refused("timezone_unknown", self.add)
        self.assertFalse(self.root.exists())

    def test_unrelated_files_are_ignored(self) -> None:
        path, _, _ = self.add()
        (path.parent / "2026-05-99.yaml").write_text("x")
        (self.root / "notes").mkdir()
        (self.root / "2026-06-usnyc").write_text("x")
        self.assertEqual(len(list(self.store.read(date(2026, 1, 1), date(2026, 12, 31)))), 1)

    def test_damaged_day_files(self) -> None:
        path, _, _ = self.add()
        good = envelope.load(path, store_module.DAY_SCHEMA)
        entry = good["entries"][0]
        late, early = ({"at": f"2026-05-0{day}T09:00:00-04:00", "by": "b@h", "text": "x"} for day in (6, 5))
        for bad in ({"entries": [entry, entry]}, {"entries": [{**entry, "id": 5}]},
                    {"entries": [{**entry, "historical": True}]}, {"entries": [{**entry, "appends": [late, early]}]}):
            with self.subTest(bad=bad):
                envelope.save(path, store_module.DAY_SCHEMA, {**good, **bad})
                self.refused("validation_failed", self.store.locate, Citation(Day(MONDAY), 1))


class OldKeysTest(StoreCase):
    """A day file whose types are still under the old key."""

    def test_old_kind_keys_are_read_as_type(self) -> None:
        path, number, _ = self.add(refs=[{"type": "pr", "id": "1"}])
        self.store.append(Citation(Day(MONDAY), number), {"by": "bob@harbor", "type": "landed", "text": "More"})
        text = path.read_text(encoding="utf-8")
        path.write_text(text.replace("type: ", "kind: "), encoding="utf-8")
        self.wait(minutes=1)
        self.add("Again")
        self.assertEqual([note["code"] for note in self.store.notes], ["repaired"] * 3)
        self.assertEqual(path.read_text(encoding="utf-8").count("type: "), 4)


if __name__ == "__main__":
    unittest.main()
