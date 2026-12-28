"""The seat name restore's real parts and its place in the daemon's tick.

Cites R-FLEET-213 and docs/specs/agent-fleet.md#seat-name-restore.
"""

import os
import shutil
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from .daemon_support import DaemonCase, FakeWatcher, daemon_ports, hang_watch, sent
from .support import load
from .test_real_ports import fault

seat_restore, server_instance, herdr_restore = load("seat_restore"), load("server_instance"), load("herdr_restore")
UNIX_HEADER = "Num       RefCount Protocol Flags    Type St Inode Path\n"


class ProcTests(unittest.TestCase):
    """The server instance from a copy of /proc."""

    def setUp(self):
        self.proc = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.proc)
        (self.proc / "net").mkdir()

    def sockets(self, *lines):
        """Write `/proc/net/unix`."""
        (self.proc / "net" / "unix").write_text(UNIX_HEADER + "".join(lines), encoding="utf-8")

    def process(self, pid, inode=None, start="4242", stat=None):
        """Add a process that holds a socket inode."""
        folder = self.proc / str(pid)
        (folder / "fd").mkdir(parents=True)
        fields = "S 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 16 17 18"
        (folder / "stat").write_text(stat or f"{pid} (her dr) {fields} {start} 20\n", encoding="utf-8")
        if inode:
            os.symlink(f"socket:[{inode}]", folder / "fd" / "3")

    def test_the_listener_of_the_socket_is_its_pid_and_start_time(self):
        self.sockets("ff: 2 0 00010000 0001 01 777 /run/herdr.sock\n", "fe: 2 0 00000000 0001 03 778 /run/herdr.sock\n",
                     "fd: 2 0 00010000 0001 01 779 /run/other.sock\n", "short\n")
        self.process(30, 778)
        self.process(20, 777)
        self.process(10, 777, start="55")
        self.process(5)
        self.assertEqual(server_instance.of_socket("/run/herdr.sock", self.proc), "10:55")

    def test_a_socket_nobody_listens_on_or_a_proc_that_cannot_be_read_is_unknown(self):
        self.sockets("ff: 2 0 00010000 0001 01 777 /run/herdr.sock\n")
        self.assertIsNone(server_instance.of_socket("/run/herdr.sock", self.proc))
        self.assertIsNone(server_instance.of_socket("/run/missing.sock", self.proc))
        self.process(10, 777, stat="garbage")
        self.assertIsNone(server_instance.of_socket("/run/herdr.sock", self.proc))
        self.assertIsNone(server_instance.of_socket("/run/herdr.sock", self.proc / "nowhere"))

    def test_a_process_that_cannot_be_read_is_skipped(self):
        self.sockets("ff: 2 0 00010000 0001 01 777 /run/herdr.sock\n")
        self.process(10)
        (self.proc / "10" / "fd").chmod(0)
        self.addCleanup((self.proc / "10" / "fd").chmod, 0o700)
        self.assertIsNone(server_instance.of_socket("/run/herdr.sock", self.proc))

    def test_this_machine_has_an_answer_in_the_form_of_pid_and_start_time(self):
        found = server_instance.of_socket("/nonexistent/herdr.sock")
        self.assertIsNone(found)


class FakeRunner:
    """The herdr skill's runner, with the commands the restorer uses."""

    def __init__(self, status=None, fail=None):
        self.status, self.fail, self.sent = status, fail, []

    def run(self, argv):
        """Answer `status --json` and `pane process-info`."""
        if argv[0] == "status":
            if isinstance(self.status, Exception):
                raise self.status
            return self.status
        return {"result": {"process_info": {"foreground_process_group_id": 5, "shell_pid": 5}}}

    def send(self, argv):
        """Record a rename, or fail."""
        self.sent.append(argv)
        if self.fail:
            raise self.fail


