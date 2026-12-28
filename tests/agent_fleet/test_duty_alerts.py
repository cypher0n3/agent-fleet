"""The operator alert files of the duty ladder."""

import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from .event_support import load

daemon_ports = load("daemon_ports")
duty_alerts = load("duty_alerts")
inbox = load("inbox")
NOW = datetime(2026, 12, 27, 10, 0, 0, tzinfo=timezone(timedelta(hours=-5)))


class AlertTests(unittest.TestCase):
    """Writing, finding and closing an alert."""

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir)
        self.pushed, self.cause = [], None
        self.holder = daemon_ports.Holder("qm", str(self.dir / "op"), ("push", "-x"))
        self.alerts = duty_alerts.AlertFiles("demo", lambda: NOW, self.push)

    def push(self, argv):
        """Record the push and answer."""
        self.pushed.append(argv)
        return self.cause

    def items(self):
        """Return the items of the operator inbox."""
        return inbox.items(inbox.Paths(self.dir / "op", self.dir / "op"), include_read=True)

    def test_an_alert_is_an_inbox_file_with_its_key_class_and_state_and_the_push_runs(self):
        key = "quartermaster-alert:qm:s"
        self.assertIsNone(self.alerts.open(self.holder, key, "qm missed.\nMore.", "duty_no_outcome"))
        item, = self.items()
        names = ("message_kind", "from", "to", "key", "class", "state", "closed_at", "subject")
        self.assertEqual({name: item.front[name] for name in names},
                         {"message_kind": "alert", "from": "fleet-monitor@demo", "to": "operator@demo",
                          "key": "quartermaster-alert:qm:s", "class": "duty_no_outcome", "state": "open",
                          "closed_at": None, "subject": "qm missed."})
        self.assertEqual(item.body, "qm missed.\nMore.\n")
        self.assertEqual(self.pushed, [["push", "-x", "qm missed.\nMore."]])
        self.assertEqual(self.alerts.pushes(), [("quartermaster-alert:qm:s", "sent", None)])
        self.assertEqual(self.alerts.pushes(), [])

    def test_an_alert_already_open_under_the_key_is_not_written_or_pushed_again(self):
        for _ in range(2):
            self.assertIsNone(self.alerts.open(self.holder, "k", "text", "duty_no_outcome"))
        self.assertEqual((len(self.items()), len(self.pushed)), (1, 1))

    def test_a_failed_or_missing_push_still_leaves_the_file(self):
        self.cause = "exit status 3"
        self.assertIsNone(self.alerts.open(self.holder, "k", "text", "duty_no_outcome"))
        self.assertEqual(self.alerts.pushes(), [("k", "failed", "exit status 3")])
        quiet = daemon_ports.Holder("qm", str(self.dir / "op"))
        self.assertIsNone(self.alerts.open(quiet, "k2", "text", "duty_no_outcome"))
        self.assertEqual(self.alerts.pushes(), [("k2", "skipped", None)])
        self.assertEqual(len(self.items()), 2)

    def test_a_holder_with_no_operator_inbox_or_an_unwritable_one_is_an_error(self):
        none = daemon_ports.Holder("qm")
        self.assertIn("no operator_inbox", self.alerts.open(none, "k", "t", "c"))
        self.assertIn("no operator_inbox", self.alerts.close(none, "k", NOW))
        blocker = self.dir / "file"
        blocker.write_text("x", encoding="utf-8")
        broken = daemon_ports.Holder("qm", str(blocker))
        self.assertTrue(self.alerts.open(broken, "k", "t", "c"))
        self.assertIsNone(self.alerts.close(broken, "k", NOW))
        self.alerts.open(self.holder, "k", "t", "c")
        with mock.patch.object(duty_alerts.inbox, "items", side_effect=OSError("denied")):
            self.assertEqual(self.alerts.close(self.holder, "k", NOW), "denied")

    def test_closing_sets_the_state_and_the_time_in_place_and_closing_again_changes_nothing(self):
        self.alerts.open(self.holder, "k", "text", "duty_no_outcome")
        path = self.items()[0].path
        self.assertIsNone(self.alerts.close(self.holder, "k", NOW + timedelta(minutes=5)))
        item, = self.items()
        self.assertEqual((item.path, item.front["state"], item.front["closed_at"], item.body),
                         (path, "closed", "2026-12-27T10:05:00-05:00", "text\n"))
        before = path.read_text(encoding="utf-8")
        self.assertIsNone(self.alerts.close(self.holder, "k", NOW + timedelta(hours=1)))
        self.assertEqual(path.read_text(encoding="utf-8"), before)
        self.assertIsNone(self.alerts.close(self.holder, "other", NOW))

    def test_closing_before_any_alert_was_written_is_a_no_op(self):
        self.assertIsNone(self.alerts.close(self.holder, "k", NOW))
        self.assertFalse((self.dir / "op").exists())


class PushTests(unittest.TestCase):
    """The real push command."""

    def test_the_command_runs_without_a_shell_and_a_failure_names_its_cause(self):
        self.assertIsNone(duty_alerts.run_push([sys.executable, "-c", "pass"]))
        self.assertEqual(duty_alerts.run_push([sys.executable, "-c", "import sys; sys.exit(4)"]), "exit status 4")
        self.assertIn("FileNotFoundError", duty_alerts.run_push(["/no/such/command"]))
        with mock.patch("subprocess.run", side_effect=subprocess.TimeoutExpired("x", 30)):
            self.assertIn("TimeoutExpired", duty_alerts.run_push(["x"]))
