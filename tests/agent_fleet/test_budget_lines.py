"""Tests of the day lines, the mark, the pace flags, and the projections.

Cites R-FLEET-111, R-FLEET-188, R-FLEET-191, docs/specs/fleet-budget.md#lines-and-projections.
"""

import unittest
from datetime import datetime, timedelta

from agent_fleet_lib import time_forms

from .budget_support import START, BudgetCase, instant
from .support import load

lines = load("budget_lines")
HOUR = timedelta(hours=1)
QUIET = lines.Quiet(("22:00", "06:00"), ("2026-12-30",))


class WaitingTests(BudgetCase):
    """Waking hours."""

    def test_plain_and_quiet_hours(self):
        midnight = datetime(2026, 12, 27, 0, 0, tzinfo=START.tzinfo)
        self.assertEqual(lines.waking_hours(midnight, midnight + 24 * HOUR, lines.Quiet()), 24)
        self.assertEqual(lines.waking_hours(midnight, midnight + 24 * HOUR, lines.Quiet(("22:00", "06:00"))), 16)
        self.assertEqual(lines.waking_hours(midnight, midnight + 24 * HOUR, lines.Quiet(("09:00", "10:00"))), 23)
        self.assertEqual(lines.waking_hours(midnight, midnight, lines.Quiet()), 0)
        self.assertEqual(lines.waking_hours(midnight + HOUR, midnight, lines.Quiet()), 0)

    def test_a_quiet_day_has_no_waking_time_and_plain_ignores_it(self):
        day = datetime(2026, 12, 30, 0, 0, tzinfo=START.tzinfo)
        self.assertEqual(lines.waking_hours(day, day + 24 * HOUR, QUIET), 0)
        self.assertEqual(lines.waking_hours(day, day + 24 * HOUR, QUIET, plain=True), 24)
        self.assertEqual(lines.waking_hours(day - 12 * HOUR, day + 12 * HOUR, QUIET), 12 - 2)


class DayLineTests(BudgetCase):
    """The day's target and the mark."""

    def setUp(self):
        super().setUp()
        self.start = START - 24 * HOUR
        self.resets = START + 144 * HOUR
        self.window = (self.start, self.resets)

    def line(self, now=START, due=None, first=None, quiet=lines.Quiet(), target=100.0, day_target=None):
        """Return the day line at `now`."""
        aim = lines.aim_time(due, self.start, self.resets)
        return lines.day_line(target, now, self.window, first, aim, quiet, day_target)

    def test_the_aim_is_the_due_time_limited_to_the_reset(self):
        self.assertEqual(lines.aim_time(None, self.start, self.resets), self.resets)
        self.assertEqual(lines.aim_time("start+95h", self.start, self.resets), self.start + 95 * HOUR)
        self.assertEqual(lines.aim_time("start+999h", self.start, self.resets), self.resets)
        self.assertEqual(lines.aim_time(instant(START + 10 * HOUR), self.start, self.resets), START + 10 * HOUR)

    def test_a_day_that_starts_with_the_window_starts_from_zero(self):
        self.window = (START.replace(hour=0), START.replace(hour=0) + 168 * HOUR)
        self.start, self.resets = self.window
        found = self.line(now=START)
        self.assertEqual((found.start_value, round(found.target, 4)), (0.0, round(100 * 24 / 168, 4)))
        self.assertEqual(round(found.mark_at(START), 3), round(found.target * 10 / 24, 3))
        self.assertFalse(found.late_start)

    def test_later_days_rebase_on_the_first_reading_of_the_day(self):
        first = lines.DayStart(30.0, START.replace(hour=0, minute=5))
        found = self.line(first=first)
        self.assertEqual(found.start_value, 30.0)
        remaining = 144 + 10  # hours from midnight to the reset
        self.assertAlmostEqual(found.target, 30 + 70 * 24 / (remaining), places=3)
        self.assertFalse(found.late_start)
        self.assertTrue(self.line(first=lines.DayStart(30.0, START.replace(hour=1))).late_start)
        self.assertEqual(self.line(first=None).start_value, 0.0)

    def test_the_due_time_aims_the_line(self):
        first = lines.DayStart(10.0, START.replace(hour=0, minute=1))
        found = self.line(due="start+48h", first=first)
        # B..P is 10h..? the aim is start+48h = tomorrow 10:00, B is today's midnight
        span = (self.start + 48 * HOUR - START.replace(hour=0)).total_seconds() / 3600
        self.assertAlmostEqual(found.target, 10 + 90 * min(24, span) / span, places=3)

    def test_at_or_past_the_aim_or_the_target_the_line_is_the_target(self):
        self.assertEqual(self.line(due="start+1h").target, 100.0)
        self.assertEqual(self.line(first=lines.DayStart(120.0, START.replace(hour=0))).target, 100.0)
        self.assertEqual(self.line(target=0.0).target, 0.0)

    def test_quiet_hours_weight_the_mark(self):
        first = lines.DayStart(0.0, START.replace(hour=0, minute=1))
        found = self.line(now=START.replace(hour=6), first=first, quiet=lines.Quiet(("22:00", "06:00")))
        self.assertEqual(found.mark_at(START.replace(hour=6)), 0.0)
        self.assertGreater(found.mark_at(START.replace(hour=12)), 0.0)

    def test_a_span_with_no_waking_time_uses_plain_lengths(self):
        everything = lines.Quiet(("00:00", "00:00"), ("2026-12-27", "2026-12-28", "2026-12-29", "2026-12-30",
                                                      "2026-12-31", "2027-01-01", "2027-01-02", "2027-01-03"))
        found = self.line(quiet=everything, first=lines.DayStart(10.0, START.replace(hour=0)))
        self.assertTrue(found.plain)
        self.assertGreater(found.target, 10)
        self.assertGreater(found.mark_at(START), 10)

    def test_a_day_target_replaces_the_line_and_the_mark_is_limited_to_it(self):
        found = self.line(first=lines.DayStart(10.0, START.replace(hour=0)), day_target=40.0)
        self.assertEqual(found.target, 40.0)
        self.assertLessEqual(found.mark_at(START + 20 * HOUR), 40.0)

    def test_the_mark_is_the_target_at_or_past_the_aim(self):
        found = self.line(due="start+1h")
        self.assertEqual(found.mark_at(START), found.target)
        empty = lines.DayLine((START, START + HOUR), START + HOUR, 0.0, 5.0, False, lines.Quiet(("00:00", "23:59")),
                              False)
        self.assertEqual(empty.mark_at(START), 5.0)


