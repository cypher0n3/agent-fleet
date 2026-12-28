"""Tests of waiting for a target: the delays, the hard stops, and the timeout.

Cites R-SEND-016 (the delay starts at the interval and doubles to 30 seconds with jitter; `--wait 0` is one
attempt), R-SEND-009 (an uncertain send is never retried), R-STATE-016 (a reason waiting cannot clear stops the wait),
R-OUT-013 (a refusal is told apart by its reason, never by its message).
"""

import random
import unittest

from agent_fleet_lib.errors import FleetError
from herdr_lib import outcomes, waiting

from .support import HerdrCase


class DelayTests(unittest.TestCase):
    """The back-off."""

    def test_delays_double_to_the_cap_with_jitter_inside_its_band(self):
        rng = random.Random(3)
        gen = waiting.delays(2.0, rng)
        values = [next(gen) for _ in range(7)]
        base = [2, 4, 8, 16, 30, 30, 30]
        for value, expected in zip(values, base):
            self.assertTrue(expected * 0.8 <= value <= expected * 1.2, (value, expected))

    def test_a_zero_first_delay_stays_zero(self):
        gen = waiting.delays(0.0, random.Random(1))
        self.assertEqual([next(gen) for _ in range(3)], [0.0, 0.0, 0.0])

    def test_hard_means_not_a_send_reason_a_stop_reason_or_a_hard_outcome(self):
        for code in ("no_profile", "own_pane", "herdr_error", "target_missing", "send_failed_after_typing",
                     "invalid_input"):
            self.assertTrue(waiting.is_hard(outcomes.refuse(code, "x")), code)
        self.assertTrue(waiting.is_hard(FleetError("file_missing", "x")))
        for code in ("typed_text", "working", "blocked", "recheck"):
            self.assertFalse(waiting.is_hard(outcomes.refuse(code, "x")), code)


class WaiterTests(HerdrCase):
    """The retry loop."""

    def waiter(self, wait: float, seen: list | None = None) -> waiting.Waiter:
        """Return a waiter over the fake clock."""
        hook = (lambda error, attempts: seen.append((error.code, attempts))) if seen is not None else None
        return waiting.Waiter(self.ctx, wait, 2.0, hook)

    def test_a_passing_attempt_returns_at_once(self):
        waiter = self.waiter(10)
        waiter.until_ready(lambda: None)
        self.assertEqual((waiter.attempts, waiter.waited(), waiter.last), (1, 0.0, None))

    def test_wait_zero_is_one_attempt_then_a_timeout_with_the_last_refusal(self):
        def refuse():
            raise outcomes.refuse("typed_text", "x")
        waiter = self.waiter(0)
        with self.assertRaises(waiting.WaitTimeout) as caught:
            waiter.until_ready(refuse)
        self.assertEqual((waiter.attempts, caught.exception.last.code), (1, "typed_text"))
        self.assertEqual(str(caught.exception), "x")

    def test_it_retries_with_sleeps_until_the_wait_runs_out(self):
        seen: list = []

        def refuse():
            raise outcomes.refuse("working", "x")
        waiter = self.waiter(10, seen)
        with self.assertRaises(waiting.WaitTimeout):
            waiter.until_ready(refuse)
        self.assertGreater(waiter.attempts, 2)
        self.assertEqual(seen[0], ("working", 1))
        self.assertAlmostEqual(self.clock.now - waiter.start, 10.0, places=6)
        self.assertLessEqual(max(self.clock.sleeps), 10)

    def test_a_retry_passes_when_the_target_becomes_ready(self):
        calls = []

        def attempt():
            calls.append(1)
            if len(calls) < 3:
                raise outcomes.refuse("typed_text", "x")
        waiter = self.waiter(60)
        waiter.until_ready(attempt)
        self.assertEqual((waiter.attempts, len(self.clock.sleeps)), (3, 2))

    def test_a_hard_error_is_raised_at_once(self):
        def refuse():
            raise outcomes.refuse("no_profile", "x")
        with self.assertRaises(FleetError) as caught:
            self.waiter(60).until_ready(refuse)
        self.assertEqual(caught.exception.code, "no_profile")
        self.assertEqual(self.clock.sleeps, [])

    def test_a_recheck_loops_without_sleeping_or_recording_a_refusal(self):
        calls = []

        def attempt():
            calls.append(1)
            if len(calls) == 1:
                raise outcomes.refuse("recheck", "x")
        waiter = self.waiter(0)
        waiter.until_ready(attempt)
        self.assertEqual((waiter.attempts, self.clock.sleeps, waiter.last), (2, [], None))


if __name__ == "__main__":
    unittest.main()
