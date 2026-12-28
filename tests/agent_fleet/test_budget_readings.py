"""Tests of the stored readings: what is stored and when, the slots, the 24-hour list, the status, the amount spent.

Cites R-FLEET-106, R-FLEET-107, R-FLEET-113, R-STATE-026, R-STATE-015.
"""

import unittest
from datetime import timedelta

from agent_fleet_lib import schema_lite

from .budget_support import START, BudgetCase, budget_readings as readings, instant, owned_state, reading

HOUR = timedelta(hours=1)


def failed(at=START, error="command_failed", dry_run=False):
    """Return an unreadable reading."""
    return {"read_at": instant(at), "result": "unreadable", "dry_run": dry_run, "error": error}


class StoreTests(BudgetCase):
    """Storing a reading."""

    def test_the_first_reading_fills_every_slot(self):
        body = {}
        stored, was = readings.store(body, "main", reading(), 168)
        self.assertTrue(was)
        record = body["main"]
        for slot in ("latest", "latest_ok", "latest_live", "latest_settled", "last_no_drift", "day_start"):
            self.assertEqual(record[slot], stored)
        self.assertEqual(record["recent"], [stored])
        self.assertEqual(schema_lite.iter_errors({"schema": 1, "kind": "agent-fleet-monitor-state",
                                                  "readings": body}, owned_state.PARTIAL_SCHEMA.root), [])

    def test_an_unchanged_reading_is_not_stored_but_a_new_day_is(self):
        body = {}
        readings.store(body, "main", reading(), 168)
        again, was = readings.store(body, "main", reading(read_at=START + timedelta(minutes=5)), 168)
        self.assertFalse(was)
        self.assertEqual(body["main"]["latest"]["read_at"], instant(START))
        self.assertEqual(again["drift"], "none")
        _, new_day = readings.store(body, "main", reading(read_at=START + timedelta(days=1)), 168)
        self.assertTrue(new_day)
        self.assertEqual(body["main"]["day_start"]["read_at"], instant(START + timedelta(days=1)))

    def test_a_forced_reading_is_stored(self):
        body = {}
        readings.store(body, "main", reading(), 168)
        self.assertTrue(readings.store(body, "main", reading(read_at=START + HOUR), 168, force=True)[1])

    def test_a_moving_pending_window_is_not_a_change_but_a_moved_value_is(self):
        body = {}
        pending = reading(used=0, start=START - timedelta(minutes=5), resets=START + timedelta(days=7))
        readings.store(body, "main", pending, 168)
        near = reading(used=0, start=START - timedelta(minutes=4), resets=START + timedelta(days=7, minutes=2),
                       read_at=START + timedelta(minutes=1))
        self.assertFalse(readings.store(body, "main", near, 168)[1])
        self.assertTrue(readings.store(body, "main", {**near, "used": 2}, 168)[1])

    def test_a_pending_reading_is_not_settled_and_drift_blocks_last_no_drift(self):
        body = {}
        pending = reading(used=0, start=START - timedelta(minutes=5), resets=START + timedelta(days=7))
        readings.store(body, "main", pending, 168)
        self.assertIsNone(body["main"]["latest_settled"])
        self.assertIsNotNone(body["main"]["last_no_drift"])
        stored, _ = readings.store(body, "main", reading(used=9, start=START - timedelta(days=1),
                                                         resets=START + timedelta(days=2)), 168)
        self.assertEqual(stored["drift"], "mismatch")
        self.assertEqual(body["main"]["last_no_drift"], pending | {"drift": "none"} | {})

    def test_unreadable_readings_keep_the_good_slots_and_a_dry_run_is_not_live(self):
        body = {}
        good, _ = readings.store(body, "main", reading(), 168)
        bad = failed(START + HOUR)
        self.assertTrue(readings.store(body, "main", bad, 168)[1])
        self.assertEqual((body["main"]["latest"], body["main"]["latest_ok"]), (bad, good))
        self.assertFalse(readings.store(body, "main", failed(START + 2 * HOUR), 168)[1])
        self.assertTrue(readings.store(body, "main", failed(START + 2 * HOUR, "invalid_output"), 168)[1])
        dry, _ = readings.store(body, "main", reading(used=50, read_at=START + 3 * HOUR, dry_run=True), 168)
        self.assertEqual(body["main"]["latest_ok"], dry)
        self.assertNotEqual(body["main"]["latest_live"], dry)

    def test_recent_keeps_a_day(self):
        body = {}
        readings.store(body, "main", reading(used=1), 168)
        readings.store(body, "main", reading(used=2, read_at=START + HOUR), 168)
        readings.store(body, "main", reading(used=3, read_at=START + timedelta(hours=24, minutes=30)), 168)
        self.assertEqual([item["used"] for item in body["main"]["recent"]], [2, 3])


class SpentTests(unittest.TestCase):
    """The amount spent."""

    def test_a_used_reading_is_its_own_value(self):
        self.assertEqual(readings.spent(reading(used=12), []), 12)
        self.assertEqual(readings.spent(reading(used=12, type="used_amount"), []), 12)

    def test_a_balance_is_the_first_balance_of_the_window_less_the_current_one(self):
        first = reading(used=30, type="balance_amount")
        now = reading(used=22, type="balance_amount", read_at=START + HOUR)
        other_window = reading(used=99, type="balance_amount", start=START - timedelta(days=40))
        self.assertEqual(readings.spent(now, [other_window, first, now]), 8)
        self.assertEqual(readings.spent(now, []), 0)
        self.assertEqual(readings.spent(reading(used=40, type="balance_amount"), [first]), 0)


class StatusTests(unittest.TestCase):
    """Whether a pool's reading is usable."""

    def test_no_reading_is_unknown(self):
        self.assertEqual(readings.status(None, None, 1800, START), {"status": "unknown", "reason": "no reading"})
        self.assertEqual(readings.status({"latest_ok": None, "latest": None}, None, 1800, START)["status"],
                         "unknown")

    def test_fresh_stale_and_unreadable(self):
        good = reading()
        record = {"latest_ok": good, "latest": good}
        self.assertEqual(readings.status(record, None, 1800, START + timedelta(minutes=10)),
                         {"status": "ok", "used": 40, "age_seconds": 600})
        stale = readings.status(record, None, 1800, START + HOUR)
        self.assertEqual((stale["status"], stale["used"], stale["age_seconds"]), ("stale", 40, 3600))
        self.assertIn("1800", stale["reason"])
        record["latest"] = failed(START + timedelta(minutes=5), "command_timeout")
        down = readings.status(record, None, 1800, START + timedelta(minutes=10))
        self.assertEqual((down["status"], down["reason"], down["used"]), ("unknown", "command_timeout", 40))

    def test_the_watchs_newer_sample_keeps_a_pool_fresh(self):
        record = {"latest_ok": reading(), "latest": reading()}
        sample = {"used": 41, "read_at": instant(START + timedelta(minutes=50))}
        found = readings.status(record, sample, 1800, START + timedelta(minutes=55))
        self.assertEqual((found["status"], found["used"], found["age_seconds"]), ("ok", 41, 300))
        self.assertEqual(readings.status(None, sample, 1800, START + timedelta(minutes=55))["status"], "ok")


if __name__ == "__main__":
    unittest.main()
