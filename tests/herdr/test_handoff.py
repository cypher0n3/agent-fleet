"""Tests of the background deliverer's lock, its log, and the hand-off that starts it.

Cites R-STATE-014 (the deliverer machine: one deliverer per pane, held by a lock the kernel drops), R-FMT-004 and
R-FMT-024 (the log is a checked YAML file of kind `agent-fleet-deliverer-log`), R-OUT-018 (one record for each
event), R-IMPL-003 (a log failure never stops delivery), OQ-17d (no folders: the lock and the log are files of the state
folder).
"""

import contextlib
import io
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from agent_fleet_lib import envelope
from herdr_lib import handoff, pending
from herdr_lib.stamps import instant

from .support import EPOCH, HerdrCase


class HandoffCase(HerdrCase):
    """A store for `w1:p2`."""

    def setUp(self):
        super().setUp()
        self.store = pending.Store(self.state, "w1:p2")

    def records(self):
        """Return the log's records."""
        return envelope.load(handoff.log_path(self.store), handoff.schema_lite.load_schema(handoff.SCHEMA_PATH))[
            "records"]


class LogTests(HandoffCase):
    """log."""

    def test_events_are_appended_as_records_of_a_checked_yaml_file(self):
        handoff.log(self.ctx, self.store, "started")
        handoff.log(self.ctx, self.store, "sent", message_id="a", steer="enter:agent_handles")
        found = self.records()
        self.assertEqual([item["event"] for item in found], ["started", "sent"])
        self.assertEqual(found[1]["detail"], {"message_id": "a", "steer": "enter:agent_handles"})
        self.assertEqual((found[0]["pane"], found[0]["at"]), ("w1:p2", instant(EPOCH)))
        self.assertTrue(handoff.log_path(self.store).read_text(encoding="utf-8").startswith("schema: 1\n"))

    def test_a_repaired_log_keeps_a_copy_of_its_original_before_it_is_written_back(self):
        handoff.log(self.ctx, self.store, "started")
        path = handoff.log_path(self.store)
        path.write_text(path.read_text(encoding="utf-8").replace("event: started", "event: STARTED"), encoding="utf-8")
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, {"TMPDIR": tmp}):
            handoff.log(self.ctx, self.store, "sent", message_id="a")
            copies = list(Path(tmp, "agent-tool-repair", "herdr").iterdir())
        self.assertEqual(len(copies), 1)
        self.assertEqual([r["event"] for r in self.records()], ["started", "sent"])

    def test_the_log_is_cut_at_the_rotation_size_dropping_records_older_than_a_week(self):
        with mock.patch.object(handoff, "LOG_ROTATE", 3):
            for _ in range(2):
                handoff.log(self.ctx, self.store, "started")
            self.clock.now += 8 * 86400
            handoff.log(self.ctx, self.store, "expired")
            handoff.log(self.ctx, self.store, "sent")
        self.assertEqual([item["event"] for item in self.records()], ["expired", "sent"])

    def test_a_fresh_log_over_the_size_keeps_the_newest_records(self):
        with mock.patch.object(handoff, "LOG_ROTATE", 2):
            for event in ("started", "claimed", "sent"):
                handoff.log(self.ctx, self.store, event)
        self.assertEqual([item["event"] for item in self.records()], ["claimed", "sent"])

    def test_a_failure_to_log_goes_to_standard_error_and_does_not_raise(self):
        self.state.write_text("a file where the folder should be", encoding="utf-8")
        errors = io.StringIO()
        with contextlib.redirect_stderr(errors):
            handoff.log(self.ctx, self.store, "started")
        self.assertIn("deliverer log failed", errors.getvalue())

    def test_a_log_that_breaks_its_schema_is_reported_the_same_way(self):
        self.state.mkdir(parents=True)
        handoff.log_path(self.store).write_text("schema: 1\nkind: agent-fleet-deliverer-log\nrecords: 3\n",
                                                encoding="utf-8")
        errors = io.StringIO()
        with contextlib.redirect_stderr(errors):
            handoff.log(self.ctx, self.store, "started")
        self.assertIn("deliverer log failed", errors.getvalue())


class LockTests(HandoffCase):
    """PaneLock, running, and start."""

    def test_one_holder_at_a_time_and_release_frees_it(self):
        first, second = handoff.PaneLock(self.store), handoff.PaneLock(self.store)
        self.assertTrue(first.acquire())
        self.assertFalse(second.acquire())
        self.assertTrue(handoff.running(self.store))
        first.release()
        first.release()
        self.assertFalse(handoff.running(self.store))
        self.assertTrue(second.acquire())
        second.release()

    def test_start_reports_running_when_the_lock_is_held_and_spawns_nothing(self):
        lock = handoff.PaneLock(self.store)
        lock.acquire()
        self.assertEqual(handoff.start(self.ctx, self.store), "running")
        self.assertEqual(self.spawned, [])
        lock.release()

    def test_start_spawns_the_deliverer_for_the_pane_and_logs_it(self):
        self.assertEqual(handoff.start(self.ctx, self.store), "started")
        self.assertEqual(self.spawned[0][-2:], ["deliver", "w1:p2"])
        self.assertTrue(self.spawned[0][1].endswith("herdr_send.py"))
        self.assertEqual([item["event"] for item in self.records()], ["started"])


if __name__ == "__main__":
    unittest.main()
