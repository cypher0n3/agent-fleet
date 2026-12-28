"""Tests of the daemon's desktop notes.

Cite docs/specs/fleet-notifications.md#note-recording and #failure.
"""

import unittest
from datetime import datetime

from .support import load
from .test_notifier import host

desk_notes = load("desk_notes")
notice_policy = load("notice_policy")
NOON = datetime.fromisoformat("2026-12-27T12:00:00-05:00")


def notes(calls, notice=None, runs=None, **kwargs):
    """Return desk notes on a host that records the commands it runs, with `runs` as its runner when given."""
    return desk_notes.DeskNotes(host(calls=calls, run=runs, **kwargs), notice or notice_policy.Notice(), lambda: NOON)


class ShowTests(unittest.TestCase):
    """A note is shown, held, or fails, and the result says which."""

    def test_a_note_is_shown_through_the_notifier(self):
        calls = []
        result = notes(calls, notice_policy.Notice(urgency="low")).show("t", "b")
        self.assertEqual(result, ("sent", None, None))
        self.assertEqual(calls[0][0][:3], ["notify-send", "--urgency", "low"])

    def test_off_and_a_missing_notifier_are_skipped_with_their_cause(self):
        self.assertEqual(notes([], notice_policy.Notice("off")).show("t", "b"), ("skipped", "desktop_off", None))
        self.assertEqual(notes([], commands=()).show("t", "b")[:2], ("skipped", "notifier_missing"))

    def test_a_note_in_quiet_hours_is_skipped_and_runs_nothing(self):
        calls = []
        quiet = notice_policy.Notice(quiet_hours=("00:00", "23:59"))
        self.assertEqual(notes(calls, quiet).show("t", "b"), ("skipped", "quiet_hours", None))
        self.assertEqual(calls, [])

    def test_a_failing_send_holds_the_failing_fact_until_a_send_succeeds(self):
        status = [1]
        desk = notes([], runs=lambda argv, timeout: status[0])
        self.assertFalse(desk.found().send_failed)
        self.assertEqual(desk.show("t", "b"), ("failed", "notifier_failing", "notify-send exited 1"))
        self.assertTrue(desk.found().send_failed)
        desk.notice = notice_policy.Notice("off")
        desk.show("t", "b")
        self.assertTrue(desk.found().send_failed)
        desk.notice, status[0] = notice_policy.Notice(), 0
        self.assertEqual(desk.show("t", "b")[0], "sent")
        self.assertFalse(desk.found().send_failed)


if __name__ == "__main__":
    unittest.main()