class PaceTests(unittest.TestCase):
    """Pace words, flags, the gate's mark, and projections."""

    def test_words(self):
        self.assertEqual(lines.pace_word(50, 50.5), "on the mark")
        self.assertEqual(lines.pace_word(55, 50), "over")
        self.assertEqual(lines.pace_word(40, 50), "behind")

    def test_flags_and_scale(self):
        self.assertEqual(lines.pace_flags(60, 50, 5, 15), ["over_pace"])
        self.assertEqual(lines.pace_flags(30, 50, 5, 15), ["behind_pace"])
        self.assertEqual(lines.pace_flags(30, 50, 5, 15, ceiling=True), [])
        self.assertEqual(lines.pace_flags(60, 50, 5, 15, scale=3.0), [])
        self.assertEqual(lines.pace_flags(50, 50, 5, 15), [])


class ProjectionTests(unittest.TestCase):
    """The three-hour range."""

    def project(self, recent, used=40.0, step=1.0, limit=100):
        """Project at START with the day's lines D=50 and T=100."""
        frame = (START.replace(hour=0), START + 14 * HOUR, START + 100 * HOUR)
        return lines.projection(recent, used, START, step, frame, (50.0, 100.0), limit)

    def test_the_baseline_three_hours_back(self):
        recent = [lines.Sample(START - 4 * HOUR, 30.0), lines.Sample(START - 5 * HOUR, 20.0)]
        found = self.project(recent)
        self.assertEqual(found["rate_per_hour"], {"low": 2.25, "high": 2.75})
        self.assertNotIn("baseline_hours", found)
        self.assertEqual(found["verdict"], "projected_over")
        self.assertIn("exhausts_at", found)

    def test_a_short_baseline_is_stated_and_a_very_short_one_is_unknown(self):
        found = self.project([lines.Sample(START - 2 * HOUR, 38.0)])
        self.assertEqual(found["baseline_hours"], 2.0)
        self.assertEqual(self.project([lines.Sample(START - timedelta(minutes=30), 39.0)]), {"projection": "unknown"})
        self.assertEqual(self.project([]), {"projection": "unknown"})

    def test_a_falling_rate_is_zero_and_verdicts(self):
        flat = self.project([lines.Sample(START - 4 * HOUR, 40.0)], step=0)
        self.assertEqual(flat["rate_per_hour"], {"low": 0.0, "high": 0.0})
        self.assertEqual(flat["verdict"], "projected_miss")
        self.assertNotIn("exhausts_at", flat)
        near = self.project([lines.Sample(START - 4 * HOUR, 40.0)], step=1)
        self.assertEqual(near["verdict"], "projected_miss")
        holds = lines.projection([lines.Sample(START - 4 * HOUR, 36.0)], 40.0, START, 1.0,
                                 (START.replace(hour=0), START + 14 * HOUR, START + 100 * HOUR), (55.0, 100.0))
        self.assertEqual(holds["verdict"], "on_track")

    def test_the_earliest_reading_of_the_day_is_the_baseline_when_none_is_old_enough(self):
        recent = [lines.Sample(START - 2 * HOUR, 38.0), lines.Sample(START - 1 * HOUR, 39.0)]
        found = self.project(recent)
        self.assertEqual(found["baseline_hours"], 2.0)

    def test_exhaustion_is_limited_by_the_cap(self):
        recent = [lines.Sample(START - 4 * HOUR, 30.0)]
        self.assertIn("exhausts_at", self.project(recent, limit=45))
        self.assertNotIn("exhausts_at", self.project(recent, used=100.0, limit=100))
        self.assertEqual(time_forms.parse(self.project(recent, limit=45)["exhausts_at"]) > START, True)


if __name__ == "__main__":
    unittest.main()
