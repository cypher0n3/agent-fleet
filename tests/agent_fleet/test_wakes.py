"""Tests of wake ids, wake files, wake records, the ack, and the routine-duties wake.

Cites R-FLEET-065, R-STATE-030, R-STATE-031, R-STATE-026, R-FMT-013, R-FMT-031, R-STATE-060, R-STATE-062,
R-STATE-069, R-STATE-070, OQ-17e, OQ-17f.
"""

import unittest
from datetime import timedelta

from agent_fleet_lib.errors import FleetError, UsageError

from .support import START, FleetCase, duties, inbox, wakes

Draft = wakes.Draft

REASONS = [{"code": "work_pending", "subject": "board"}]


class ComposeTests(FleetCase):
    """The id, the inline body, and the long wake file."""

    def setUp(self):
        super().setUp()
        self.paths = inbox.ensure(self.config, "Captain", False, [])

    def compose(self, text="Look at the board.", taken=(), reasons=None):
        """Compose a wake to the captain."""
        draft = Draft(REASONS if reasons is None else reasons, text, 600)
        return wakes.compose(self.paths, START, "fleet-monitor", "captain@demo", draft, taken)

    def test_a_short_wake_is_inline_with_its_id_and_writes_no_file(self):
        composed = self.compose()
        self.assertEqual(composed.form, "inline")
        self.assertEqual(composed.id, "20261227T100000-0500-fleet-monitor-work-pending")
        self.assertEqual(composed.text.splitlines()[:2], ["WAKE: work_pending:board", f"Wake id: {composed.id}"])
        self.assertEqual(list(self.paths.inbox.glob("*.md")), [])

    def test_a_clash_with_a_taken_id_or_a_file_takes_the_next_suffix(self):
        first = self.compose().id
        self.assertEqual(self.compose(taken=[first]).id, f"{first}-2")
        long = self.compose("x" * 2100)
        self.assertEqual(self.compose().id, f"{first}-2")
        self.assertEqual(long.id, first)

    def test_a_long_wake_is_a_file_named_by_its_id_and_a_pointer(self):
        composed = self.compose("x" * 2100, reasons=wakes.reasons_of([("routine_duties", ""), ("delay_bound", "t")]))
        self.assertEqual((composed.form, composed.file.name), ("file", f"{composed.id}.md"))
        self.assertEqual(composed.text, f"WAKE {composed.file}: routine_duties, delay_bound:t; wake={composed.id}")
        item = inbox.read_item(composed.file, True)
        self.assertEqual(item.front["message_kind"], "wake")
        self.assertNotIn("state", item.front)
        self.assertEqual(item.front["expires"], "2026-12-27T10:10:00-05:00")
        self.assertEqual(item.front["reasons"][1], {"code": "delay_bound", "subject": "t"})
        self.assertEqual(item.id, composed.id)
        self.assertIn(f"Wake id: {composed.id}", item.body)

    def test_a_file_that_appeared_after_the_allocation_is_a_conflict(self):
        composed_id = self.compose().id
        (self.paths.inbox / f"{composed_id}.md").write_text("x", encoding="utf-8")
        with self.assertRaises(FleetError) as caught:
            inbox.write_with_id(self.paths, composed_id, {"message_kind": "wake", "from": "a@demo", "to": "b@demo",
                                                          "sent": "2026-12-27T10:00:00-05:00"}, "body")
        self.assertEqual(caught.exception.code, "config_conflict")

    def test_reasons_are_checked_and_compared_as_sets(self):
        self.assertEqual(wakes.reasons_of([("blocked", "a")]), [{"code": "blocked", "subject": "a"}])
        with self.assertRaises(FleetError):
            wakes.reasons_of([("other", "")])
        one = wakes.reasons_of([("blocked", "a"), ("work_pending", "")])
        self.assertTrue(wakes.same_reasons(one, list(reversed(one))))
        self.assertFalse(wakes.same_reasons(one, one[:1]))

    def test_a_wake_file_is_the_same_text_after_it_moves_to_read(self):
        composed = self.compose("x" * 2100)
        before = composed.file.read_text(encoding="utf-8")
        run = self.call("read", composed.id, env={"HERDR_ENV": "1"}, cwd=self.dir / "agents" / "captain")
        self.assertEqual(run.status, 0, run.out)
        self.assertEqual((self.paths.read / composed.file.name).read_text(encoding="utf-8"), before)
        self.assertNotIn("state:", before.split("---")[1])


