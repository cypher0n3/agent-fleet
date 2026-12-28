"""The `fleet_monitor.py` tool: `run` over fake ports, `status`, the instance lock, and the stop signals."""

import fcntl
import io
import signal
import threading

from agent_fleet_lib.errors import FleetError
from agent_fleet_lib.locked_file import lock_path

from . import support
from .daemon_support import (READY, DaemonCase, FakeBoard, FakeReader, FakeSender, WORK, daemon_ports, load,
                             fleet_monitor_cli, sent)

real_ports = load("real_ports")
POLICY = "tick_seconds: 60\ncaptains:\n  - name: captain\n"


class ToolCase(DaemonCase):
    """A run of the tool with fake ports."""

    def setUp(self):
        super().setUp()
        self.duties_due = True
        path = self.dir / "xdg" / "agent-fleet" / "fleets" / "demo" / "policy.yaml"
        path.parent.mkdir(parents=True)
        path.write_text(POLICY, encoding="utf-8")

    def ports(self, _environ, _fleet, clock):
        """Return the fake ports, on the clock the tool made."""
        return daemon_ports.Ports(self.reader, self.board, self.sender, clock)

    def tool(self, *argv, ports=None, signals=False):
        """Run the tool and return the run."""
        out, err = io.StringIO(), io.StringIO()
        process = fleet_monitor_cli.Process(
            self.env, self.dir, lambda: self.now, io.StringIO(), ports=ports or self.ports,
            clock_for=lambda stop, now: self.clock, signals=signals)
        status = fleet_monitor_cli.main(list(argv), out, err, process)
        return support.Run(status, out.getvalue(), err.getvalue())


