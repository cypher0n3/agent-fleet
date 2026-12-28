"""Tests of the event writer the budget and notifier tools use.

Cites R-STATE-026, R-FMT-004.
"""

import unittest

from .budget_support import START, BudgetCase, read_yaml
from .support import load

event_audit = load("event_audit")


class AuditTests(BudgetCase):
    """One event appended to the fleet's log."""

    def test_the_subject_is_the_first_name_the_data_holds_else_the_event(self):
        self.assertEqual(event_audit.subject_of("meter", {"pool": "main", "id": "x"}), "main")
        self.assertEqual(event_audit.subject_of("budget_end", {"id": "x"}), "x")
        self.assertEqual(event_audit.subject_of("delivery", {"recipient": "a@b", "outcome": "delivered"}), "a@b")
        self.assertEqual(event_audit.subject_of("degraded", {"component": "notifier", "condition": "c"}), "notifier")
        self.assertEqual(event_audit.subject_of("note", {"count": 3}), "note")

    def test_the_writer_appends_a_checked_entry_with_its_actor_and_detail(self):
        audit = event_audit.writer(self.env, "qm", self.clock, "bond@qm")
        audit("meter_up", {"pool": "main"})
        audit("meter_up", {"pool": "paid"}, "one line")
        events = read_yaml(self.dir / "state" / "fleet-monitor" / "qm" / "event_log.yaml")["events"]
        self.assertEqual([(item["event"], item["subject"], item["actor"]) for item in events],
                         [("meter_up", "main", "bond@qm"), ("meter_up", "paid", "bond@qm")])
        self.assertEqual(events[1]["detail"], "one line")
        self.assertEqual(events[0]["at"], "2026-12-27T10:00:00-05:00")
        self.assertEqual(START, self.now)


if __name__ == "__main__":
    unittest.main()
