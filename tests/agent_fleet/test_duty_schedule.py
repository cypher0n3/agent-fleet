"""When a duty is due."""

import os
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .event_support import load

duty_schedule = load("duty_schedule")
Duty = duty_schedule.Duty
UTC = timezone.utc
SINCE = datetime(2026, 1, 1, tzinfo=UTC)


class LocalZone(unittest.TestCase):
    """Runs a test in New York time, whatever the host zone."""

    def setUp(self):
        self.old = os.environ.get("TZ")
        os.environ["TZ"] = "America/New_York"
        time.tzset()
        self.addCleanup(self.restore)

    def restore(self):
        """Put the host zone back."""
        if self.old is None:
            del os.environ["TZ"]
        else:
            os.environ["TZ"] = self.old
        time.tzset()


class EveryTests(unittest.TestCase):
    """The `every_minutes` cadence."""

    duty = Duty("d", Path("r"), 90, every_minutes=60)

    def test_a_duty_never_woken_is_due_at_once_and_after_a_wake_when_the_interval_has_passed(self):
        now = SINCE + timedelta(minutes=5)
        self.assertTrue(duty_schedule.due(self.duty, None, SINCE, now))
        self.assertFalse(duty_schedule.due(self.duty, now, SINCE, now + timedelta(minutes=59)))
        self.assertTrue(duty_schedule.due(self.duty, now, SINCE, now + timedelta(minutes=60)))


class AtTests(LocalZone):
    """The `at` times, in local wall-clock time."""

    duty = Duty("d", Path("r"), 90, at=("09:00", "17:30"))

    @staticmethod
    def local(day, hour, minute=0):
        """Return a New York wall-clock instant."""
        return datetime(2026, 12, day, hour, minute).astimezone()

    def test_the_most_recent_occurrence_decides_even_across_midnight(self):
        self.assertEqual(duty_schedule.latest_at(self.duty, self.local(10, 12)), self.local(10, 9))
        self.assertEqual(duty_schedule.latest_at(self.duty, self.local(10, 8)), self.local(9, 17, 30))
        self.assertEqual(duty_schedule.latest_at(Duty("d", Path("r"), 90, at=("23:00",)), self.local(10, 1)),
                         self.local(9, 23))
        self.assertIsNone(duty_schedule.latest_at(Duty("d", Path("r"), 90, every_minutes=5), self.local(10, 1)))

    def test_due_when_an_occurrence_came_after_the_last_wake_and_never_twice_for_one_occurrence(self):
        since = self.local(1, 0)
        self.assertFalse(duty_schedule.due(self.duty, self.local(10, 9, 5), since, self.local(10, 12)))
        self.assertTrue(duty_schedule.due(self.duty, self.local(10, 8), since, self.local(10, 9, 1)))
        self.assertTrue(duty_schedule.due(self.duty, self.local(7, 10), since, self.local(10, 8)))
        self.assertTrue(duty_schedule.due(self.duty, None, since, self.local(1, 9, 30)))
        self.assertFalse(duty_schedule.due(self.duty, None, self.local(1, 9, 30), self.local(1, 12)))
        self.assertFalse(duty_schedule.due(Duty("d", Path("r"), 90, at=("23:00",)), None, since, self.local(1, 1)))

    def test_a_time_the_spring_change_skips_fires_just_after_the_gap(self):
        gap = Duty("d", Path("r"), 90, at=("02:30",))
        before = datetime(2026, 3, 8, 6, 59, tzinfo=UTC)
        after = datetime(2026, 3, 8, 7, 30, tzinfo=UTC)
        since = datetime(2026, 3, 7, 12, tzinfo=UTC)
        self.assertFalse(duty_schedule.due(gap, since, since, before))
        self.assertTrue(duty_schedule.due(gap, since, since, after))

    def test_a_time_the_autumn_change_repeats_fires_on_its_first_pass_only(self):
        repeat = Duty("d", Path("r"), 90, at=("01:30",))
        first = datetime(2026, 11, 1, 5, 30, tzinfo=UTC)
        second = datetime(2026, 11, 1, 6, 30, tzinfo=UTC)
        since = datetime(2026, 10, 31, 12, tzinfo=UTC)
        self.assertTrue(duty_schedule.due(repeat, since, since, first))
        self.assertFalse(duty_schedule.due(repeat, first, since, second))


class QuietTests(LocalZone):
    """Quiet hours."""

    @staticmethod
    def at(hour, minute=0):
        """Return a New York wall-clock instant."""
        return datetime(2026, 12, 10, hour, minute).astimezone()

    def test_a_span_inside_one_day_and_one_that_wraps_midnight(self):
        self.assertFalse(duty_schedule.in_quiet(None, self.at(3)))
        day = ("09:00", "17:00")
        self.assertEqual([duty_schedule.in_quiet(day, self.at(hour)) for hour in (8, 9, 16, 17)],
                         [False, True, True, False])
        night = ("22:00", "07:00")
        self.assertEqual([duty_schedule.in_quiet(night, self.at(hour)) for hour in (21, 22, 3, 6, 7, 12)],
                         [False, True, True, True, False, False])

    def test_a_clock_text_must_be_hh_mm(self):
        for text in ("9:00", "0900", "09:0", "ab:cd", "09:00:00", "24:00"):
            with self.subTest(text=text), self.assertRaises(ValueError):
                duty_schedule.clock_time(text)


class RoleTests(unittest.TestCase):
    """Which role holds a duty."""

    def test_the_status_note_goes_to_the_admiral_and_the_rest_to_the_quartermaster_else_the_admiral(self):
        qm, adm = type("H", (), {"name": "qm"})(), type("H", (), {"name": "adm"})()
        note, other = Duty("status-note", Path("r"), 1, every_minutes=1), Duty("pace", Path("r"), 1, every_minutes=1)
        both = {"quartermaster": qm, "admiral": adm}
        self.assertEqual(duty_schedule.scope_of(note, both), ("admiral_duty", "adm"))
        self.assertEqual(duty_schedule.scope_of(other, both), ("duty", "qm"))
        self.assertEqual(duty_schedule.scope_of(other, {"admiral": adm}), ("duty", "adm"))
        self.assertIsNone(duty_schedule.scope_of(note, {"quartermaster": qm}))
        self.assertIsNone(duty_schedule.scope_of(other, {}))
