"""The hang watch's stall hash, reasons, renames, pane fallback and miss count."""

import re
import unittest
from datetime import datetime, timedelta, timezone

from .event_support import load

hang_watch = load("hang_watch")
Sighting, Scan, Kind, Settings = hang_watch.Sighting, hang_watch.Scan, hang_watch.Kind, hang_watch.Settings

NOW = datetime(2026, 12, 27, 10, 0, 0, tzinfo=timezone(timedelta(hours=-5)))
PLAIN = Kind(verified=True, ignore=(re.compile(r"\d+s"),), blocked=re.compile("Allow this"))


def kinds(name):
    """Return the kind of a TUI name: `claude` is verified, anything else is not."""
    return PLAIN if name == "claude" else Kind()


def seat(**fields):
    """Return a seat record."""
    return {"state": "working", "tui": "claude", **fields}


class WatchCase(unittest.TestCase):
    """Runs the watch over seat records."""

    settings = Settings(stall_seconds=1800, miss_ticks=3)

    def watch(self, seats, listed, scan, minutes=0):
        """Run one tick `minutes` after the start."""
        return hang_watch.watch(seats, listed, scan, kinds, self.settings, NOW + timedelta(minutes=minutes))

    @staticmethod
    def worker(status="working", tail="step 1", pane="p1", tui="claude", at_shell=None):
        """Return a sighting."""
        return Sighting(pane, status, tui, tail, at_shell)


class DigestTests(WatchCase):
    """The stall hash."""

    def test_text_a_kind_ignores_does_not_change_the_hash(self):
        self.assertEqual(hang_watch.digest("work 12s", PLAIN), hang_watch.digest("work 99s", PLAIN))
        self.assertNotEqual(hang_watch.digest("work 12s", PLAIN), hang_watch.digest("rest 12s", PLAIN))
        self.assertNotEqual(hang_watch.digest("work 12s", Kind()), hang_watch.digest("work 99s", Kind()))


class StallTests(WatchCase):
    """`stall_likely`."""

    def test_a_working_pane_unchanged_for_the_stall_time_is_stall_likely(self):
        seats = {"w1@demo": seat()}
        scan = Scan({"w1": self.worker(tail="step 5s")})
        self.assertEqual(self.watch(seats, [], scan).reasons, [])
        scan = Scan({"w1": self.worker(tail="step 9s")})
        self.assertEqual(self.watch(seats, [], scan, 29).reasons, [])
        found = self.watch(seats, [], scan, 30)
        self.assertEqual(found.reasons, [{"code": "stall_likely", "subject": "w1"}])
        self.assertEqual(found.evidence, {"w1": "step 9s"})

    def test_a_changed_tail_restarts_the_clock(self):
        seats = {"w1@demo": seat()}
        self.watch(seats, [], Scan({"w1": self.worker()}))
        self.assertEqual(self.watch(seats, [], Scan({"w1": self.worker(tail="step 2")}), 40).reasons, [])
        self.assertEqual(seats["w1@demo"]["since"], "2026-12-27T10:40:00-05:00")

    def test_only_a_working_pane_of_a_verified_kind_stalls(self):
        for status, tui in (("idle", "claude"), ("done", "claude"), ("working", "pi"), ("working", None)):
            with self.subTest(status=status, tui=tui):
                seats = {"w1@demo": seat(tui=tui)}
                scan = Scan({"w1": self.worker(status, tui=tui)})
                self.watch(seats, [], scan)
                self.assertEqual(self.watch(seats, [], scan, 90).reasons, [])

    def test_the_kind_of_a_seat_falls_back_to_its_record(self):
        seats = {"w1@demo": seat()}
        scan = Scan({"w1": self.worker(tui=None)})
        self.watch(seats, [], scan)
        self.assertEqual(self.watch(seats, [], scan, 31).reasons[0]["code"], "stall_likely")

    def test_an_agent_with_no_seat_record_is_not_tracked(self):
        self.assertEqual(self.watch({}, ["w1"], Scan({"w1": self.worker()})).reasons, [])


class BlockedTests(WatchCase):
    """`blocked`."""

    def test_a_blocked_agent_or_a_resting_pane_that_matches_the_pattern_is_blocked(self):
        for status, tail, expected in (("blocked", "x", True), ("idle", "Allow this edit?", True),
                                       ("done", "Allow this edit?", True), ("working", "Allow this edit?", False),
                                       ("idle", "quiet", False)):
            with self.subTest(status=status, tail=tail):
                found = self.watch({"w1@demo": seat()}, [], Scan({"w1": self.worker(status, tail)}))
                self.assertEqual(found.reasons == [{"code": "blocked", "subject": "w1"}], expected)

    def test_a_kind_with_no_pattern_is_blocked_only_by_herdr(self):
        found = self.watch({"w1@demo": seat(tui="pi")}, [], Scan({"w1": self.worker("idle", "Allow this", tui="pi")}))
        self.assertEqual(found.reasons, [])


