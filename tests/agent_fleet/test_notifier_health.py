"""Tests of the notifier's degraded conditions and the `delivery` event data.

Cites R-FLEET-041, docs/specs/fleet-notifications.md#failure, docs/specs/fleet-budget.md#delivery-book.
"""

import unittest

from agent_fleet_lib.errors import UsageError

from .support import load

health = load("notifier_health")
OK = health.Found("on", True, True)


class ConditionTests(unittest.TestCase):
    """Which conditions hold."""

    def test_a_healthy_notifier_holds_none(self):
        self.assertEqual(health.conditions(OK), set())

    def test_each_condition(self):
        self.assertEqual(health.conditions(health.Found("on", False, True)), {"notifier_missing"})
        self.assertEqual(health.conditions(health.Found("on", True, False)), {"notifier_session_unreachable"})
        self.assertEqual(health.conditions(health.Found("on", True, True, send_failed=True)), {"notifier_failing"})
        self.assertEqual(health.conditions(health.Found("on", False, False, send_failed=True)),
                         {"notifier_missing", "notifier_session_unreachable"})

    def test_a_later_good_send_ends_failing(self):
        self.assertEqual(health.conditions(health.Found("on", True, True, send_failed=True, sent_ok=True)), set())

    def test_off_and_auto_resolving_to_off_end_all_three(self):
        for mode in ("off", "auto"):
            self.assertEqual(health.conditions(health.Found(mode, False, False, send_failed=True)), set())


class ReconcileTests(unittest.TestCase):
    """One event per episode."""

    def test_an_episode_writes_degraded_once_and_recovered_once(self):
        bad = health.Found("on", False, True)
        entries, events = health.reconcile({}, bad, "2026-12-27T10:00:00-05:00")
        self.assertEqual(events, [("degraded", {"component": "notifier", "condition": "notifier_missing"})])
        self.assertEqual(entries["notifier_missing"]["since"], "2026-12-27T10:00:00-05:00")
        again, events = health.reconcile(entries, bad, "2026-12-27T10:05:00-05:00")
        self.assertEqual((again, events), (entries, []))
        entries, events = health.reconcile(again, OK, "2026-12-27T10:10:00-05:00")
        self.assertEqual((entries, events), ({}, [("recovered", {"component": "notifier",
                                                                 "condition": "notifier_missing"})]))

    def test_one_condition_can_replace_another(self):
        stored, _ = health.reconcile({}, health.Found("on", False, True), "t1")
        entries, events = health.reconcile(stored, health.Found("on", True, False), "t2")
        self.assertEqual(list(entries), ["notifier_session_unreachable"])
        self.assertEqual([name for name, _ in events], ["degraded", "recovered"])


class DeliveryTests(unittest.TestCase):
    """The `delivery` event's data."""

    def test_the_required_and_optional_keys(self):
        self.assertEqual(health.delivery_data("w1@demo", "delivered"), {"recipient": "w1@demo",
                                                                        "outcome": "delivered"})
        self.assertEqual(health.delivery_data("w1@demo", "blocked", "main", "stop-1", "ci"),
                         {"recipient": "w1@demo", "outcome": "blocked", "pool": "main", "alert": "stop-1",
                          "topic": "ci"})

    def test_an_error_code_is_an_outcome_and_anything_else_is_refused(self):
        self.assertEqual(health.delivery_data("a@b", "meter_unreadable")["outcome"], "meter_unreadable")
        with self.assertRaises(UsageError):
            health.delivery_data("a@b", "maybe")


if __name__ == "__main__":
    unittest.main()
