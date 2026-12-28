"""Tests of the meter reader: the command run, the output read, the unreadable codes, the stored reading and event.

Cites R-FLEET-059, R-FLEET-105, R-FLEET-107, R-FLEET-113, R-FLEET-196, R-FLEET-037, R-FMT-014, R-STATE-026.
"""

import subprocess
import sys
import unittest
from datetime import timedelta
from unittest import mock

from agent_fleet_lib import yaml_subset

from .budget_support import START, BudgetCase, budget_policy, instant, meter

GOOD = "used_percent: 61\nwindow_start: 2026-12-26T12:00:00-05:00\nresets_at: 2027-01-02T12:00:00-05:00\n"


def printing(text, status=0):
    """Return a runner that prints text and exits with status."""
    return lambda argv, timeout: (status, text)


class ParseTests(unittest.TestCase):
    """What a meter may print."""

    def test_a_percent_reading(self):
        found = meter.parse(GOOD)
        self.assertEqual(found, {"type": "used_percent", "used": 61, "start": "2026-12-26T12:00:00-05:00",
                                 "resets": "2027-01-02T12:00:00-05:00"})

    def test_times_are_written_in_the_local_offset(self):
        found = meter.parse(GOOD.replace("12:00:00-05:00", "17:00:00+00:00"))
        self.assertEqual(found["start"], "2026-12-26T12:00:00-05:00")

    def test_amounts_and_values_above_100(self):
        self.assertEqual(meter.parse(GOOD.replace("used_percent: 61", "used_percent: 250.5"))["used"], 250.5)
        self.assertEqual(meter.parse(GOOD.replace("used_percent: 61", "used_amount: 12000"))["type"], "used_amount")
        found = meter.parse(GOOD.replace("used_percent: 61", "balance_amount: 4.25"))
        self.assertEqual((found["type"], found["used"]), ("balance_amount", 4.25))

    def test_free_reset_values(self):
        extra = "resets_available: 2\nresets_applicable: true\nresets_expire_at: 2026-12-30T00:00:00+00:00\n"
        found = meter.parse(GOOD + extra)
        self.assertEqual((found["free_resets"], found["applicable"], found["free_expires"]),
                         (2, True, "2026-12-29T19:00:00-05:00"))
        self.assertIs(meter.parse(GOOD + "resets_applicable: 0\n")["applicable"], False)
        self.assertIs(meter.parse(GOOD + "resets_applicable: 3\n")["applicable"], True)

    def test_output_that_is_not_readable_is_refused_with_the_problem(self):
        cases = {
            "not YAML": "a: [\n", "not a mapping": "- 1\n", "no value": GOOD.replace("used_percent: 61\n", ""),
            "two values": GOOD + "used_amount: 3\n", "no start": GOOD.replace("window_start", "other"),
            "no resets": GOOD.replace("resets_at", "other"), "bool": GOOD.replace("61", "true"),
            "string": GOOD.replace("61", "high"), "negative": GOOD.replace("61", "-1"),
            "over 1000": GOOD.replace("61", "1001"), "nan": GOOD.replace("61", ".nan"),
            "start not time": GOOD.replace("2026-12-26T12:00:00-05:00", "soon"),
            "start number": GOOD.replace("window_start: 2026-12-26T12:00:00-05:00", "window_start: 5"),
            "no zone": GOOD.replace("2027-01-02T12:00:00-05:00", "2027-01-02T12:00:00"),
            "reversed": GOOD.replace("2027-01-02", "2026-12-01"),
            "count text": GOOD + "resets_available: many\n", "count negative": GOOD + "resets_available: -1\n",
            "count bool": GOOD + "resets_available: true\n", "applicable text": GOOD + "resets_applicable: soon\n",
            "applicable negative": GOOD + "resets_applicable: -2\n", "expiry text": GOOD + "resets_expire_at: 5\n",
        }
        for name, text in cases.items():
            with self.subTest(name=name), self.assertRaises(ValueError):
                meter.parse(text)