class RenameTests(WatchCase):
    """Rename handling and the pane fallback."""

    def test_state_follows_a_pane_to_its_new_name(self):
        seats = {"old@demo": seat(), "new@demo": seat()}
        self.watch(seats, ["old"], Scan({"old": self.worker()}))
        found = self.watch(seats, ["old"], Scan({"new": self.worker(tail="step 1")}), 31)
        self.assertEqual(found.reasons, [{"code": "stall_likely", "subject": "new"}])
        self.assertNotIn("output_hash", seats["old@demo"])
        self.assertEqual(found.warnings, [])

    def test_a_rename_to_a_name_with_no_seat_record_drops_the_state(self):
        seats = {"old@demo": seat()}
        self.watch(seats, ["old"], Scan({"old": self.worker()}))
        self.watch(seats, ["old"], Scan({"new": self.worker()}), 1)
        self.assertNotIn("output_hash", seats["old@demo"])

    def test_a_pane_herdr_shows_outside_the_scope_loses_its_state(self):
        seats = {"w1@demo": seat()}
        self.watch(seats, ["w1"], Scan({"w1": self.worker()}))
        found = self.watch(seats, ["w1"], Scan(elsewhere=frozenset({"p1"})), 1)
        self.assertEqual((seats["w1@demo"].get("output_hash"), found.warnings), (None, []))

    def test_a_pane_herdr_lists_without_an_agent_is_tracked_until_it_is_back_at_its_shell(self):
        seats = {"w1@demo": seat()}
        self.watch(seats, ["w1"], Scan({"w1": self.worker()}))
        running = Scan(bare={"p1": self.worker(at_shell=False)})
        self.assertEqual(self.watch(seats, ["w1"], running, 31).reasons[0]["code"], "stall_likely")
        unreadable = Scan(bare={"p1": self.worker(at_shell=None)})
        self.assertEqual(self.watch(seats, ["w1"], unreadable, 32).reasons[0]["code"], "stall_likely")
        shell = Scan(bare={"p1": self.worker(at_shell=True)})
        found = self.watch(seats, ["w1"], shell, 33)
        self.assertEqual((found.reasons, "output_hash" in seats["w1@demo"]), ([], False))

    def test_a_bare_pane_is_a_present_name_and_not_a_miss(self):
        seats = {"w1@demo": seat(watch={"state": "missing", "misses": 2}, pane="p1")}
        self.watch(seats, ["w1"], Scan(bare={"p1": self.worker(at_shell=False)}))
        self.assertEqual(seats["w1@demo"]["watch"], {"state": "watched", "misses": 0})


class MissTests(WatchCase):
    """The watch list's miss count."""

    def test_a_listed_name_that_is_missing_counts_each_tick_and_is_dropped_at_the_limit(self):
        seats = {"w1@demo": seat(pane="p1")}
        for tick in (1, 2):
            found = self.watch(seats, ["w1"], Scan())
            self.assertEqual((found.warnings, found.drops, found.events[0][0]),
                             ([{"code": "watch_miss", "subject": "w1", "count": tick}], [], "watch_miss"))
        found = self.watch(seats, ["w1"], Scan())
        self.assertEqual((seats["w1@demo"]["watch"], found.drops), ({"state": "missing", "misses": 3}, ["w1@demo"]))

    def test_a_failed_drop_is_retried_without_a_second_event(self):
        seats = {"w1@demo": seat(watch={"state": "missing", "misses": 3}, pane="p1")}
        found = self.watch(seats, ["w1"], Scan())
        self.assertEqual((found.drops, found.events, seats["w1@demo"]["watch"]["misses"]), (["w1@demo"], [], 3))

    def test_the_name_coming_back_resets_the_count(self):
        seats = {"w1@demo": seat(watch={"state": "missing", "misses": 2}, pane="p1")}
        self.watch(seats, ["w1"], Scan({"w1": self.worker()}))
        self.assertEqual(seats["w1@demo"]["watch"], {"state": "watched", "misses": 0})

    def test_dropped_and_released_seats_are_not_counted(self):
        for state in ("dropped", "released"):
            with self.subTest(state=state):
                seats = {"w1@demo": seat(watch={"state": state, "misses": 0}, pane="p1")}
                found = self.watch(seats, ["w1"], Scan())
                self.assertEqual((found.warnings, seats["w1@demo"]["watch"]["state"]), ([], state))

    def test_a_workspace_agent_that_is_not_listed_is_not_counted_when_it_disappears(self):
        seats = {"w1@demo": seat(pane="p1")}
        found = self.watch(seats, [], Scan({"w2": self.worker()}))
        self.assertEqual((found.warnings, "watch" in seats["w1@demo"]), ([], False))
        found = self.watch({"w1@demo": seat()}, ["w1"], Scan())
        self.assertEqual(found.warnings[0]["code"], "watch_miss")


class PaneEntryTests(WatchCase):
    """A seat herdr cannot name is listed as `pane:<id>`."""

    def test_a_pane_entry_is_tracked_by_its_id_even_when_herdr_shows_no_agent(self):
        seats = {"pane:p1@demo": seat()}
        found = self.watch(seats, ["pane:p1"], Scan(bare={"p1": self.worker(at_shell=False)}))
        self.assertEqual((found.warnings, seats["pane:p1@demo"]["pane"]), ([], "p1"))

    def test_a_missing_pane_entry_is_flagged_and_dropped_with_its_pane_subject(self):
        seats = {"pane:p1@demo": seat()}
        for _ in range(3):
            found = self.watch(seats, ["pane:p1"], Scan())
        self.assertEqual((found.warnings[0]["subject"], found.drops), ("pane:p1", ["pane:p1@demo"]))
