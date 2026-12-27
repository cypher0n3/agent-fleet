"""Tests of stored times and compact times.

Cites R-FMT-014, R-FMT-016, R-FMT-017, R-FMT-035.
"""

import os
import time
import unittest
from datetime import datetime, timedelta, timezone

from agent_fleet_lib import time_forms
from agent_fleet_lib.errors import FleetError


class LocalZone(unittest.TestCase):
    """Run each test with the host zone fixed to UTC-5."""

    def setUp(self):
        self.saved = os.environ.get("TZ")
        os.environ["TZ"] = "EST5"
        time.tzset()

    def tearDown(self):
        if self.saved is None:
            del os.environ["TZ"]
        else:
            os.environ["TZ"] = self.saved
        time.tzset()


class TimeTests(LocalZone):
    """Stored and compact forms."""

    def test_stored_form_is_local_to_the_second(self):
        moment = datetime(2026, 12, 27, 20, 4, 5, 999999, tzinfo=timezone.utc)
        self.assertEqual(time_forms.format_instant(moment), "2026-12-27T15:04:05-05:00")

    def test_an_offset_replaces_the_local_one(self):
        moment = datetime(2026, 12, 27, 20, 4, 5, tzinfo=timezone.utc)
        self.assertEqual(time_forms.format_instant(moment, timedelta(hours=2)), "2026-12-27T22:04:05+02:00")
        self.assertEqual(time_forms.format_instant(moment, timezone(timedelta(hours=-8))),
                         "2026-12-27T12:04:05-08:00")
        self.assertEqual(time_forms.format_instant(moment, timezone.utc), "2026-12-27T20:04:05+00:00")
        self.assertEqual(time_forms.format_instant(moment, None), "2026-12-27T15:04:05-05:00")

    def test_now_has_an_offset_and_no_z(self):
        text = time_forms.now()
        self.assertRegex(text, r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d[-+]\d\d:\d\d$")
        self.assertIsNotNone(time_forms.now_datetime().tzinfo)

    def test_naive_instants_are_refused(self):
        with self.assertRaises(ValueError):
            time_forms.format_instant(datetime(2026, 1, 1))

    def test_parse(self):
        self.assertEqual(time_forms.parse("2026-12-27T15:04:05-05:00").utcoffset(), timedelta(hours=-5))
        self.assertEqual(time_forms.parse("2026-12-27T20:04:05Z").utcoffset(), timedelta(0))
        for bad in ("2026-12-27T15:04:05", "yesterday", None):
            with self.subTest(bad=bad), self.assertRaises(FleetError) as caught:
                time_forms.parse(bad)
            self.assertEqual(caught.exception.code, "time_invalid")

    def test_compact_form_and_collisions(self):
        moment = datetime(2026, 12, 27, 20, 4, 5, tzinfo=timezone.utc)
        self.assertEqual(time_forms.compact_local(moment), "20261227T150405-0500")
        self.assertEqual(time_forms.unique_compact(moment, set()), "20261227T150405-0500")
        taken = {"20261227T150405-0500", "20261227T150405-0500-2"}
        self.assertEqual(time_forms.unique_compact(moment, taken), "20261227T150405-0500-3")