class ReadTests(unittest.TestCase):
    """One run of a meter command."""

    def test_an_ok_reading(self):
        found, detail = meter.read(["m"], 5, START, False, printing(GOOD))
        self.assertIsNone(detail)
        self.assertEqual(found["result"], "ok")
        self.assertEqual((found["read_at"], found["dry_run"], found["used"]), (instant(START), False, 61))

    def test_each_failure_has_its_code(self):
        def timeout(argv, seconds):
            raise meter.Timeout("slow")

        def missing(argv, seconds):
            raise FileNotFoundError("no such command")

        cases = [(printing("", 3), "command_failed", "exited 3"), (timeout, "command_timeout", "slow"),
                 (missing, "command_failed", "did not start"), (printing("junk"), "invalid_output", "not YAML")]
        for run, code, text in cases:
            with self.subTest(code=code, text=text):
                found, detail = meter.read(["m"], 5, START, True, run)
                self.assertEqual((found["result"], found["error"], found["dry_run"]), ("unreadable", code, True))
                self.assertIn(text, detail)


class RunCommandTests(unittest.TestCase):
    """The real process runner."""

    def test_output_and_exit_status(self):
        self.assertEqual(meter.run_command([sys.executable, "-c", "print('hi')"], 10), (0, "hi\n"))
        self.assertEqual(meter.run_command([sys.executable, "-c", "raise SystemExit(4)"], 10)[0], 4)

    def test_a_slow_command_and_what_it_started_are_killed(self):
        code = ("import subprocess, sys, time; "
                "subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)']); time.sleep(30)")
        with self.assertRaises(meter.Timeout):
            meter.run_command([sys.executable, "-c", code], 0.5)

    def test_a_command_that_is_gone_before_the_kill(self):
        process = mock.MagicMock()
        process.__enter__.return_value = process
        process.pid = 999999999
        process.communicate.side_effect = [subprocess.TimeoutExpired("m", 1), ("", None)]
        with mock.patch.object(subprocess, "Popen", return_value=process), \
                mock.patch.object(meter.os, "killpg", side_effect=ProcessLookupError):
            with self.assertRaises(meter.Timeout):
                meter.run_command(["m"], 1)


class ObserveTests(BudgetCase):
    """Reading, storing, and the audit event."""

    def setUp(self):
        super().setUp()
        self.make_state()
        self.pool = budget_policy.load(self.dir / "config" / "agent-fleet" / "fleets" / "qm" / "policy.yaml")[0].pool(
            "main")
        self.events = []

    def audit(self, event, data):
        """Collect an event."""
        self.events.append((event, data))

    def test_an_ok_reading_is_stored_and_written_once(self):
        found, detail = meter.observe(self.pool, self.state, self.audit, START, run=printing(GOOD))
        self.assertIsNone(detail)
        stored = self.state_body()["readings"]["main"]
        self.assertEqual(stored["latest"], found)
        self.assertEqual(self.events, [("meter", {"pool": "main", "read_at": instant(START), "result": "ok",
                                                  "used": 61, "start": "2026-12-26T12:00:00-05:00",
                                                  "resets": "2027-01-02T12:00:00-05:00"})])
        meter.observe(self.pool, self.state, self.audit, START + timedelta(minutes=5), run=printing(GOOD))
        self.assertEqual(len(self.events), 1)
        meter.observe(self.pool, self.state, self.audit, START + timedelta(minutes=5), run=printing(GOOD), force=True)
        self.assertEqual(len(self.events), 2)

    def test_an_unreadable_reading_is_stored_with_its_detail(self):
        found, _ = meter.observe(self.pool, self.state, self.audit, START, run=printing("", 2), dry_run=True)
        self.assertEqual((found["error"], found["dry_run"]), ("command_failed", True))
        self.assertEqual(self.events[0][1]["error"], "command_failed")
        self.assertEqual(sorted(self.events[0][1]), ["error", "pool", "read_at", "result"])
        self.assertEqual(self.state_body()["readings"]["main"]["latest_live"], None)

    def test_the_event_carries_the_free_reset_values(self):
        extra = GOOD + "resets_available: 1\nresets_applicable: true\nresets_expire_at: 2026-12-30T00:00:00-05:00\n"
        meter.observe(self.pool, self.state, self.audit, START, run=printing(extra))
        data = self.events[0][1]
        self.assertEqual((data["free_resets"], data["applicable"], data["free_expires"]),
                         (1, True, "2026-12-30T00:00:00-05:00"))
        self.assertEqual(yaml_subset.loads(yaml_subset.dumps(data))["pool"], "main")


if __name__ == "__main__":
    unittest.main()
