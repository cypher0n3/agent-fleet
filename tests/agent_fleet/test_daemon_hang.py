"""The hang watch inside the daemon's tick."""

import re

from .daemon_support import DaemonCase, FakeBoard, FakeWatcher, daemon_ports, hang_watch, sent
from .event_support import monitor_state

Kind, Scan, Sighting = hang_watch.Kind, hang_watch.Scan, hang_watch.Sighting
VERIFIED = Kind(verified=True, ignore=(re.compile(r"\d+s"),))


def worker(status="working", tail="step"):
    """Return a sighting of the worker's pane."""
    return Sighting("p1", status, "claude", tail)


class HangCase(DaemonCase):
    """A daemon with a watcher, one worker seat, and a board that has no work."""

    def setUp(self):
        super().setUp()
        self.board = FakeBoard({})
        self.watcher = FakeWatcher(["w1"], Scan({"w1": worker()}), VERIFIED)
        self.policy = daemon_ports.Policy(tick_seconds=60, cooldown_seconds=1, max_prompts_per_hour=1,
                                          duties=daemon_ports.Duties(100000), captains=("captain",),
                                          hang=hang_watch.Settings(stall_seconds=600, miss_ticks=2,
                                                                   min_minutes_between_wakes=30))
        monitor_state.update(self.state, "seat_watch", lambda body: body["seats"].update(
            {"w1@demo": {"state": "working", "tui": "claude"}}), self.stamp())

    def seat(self):
        """Return the stored seat record."""
        return self.stored()["seats"]["w1@demo"]


class StallTests(HangCase):
    """Stall and blocked wakes."""

    def test_a_stalled_worker_wakes_the_captain_once_per_spacing(self):
        daemon = self.run_tick()
        self.assertEqual(self.entries()[0]["reason"]["code"], "no_reason")
        self.tick(minutes=11)
        self.sender.reports.append(sent("w1"))
        daemon.tick()
        entry = self.entries()[-1]
        self.assertEqual((entry["decision"], entry["reasons"]), ("wake", [{"code": "stall_likely", "subject": "w1"}]))
        self.assertEqual(self.captain()["cadence"]["hang_at"], self.stamp())
        self.tick(minutes=29)
        daemon.tick()
        self.assertEqual(self.entries()[-1]["reason"]["code"], "no_reason")
        self.tick(minutes=2)
        self.sender.reports.append(sent("w2"))
        daemon.tick()
        self.assertEqual(self.entries()[-1]["decision"], "wake")

    def test_a_hang_wake_is_not_held_by_the_hourly_limit(self):
        self.watcher.scanned = Scan({"w1": worker("blocked")})
        daemon = self.run_tick(sent("w1"))
        self.tick(minutes=31)
        self.sender.reports.append(sent("w2"))
        daemon.tick()
        self.assertEqual([item["decision"] for item in self.entries()], ["wake", "wake"])

    def test_the_watch_is_given_the_seat_panes_it_tracks(self):
        self.run_tick()
        self.assertEqual(self.watcher.asked, [("captain", ["w1"], [])])
        self.assertEqual(self.seat()["pane"], "p1")
        self.tick(minutes=1)
        self.watcher.asked.clear()
        self.run_tick()
        self.assertEqual(self.watcher.asked[0][2], ["p1"])

    def test_an_unreadable_herdr_listing_is_a_warning_and_leaves_the_seats_alone(self):
        self.watcher.scanned = daemon_ports.HerdrDown("no herdr")
        self.run_tick()
        self.assertEqual(self.entries()[0]["warnings"], [{"code": "tail_unreadable", "message": "no herdr"}])
        self.assertNotIn("pane", self.seat())

    def test_a_daemon_without_a_watcher_watches_nothing(self):
        self.watcher = None
        self.run_tick()
        self.assertEqual(self.entries()[0]["reason"]["code"], "no_reason")


class MissTests(HangCase):
    """Names that vanish from the listing."""

    def setUp(self):
        super().setUp()
        self.watcher.scanned = Scan()

    def test_a_listed_name_that_stays_missing_is_dropped_from_the_list(self):
        daemon = self.run_tick()
        self.assertEqual(self.entries()[0]["warnings"], [{"code": "watch_miss", "subject": "w1", "count": 1}])
        self.tick(minutes=1)
        daemon.tick()
        self.assertEqual(self.watcher.dropped, [("captain", "w1")])
        self.assertEqual(self.seat()["watch"], {"state": "dropped", "misses": 2})
        self.assertEqual([item["code"] for item in self.entries()[-1]["warnings"]], ["watch_miss", "watch_drop"])

    def test_a_failed_drop_is_retried_and_reported_once(self):
        self.watcher.drop_error = "locked"
        events = []
        self.emit = lambda event, subject, data, detail: events.append((event, subject, data))
        daemon = self.run_tick()
        for _ in range(3):
            self.tick(minutes=1)
            daemon.tick()
        self.assertEqual(len(self.watcher.dropped), 3)
        self.assertEqual([item for item in events if item[0] == "watch_drop_failed"],
                         [("watch_drop_failed", "w1@demo", {"agent": "w1@demo", "misses": 2, "error": "locked"})])
        self.assertEqual([item[0] for item in events].count("watch_miss"), 2)
        self.assertEqual(self.seat()["watch"], {"state": "missing", "misses": 2})
