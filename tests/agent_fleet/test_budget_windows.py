"""Tests of the pool window: state, tolerance, drift, early reset, the window in force, and the mark.

Cites R-FLEET-106, R-FLEET-188, R-FLEET-189, R-FLEET-204, R-FMT-014, P-09.
"""

import unittest
from datetime import timedelta

from agent_fleet_lib import time_forms

from .budget_support import START, budget_windows as windows, instant, reading

HOUR = timedelta(hours=1)


class WindowTests(unittest.TestCase):
    """The window functions."""

    def test_the_tolerance_is_an_hour_or_a_tenth_of_the_window(self):
        self.assertEqual(windows.tolerance(168, 168), HOUR)
        self.assertEqual(windows.tolerance(5, 168), timedelta(minutes=30))
        self.assertEqual(windows.tolerance(None, 4), timedelta(minutes=24))

    def test_same_time_within_the_tolerance(self):
        self.assertTrue(windows.same_time("2026-12-27T10:00:00-05:00", "2026-12-27T10:30:00-05:00", HOUR))
        self.assertFalse(windows.same_time("2026-12-27T10:00:00-05:00", "2026-12-27T11:30:00-05:00", HOUR))

    def test_state_is_pending_only_at_zero_usage_just_after_the_start(self):
        start = instant(START - timedelta(minutes=10))
        self.assertEqual(windows.state(0, start, instant(START)), "pending-start")
        self.assertEqual(windows.state(1, start, instant(START)), "started")
        self.assertEqual(windows.state(0, instant(START - timedelta(minutes=20)), instant(START)), "started")

    def test_drift_mismatch_moved_none(self):
        base = reading(start=START - timedelta(days=1))
        within = HOUR
        self.assertEqual(windows.drift(base, None, 168, within), "none")
        self.assertEqual(windows.drift(base, None, 100, within), "mismatch")
        self.assertEqual(windows.drift(base, None, None, within), "none")
        moved = reading(start=START - timedelta(days=1), resets=START + timedelta(days=6, hours=-1, minutes=-30))
        self.assertEqual(windows.drift(moved, base, None, within), "moved")
        later_start = reading(start=START - timedelta(hours=2), resets=START + timedelta(days=7))
        self.assertEqual(windows.drift(later_start, base, None, within), "none")
        pending = reading(used=0, start=START - timedelta(minutes=5), resets=START + timedelta(days=3))
        self.assertEqual(windows.drift(pending, base, 168, within), "none")

    def test_early_reset(self):
        previous = reading(start=START - timedelta(days=5))
        fresh = reading(used=3, start=START - timedelta(hours=1), resets=START + timedelta(days=7))
        self.assertTrue(windows.early_reset(fresh, previous, HOUR))
        self.assertFalse(windows.early_reset(fresh, None, HOUR))
        self.assertFalse(windows.early_reset(previous, previous, HOUR))
        due = reading(start=START - timedelta(days=7), resets=START - timedelta(minutes=10))
        self.assertFalse(windows.early_reset(fresh, due, HOUR))

    def test_annotate_sets_drift_and_early_reset(self):
        previous = reading(start=START - timedelta(days=5))
        fresh = reading(used=3, start=START - timedelta(hours=1), resets=START + timedelta(days=7))
        annotated = windows.annotate(fresh, previous, 168)
        self.assertEqual((annotated["drift"], annotated["early_reset"]), ("none", True))
        self.assertEqual(windows.annotate(fresh, previous, 100)["drift"], "mismatch")

    def test_window_object_and_record(self):
        found = windows.window_object("main", reading(), 168)
        self.assertEqual(found, {"pool": "main", "state": "started", "start": instant(START - timedelta(days=1)),
                                 "resets_at": instant(START + timedelta(days=6)), "length_hours": 168.0,
                                 "expected_hours": 168, "read_at": instant(START), "drift": "none",
                                 "early_reset": False})
        self.assertIsNone(windows.window_object("x", reading(), None)["expected_hours"])
        self.assertEqual(sorted(windows.record(reading())), ["drift", "early_reset", "read_at", "resets", "start"])

    def test_in_force_follows_a_good_window_while_drift_lasts(self):
        good = reading()
        drifting = {**reading(resets=START + timedelta(days=9)), "drift": "moved"}
        self.assertEqual(windows.in_force(good, None, 168, START), (good["start"], good["resets"]))
        self.assertEqual(windows.in_force(drifting, good, 168, START), (good["start"], good["resets"]))
        expired = windows.in_force(drifting, good, 168, START + timedelta(days=7))
        self.assertEqual(expired[1], drifting["resets"])
        self.assertEqual(time_forms.parse(expired[0]), START + timedelta(days=9) - timedelta(hours=168))
        self.assertEqual(windows.in_force(drifting, None, None, START), (drifting["start"], drifting["resets"]))

    def test_mark_is_a_straight_line_limited_to_zero_through_the_target(self):
        start, resets = instant(START), instant(START + timedelta(hours=100))
        self.assertEqual(windows.mark(100, start, resets, START + timedelta(hours=25)), 25)
        self.assertEqual(windows.mark(80, start, resets, START + timedelta(hours=50)), 40)
        self.assertEqual(windows.mark(100, start, resets, START - timedelta(hours=5)), 0)
        self.assertEqual(windows.mark(100, start, resets, START + timedelta(hours=200)), 100)


if __name__ == "__main__":
    unittest.main()