class RunTests(ToolCase):
    """The `run` command."""

    def test_run_ticks_the_daemon_and_writes_events_as_the_monitor(self):
        self.board.given = WORK
        self.sender.reports.append(sent())
        run = self.tool("run", "--fleet", "demo", "--max-ticks", "1")
        self.assertEqual(run.status, 0, run.out)
        self.assertEqual(run.doc["result"]["kind"], "daemon")
        self.assertEqual(self.stored()["daemon"]["state"], "stopped")
        self.assertEqual(self.entries()[0]["result"], "delivered")

    def test_a_policy_that_changes_between_ticks_gets_new_ports_and_a_failing_rebuild_keeps_the_old(self):
        path = self.dir / "xdg" / "agent-fleet" / "fleets" / "demo" / "policy.yaml"
        built = []

        def ports(environ, fleet, clock):
            built.append(clock)
            if len(built) == 3:
                raise FleetError("config_invalid", "no board", subject="work.todos")
            return self.ports(environ, fleet, clock)

        self.sender.reports.extend(sent(f"w{number}") for number in range(8))
        self.reader.on_read = lambda: path.write_text(POLICY + f"# {len(built)}{self.reader.calls}\n", encoding="utf-8")
        run = self.tool("run", "--fleet", "demo", "--max-ticks", "4", ports=ports)
        self.assertEqual(run.status, 0, run.out)
        self.assertEqual(len(built), 4)

    def test_a_change_whose_rebuild_failed_is_tried_again_on_the_next_tick(self):
        path = self.dir / "xdg" / "agent-fleet" / "fleets" / "demo" / "policy.yaml"
        built = []

        def ports(environ, fleet, clock):
            built.append(clock)
            if len(built) == 2:
                raise FleetError("config_invalid", "no board", subject="work.todos")
            return self.ports(environ, fleet, clock)

        self.sender.reports.extend(sent(f"w{number}") for number in range(8))
        self.reader.on_read = lambda: path.write_text(POLICY + "# changed\n", encoding="utf-8")
        run = self.tool("run", "--fleet", "demo", "--max-ticks", "3", ports=ports)
        self.assertEqual(run.status, 0, run.out)
        self.assertEqual(len(built), 3)

    def test_the_policy_change_check_reports_each_change_until_it_is_taken_and_a_vanished_file_as_one(self):
        path = self.dir / "xdg" / "agent-fleet" / "fleets" / "demo" / "policy.yaml"
        changed = real_ports.policy_changes(self.env, "demo")
        self.assertIsNone(changed())
        path.write_text(POLICY + "# x\n", encoding="utf-8")
        taken = changed()
        self.assertIsNotNone(changed())
        taken()
        self.assertIsNone(changed())
        path.unlink()
        changed()()
        self.assertIsNone(changed())

    def test_an_event_goes_to_the_event_log_with_the_monitor_as_actor(self):
        self.reader.seen = daemon_ports.HerdrDown()
        self.tool("run", "--fleet", "demo", "--max-ticks", "1")
        self.assertEqual((self.events()[0]["event"], self.events()[0]["actor"]), ("degraded", "fleet-monitor@demo"))

    def test_a_held_instance_lock_exits_lock_held(self):
        self.folder.mkdir(parents=True)
        with open(lock_path(self.folder / "daemon.lock"), "w", encoding="utf-8") as other:
            fcntl.flock(other, fcntl.LOCK_EX)
            run = self.tool("run", "--fleet", "demo", "--max-ticks", "1")
        self.assertEqual(run.status, 12, run.out)

    def test_a_config_fatal_error_exits_16(self):
        self.sender.reports.append(daemon_ports.SendReport("usage_error"))
        self.board.given = WORK
        run = self.tool("run", "--fleet", "demo")
        self.assertEqual((run.status, run.doc["error"]["code"]), (16, "config_invalid"))

    def test_an_invalid_policy_exits_16(self):
        (self.dir / "xdg" / "agent-fleet" / "fleets" / "demo" / "policy.yaml").write_text("x: 1\n", encoding="utf-8")
        self.assertEqual(self.tool("run", "--fleet", "demo").status, 16)

    def test_launchd_mode_turns_the_errors_that_exit_11_or_16_into_exit_0_and_logs_the_cause(self):
        (self.dir / "xdg" / "agent-fleet" / "fleets" / "demo" / "policy.yaml").write_text("x: 1\n", encoding="utf-8")
        run = self.tool("run", "--fleet", "demo", "--launchd")
        self.assertEqual((run.status, run.doc["error"]["code"]), (0, "config_invalid"))
        self.sender.reports.append(daemon_ports.SendReport("usage_error"))
        self.board.given = WORK
        (self.dir / "xdg" / "agent-fleet" / "fleets" / "demo" / "policy.yaml").write_text(POLICY, encoding="utf-8")
        fatal = self.tool("run", "--fleet", "demo", "--launchd")
        self.assertEqual((fatal.status, fatal.doc["error"]["code"]), (0, "config_invalid"))

    def test_launchd_mode_leaves_the_lock_and_every_other_failure_as_they_are(self):
        self.folder.mkdir(parents=True)
        with open(lock_path(self.folder / "daemon.lock"), "w", encoding="utf-8") as other:
            fcntl.flock(other, fcntl.LOCK_EX)
            self.assertEqual(self.tool("run", "--fleet", "demo", "--launchd", "--max-ticks", "1").status, 12)

        def missing(*_given):
            raise FleetError("file_missing", "the board does not exist")

        other = self.tool("run", "--fleet", "demo", "--launchd", ports=missing)
        self.assertEqual((other.status, other.doc["error"]["code"]), (10, "file_missing"))

    def test_a_term_signal_stops_the_loop_after_the_tick_and_restores_nothing_it_did_not_set(self):
        before = signal.getsignal(signal.SIGTERM)
        self.addCleanup(signal.signal, signal.SIGTERM, before)
        self.addCleanup(signal.signal, signal.SIGINT, signal.getsignal(signal.SIGINT))

        class Raising(FakeReader):
            """Sends the process a termination request while it reads the fleet."""

            def read(self, captains):
                signal.raise_signal(signal.SIGTERM)
                return super().read(captains)

        self.reader = Raising({"captain": READY})
        self.board = FakeBoard({})
        self.sender = FakeSender([sent()])
        run = self.tool("run", "--fleet", "demo", signals=True)
        self.assertEqual(run.status, 0, run.out)
        self.assertEqual(self.stored()["daemon"]["state"], "stopped")
        self.assertEqual([item["reason"]["code"] for item in self.entries()], ["stopping"])

    def test_the_default_process_uses_the_real_clock_and_the_real_ports(self):
        process = fleet_monitor_cli.Process()
        self.assertTrue(process.signals)
        self.assertIsInstance(process.clock_for(threading.Event(), process.clock), fleet_monitor_cli.WaitingClock)
        self.assertEqual(process.ports, real_ports.build)


class StatusTests(ToolCase):
    """The `status` command."""

    def test_status_prints_the_heartbeat_its_age_and_whether_it_is_stale(self):
        self.board.given = {}
        self.duties_due = False
        self.run_tick()
        run = self.tool("status", "--fleet", "demo")
        status = run.doc["status"]
        self.assertEqual((status["age_seconds"], status["tick_seconds"], status["stale"]), (0, 60, False))
        self.assertEqual(status["heartbeat"]["next_tick_due"], "2026-12-27T10:01:00-05:00")
        self.tick(seconds=3000)
        self.assertTrue(self.tool("status", "--fleet", "demo").doc["status"]["stale"])

    def test_a_state_without_a_heartbeat_is_stale(self):
        self.seed(lambda body: None)
        status = self.tool("status", "--fleet", "demo").doc["status"]
        self.assertEqual((status["heartbeat"], status["age_seconds"], status["stale"]), (None, None, True))

    def test_status_without_a_state_file_is_file_missing(self):
        run = self.tool("status", "--fleet", "demo")
        self.assertEqual(run.doc["error"]["code"], "file_missing")

    def test_help_exit_codes_prints_the_table(self):
        self.assertEqual(self.tool("help", "exit-codes").status, 0)