class RestorerTests(unittest.TestCase):
    """The real restorer over a fake runner."""

    def setUp(self):
        self.runner = FakeRunner({"server": {"socket": "/nonexistent/herdr.sock"}})
        self.rows = [{"pane_id": "p1", "terminal_id": "t1", "agent": "claude", "cwd": "/w"}]
        runner = SimpleNamespace(HerdrRunner=lambda environ: self.runner, list_agents=self.list_agents)
        self.kit = SimpleNamespace(runner=runner)
        self.restorer = herdr_restore.HerdrSeatRestorer(self.kit, {}, {"cap": ["builder", "cap"], "two": ["extra"]})

    def list_agents(self, _runner):
        """Return the rows, or fail the way herdr does."""
        if isinstance(self.rows, Exception):
            raise self.rows
        return self.rows

    def anchors(self):
        """Return an anchor of a lost name."""
        return {"cap": {"server_instance": "gone:1", "tui": "claude", "cwd": "/w"},
                "builder": {"server_instance": "gone:1", "tui": "claude", "cwd": "/elsewhere"}}

    def test_the_first_captain_also_restores_the_fleets_agents_and_the_watch_list_but_not_a_pane_entry(self):
        anchors = self.anchors()
        found = self.restorer.restore("cap", ["pane:p4", "other"], anchors)
        self.assertEqual(self.runner.sent, [["agent", "rename", "p1", "cap"]])
        self.assertEqual([item["subject"] for item in found.warnings], ["cap", "builder"])
        self.assertNotIn("other", anchors)

    def test_each_captain_restores_the_agents_of_its_own_work_root(self):
        anchors = {"extra": {"server_instance": "gone:1", "tui": "claude", "cwd": "/w"}}
        self.rows = [{"pane_id": "p1", "terminal_id": "t1", "agent": "claude", "cwd": "/w"}]
        found = self.restorer.restore("two", [], anchors)
        self.assertEqual([item["subject"] for item in found.warnings], ["extra"])
        self.assertEqual(self.runner.sent, [["agent", "rename", "p1", "extra"]])

    def test_what_was_done_is_owed_to_the_captain_until_it_is_settled(self):
        self.restorer.restore("cap", [], self.anchors())
        self.assertEqual(len(self.restorer.owed("cap").warnings), 2)
        self.assertEqual(self.restorer.owed("two").warnings, [])
        self.restorer.settle("cap")
        self.assertEqual(self.restorer.owed("cap").warnings, [])

    def test_another_captain_restores_only_its_own_names(self):
        anchors = self.anchors()
        self.restorer.restore("two", [], anchors)
        self.assertEqual(self.runner.sent, [])

    def test_a_failed_rename_is_the_cause(self):
        self.runner.fail = fault("herdr_error")
        found = self.restorer.restore("two", [], {"two": {"server_instance": "x", "tui": "claude", "cwd": "/w"}})
        self.assertEqual(found.warnings[0]["message"], "rename failed: refused")

    def test_an_unreadable_status_means_an_unknown_instance(self):
        for status in (fault("herdr_error"), {"server": {}}, {"server": {"socket": 3}}):
            with self.subTest(status=status):
                self.runner.status = status
                self.assertIsNone(self.restorer.instance())

    def test_an_unreadable_listing_is_herdr_down(self):
        self.rows = fault("herdr_error")
        with self.assertRaises(daemon_ports.HerdrDown):
            self.restorer.restore("cap", [], {})

    def test_a_captain_with_no_agents_of_its_own_restores_only_its_own_name_and_list(self):
        restorer = herdr_restore.HerdrSeatRestorer(self.kit, {}, {})
        self.assertEqual(restorer.restore("cap", [], self.anchors()).warnings[0]["subject"], "cap")
        self.assertEqual(self.runner.sent, [["agent", "rename", "p1", "cap"]])

    def test_the_shell_check_asks_the_runner(self):
        self.assertTrue(self.restorer.herdr.at_shell("p1"))


class FakeRestorer:
    """Returns what a test sets for each captain, or fails."""

    def __init__(self, found=None, error=None):
        self.found, self.error, self.asked, self.ledger = found or {}, error, [], {}

    def restore(self, captain, listed, anchors):
        """Record the call, add an anchor, and answer."""
        self.asked.append((captain, listed))
        if self.error:
            raise self.error
        anchors[captain] = {"server_instance": "s"}
        found = self.found.get(captain, seat_restore.Restoration())
        self.ledger.setdefault(captain, seat_restore.Restoration()).extend(found)
        return found

    def owed(self, captain):
        """Return what is owed."""
        return self.ledger.get(captain, seat_restore.Restoration())

    def settle(self, captain):
        """Forget what is owed."""
        self.ledger.pop(captain, None)


class DaemonRestoreTests(DaemonCase):
    """The restore in the tick."""

    def setUp(self):
        super().setUp()
        self.restorer = FakeRestorer()
        self.found = None
        self.notice = {"code": "seat_name_restored", "subject": "w", "message": "pane=p1 step=anchor"}
        self.warning = {"code": "seat_name_unrestored", "subject": "w", "message": "no unnamed seat matches"}

    def owed(self):
        """Make the restorer find a restored name and a lost one for the captain."""
        notes = [("w", "seat_name_unrestored: w: gone")]
        self.restorer.found = {"captain": seat_restore.Restoration([self.notice, self.warning], notes)}

    def test_the_anchors_are_kept_in_the_state_file_and_the_watch_list_is_given_to_the_restorer(self):
        self.watcher = FakeWatcher(["w1"], hang_watch.Scan())
        self.run_tick(sent())
        self.assertEqual(self.restorer.asked, [("captain", ["w1"])])
        self.assertEqual(self.stored()["seat_anchor"], {"captain": {"server_instance": "s"}})

    def test_what_was_done_rides_the_next_wake_once_and_is_logged_with_it(self):
        self.owed()
        daemon = self.run_tick(sent("w1"), sent("w2"))
        text = self.sender.bodies[0].text
        self.assertIn(" | seat_name_restored subject=w message=pane=p1 step=anchor", text)
        self.assertIn(" | seat_name_unrestored subject=w message=no unnamed seat matches", text)
        self.assertEqual(self.entries()[0]["warnings"], [self.notice, self.warning])
        self.assertIn(("note", "w", {}, "seat_name_unrestored: w: gone"), self.events_written)
        self.restorer.found = {}
        self.tick(minutes=10)
        daemon.tick()
        self.assertEqual(len(self.sender.bodies), 2)
        self.assertNotIn("seat_name_restored", self.sender.bodies[1].text)

    def test_a_wake_that_is_not_delivered_keeps_what_is_owed(self):
        self.owed()
        daemon = self.run_tick(daemon_ports.SendReport("refused_retryable", sent().composed), sent("w2"))
        self.restorer.found = {}
        self.tick(minutes=10)
        daemon.tick()
        self.assertIn("seat_name_restored", self.sender.bodies[1].text)

    def test_a_restore_that_cannot_read_herdr_changes_nothing_and_the_tick_goes_on(self):
        self.restorer.error = daemon_ports.HerdrDown("down")
        self.run_tick(sent())
        self.assertNotIn("captain", self.stored().get("seat_anchor", {}))
        self.assertEqual(self.entries()[0]["decision"], "wake")

    def test_a_daemon_without_a_restorer_keeps_no_anchors(self):
        self.restorer = None
        self.run_tick(sent())
        self.assertEqual(self.stored().get("seat_anchor", {}), {})