class RecordTests(FleetCase):
    """The wake record, its protection, and the ack."""

    def setUp(self):
        super().setUp()
        self.paths = inbox.ensure(self.config, "Captain", False, [])
        self.map = {}

    def opened(self, text="x" * 2100):
        """Open a record for a composed wake."""
        composed = wakes.compose(self.paths, START, "fleet-monitor", "captain@demo", Draft(REASONS, text, 600))
        wakes.open_wake(self.map, composed, "captain@demo", "captain", START)
        return composed

    def test_a_record_holds_the_wake_and_its_file_is_protected_while_pending(self):
        composed = self.opened()
        record = self.map[composed.id]
        self.assertEqual((record["state"], record["form"], record["file"]), ("ambiguous", "file", str(composed.file)))
        self.assertTrue(wakes.protected(self.map, composed.file))
        self.assertFalse(wakes.protected(self.map, "other.md"))
        with self.assertRaises(FleetError):
            wakes.open_wake(self.map, composed, "captain@demo", "captain", START)
        wakes.abandon(self.map, composed.id)
        self.assertFalse(wakes.protected(self.map, composed.file))

    def test_an_inline_record_has_no_file(self):
        self.assertIsNone(self.map[self.opened("short").id]["file"])

    def test_a_retry_with_the_same_reasons_ends_the_record_and_others_supersede_it(self):
        same = self.opened("a")
        self.assertEqual(wakes.retried(self.map, same.id, list(reversed(REASONS))), "acknowledged")
        other = wakes.compose(self.paths, START + timedelta(seconds=5), "fleet-monitor", "captain@demo",
                              Draft(REASONS, "b", 1))
        wakes.open_wake(self.map, other, "captain@demo", "captain", START)
        self.assertEqual(wakes.retried(self.map, other.id, wakes.reasons_of([("blocked", "")])), "superseded")
        self.assertEqual(self.map[other.id]["state"], "superseded")
        with self.assertRaises(FleetError) as caught:
            wakes.retried(self.map, "ghost", REASONS)
        self.assertEqual(caught.exception.code, "wake_not_found")

    def test_ack_acknowledges_a_pending_record_and_appends_the_event(self):
        composed = self.opened()
        result = wakes.acknowledge(self.map, composed.id, None, "captain@demo", START)
        self.assertEqual((result.state, result.notes), ("acknowledged", []))
        self.assertEqual(result.event, {"at": "2026-12-27T10:00:00-05:00", "event": "ack", "subject": composed.id,
                                        "actor": "captain@demo", "data": {"wake_id": composed.id}})
        self.assertFalse(wakes.protected(self.map, composed.file))

    def test_ack_with_an_outcome_later_a_different_one_and_the_same_one_again(self):
        composed = self.opened()
        wakes.acknowledge(self.map, composed.id, None, "captain@demo", START)
        first = wakes.acknowledge(self.map, composed.id, "read", "captain@demo", START)
        self.assertEqual(first.event["data"], {"wake_id": composed.id, "outcome": "read"})
        second = wakes.acknowledge(self.map, composed.id, "acting", "captain@demo", START)
        self.assertEqual((second.event["data"]["outcome"], self.map[composed.id]["outcome"]), ("acting", "acting"))
        again = wakes.acknowledge(self.map, composed.id, "acting", "captain@demo", START)
        self.assertIsNone(again.event)
        self.assertEqual(again.notes, [{"code": "ignored", "switch": "outcome", "from": "acting", "to": "acting"}])
        self.assertEqual(self.map[composed.id]["state"], "acknowledged")

    def test_ack_of_a_wake_with_no_record_still_makes_the_event(self):
        result = wakes.acknowledge(self.map, "20261227T100000-0500-x-y", "declined", "captain@demo", START)
        self.assertEqual((result.state, result.event["data"]["outcome"]), (None, "declined"))
        self.assertEqual(self.map, {})

    def test_an_outcome_outside_the_list_is_a_usage_error(self):
        for bad in ("acted", "none_needed", "nope"):
            with self.subTest(bad=bad), self.assertRaises(UsageError):
                wakes.acknowledge(self.map, "id", bad, "captain@demo", START)


class DutiesTests(FleetCase):
    """The routine-duties wake."""

    def step(self, record, minutes, working=False, **bounds):
        """Run one tick `minutes` after the start; the monitor first saw the captain at the start."""
        return duties.tick(record, START + timedelta(minutes=minutes), START, "captain@demo", working, **bounds)

    def test_a_captain_never_woken_is_due_at_once_and_an_idle_one_gets_the_wake(self):
        record = {}
        decision = self.step(record, 0)
        self.assertEqual((decision.action, record["state"]), ("send", "due"))
        self.assertEqual(decision.reasons, [{"code": "routine_duties", "subject": "captain@demo"}])

    def test_delivery_stamps_the_time_and_waits_one_period(self):
        record = {}
        self.step(record, 0)
        duties.delivered(record, START, "captain@demo")
        self.assertEqual(record, {"state": "idle", "last_wake_at": "2026-12-27T10:00:00-05:00"})
        self.assertEqual(self.step(record, 239).action, "none")
        self.assertEqual(self.step(record, 240).action, "send")

    def test_a_working_captain_delays_the_wake_until_the_bound(self):
        record = {}
        decision = self.step(record, 0, True, cadence_seconds=3600, bound_seconds=1800)
        self.assertEqual(decision.action, "delay")
        self.assertEqual(decision.delayed, {"wake": "routine_duties", "reason": "captain_working",
                                            "due_at": "2026-12-27T10:00:00-05:00"})
        self.assertEqual(record["state"], "due")
        self.assertEqual(self.step(record, 29, True, cadence_seconds=3600, bound_seconds=1800).action, "delay")
        late = self.step(record, 30, True, cadence_seconds=3600, bound_seconds=1800)
        self.assertEqual(late.action, "send")
        self.assertEqual(late.reasons[1], {"code": "delay_bound", "subject": "2026-12-27T10:00:00-05:00"})

    def test_the_bound_defaults_to_the_cadence_and_the_wake_is_never_skipped(self):
        record = {"state": "idle", "last_wake_at": "2026-12-27T06:00:00-05:00"}
        self.assertEqual(self.step(record, 0, True).action, "delay")
        self.assertEqual(self.step(record, 239, True).action, "delay")
        self.assertEqual(self.step(record, 240, True).action, "send")
        self.assertEqual(record["state"], "due")

    def test_a_delivery_that_was_not_made_keeps_the_wake_owed(self):
        record = {}
        self.step(record, 0)
        self.assertEqual(self.step(record, 5).action, "send")


if __name__ == "__main__":
    unittest.main()
