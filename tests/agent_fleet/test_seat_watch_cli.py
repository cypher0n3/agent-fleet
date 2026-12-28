"""The `seat_watch.py` tool: one lease over fake ports, the instance lock, the policy, and the options.

Cites R-FLEET-032, R-OUT-018, docs/specs/agent-fleet.md#tooling-placement, and docs/specs/cli-tolerance.md.
"""

import fcntl
import io
import runpy
import shutil
import sys
import tempfile
import time
from pathlib import Path
from unittest import mock

from agent_fleet_lib.errors import FleetError
from agent_fleet_lib.locked_file import lock_path

from . import support
from .seat_support import FLEET, HerdrSkillCase, SeatCase, row, seat_ports, seat_watch_cli

POLICY = "captains:\n  - name: captain\n    worker_workspace_id: w1\nhang_watch:\n  miss_ticks: 2\n"


class CliCase(SeatCase):
    """A run of the tool with fake ports and a policy for one captain with a worker workspace."""

    def setUp(self):
        super().setUp()
        self.policy = self.dir / "xdg" / "agent-fleet" / "fleets" / FLEET / "policy.yaml"
        self.policy.parent.mkdir(parents=True)
        self.policy.write_text(POLICY, encoding="utf-8")
        self.built = []

    def ports(self, environ, fleet):
        """Return the fake herdr port and list."""
        self.built.append((environ, fleet))
        return self.herdr, self.lists

    def tool(self, *argv, env=None):
        """Run the tool and return the run."""
        out, err = io.StringIO(), io.StringIO()
        process = seat_watch_cli.Process(self.env if env is None else env, self.dir, lambda: self.now, io.StringIO(),
                                         ports=self.ports, sleep=self.clock.sleep, log=self.lines.append)
        status = seat_watch_cli.main(list(argv), out, err, process)
        return support.Run(status, out.getvalue(), err.getvalue())


class RunTests(CliCase):
    """A lease."""

    def test_a_lease_watches_the_seats_and_prints_what_it_found(self):
        self.herdr.listings = [[row("worker1")]]
        self.stream()
        run = self.tool("--fleet", FLEET, "--lease-minutes", "2")
        self.assertEqual(run.status, 0, run.out)
        self.assertEqual(run.doc["result"]["kind"], "seat-watch")
        self.assertEqual(run.doc["summary"], {"seats_new": 1, "seats_gone": 0, "listings": 2, "seats": 1})
        self.assertEqual((self.now - support.START).total_seconds(), 120)
        self.assertEqual(self.lists.entries, {"captain": ["worker1"]})
        self.assertEqual(self.built, [(self.env, FLEET)])

    def test_the_default_lease_is_thirty_minutes(self):
        self.stream()
        self.assertEqual(self.tool("--fleet", FLEET).status, 0)
        self.assertEqual((self.now - support.START).total_seconds(), 1800)

    def test_an_event_goes_to_the_event_log_with_the_watcher_as_actor(self):
        self.herdr.listings = [[row("worker1")]]
        self.stream()
        self.tool("--fleet", FLEET, "--lease-minutes", "1")
        entry = self.events()[0]
        self.assertEqual((entry["event"], entry["subject"], entry["actor"]), ("seat_new", f"worker1@{FLEET}",
                                                                              f"seat-watch@{FLEET}"))
        self.assertTrue(self.lines)

    def test_the_policys_miss_ticks_decide_when_a_lost_seat_is_gone(self):
        self.herdr.listings = [[row("worker1")], []]
        self.tool("--fleet", FLEET, "--lease-minutes", "1")
        self.assertEqual([item["data"]["reason"] for item in self.events() if item["event"] == "seat_gone"],
                         ["missing"])
        self.assertEqual(self.lists.entries, {"captain": []})

    def test_a_sole_captain_without_a_worker_workspace_watches_the_seats_of_its_workspace(self):
        self.herdr.listings = [[row("worker1"), row("worker2", pane="w2:p1", workspace="w2")]]
        for text, listed in (("captains:\n  - name: captain\n    workspace_id: w1\n", ["worker1"]),
                             ("captains:\n  - name: captain\n", []),
                             ("captains:\n  - name: captain\n    workspace_id: w1\n  - name: other\n"
                              "    worker_workspace_id: w3\n", [])):
            with self.subTest(policy=text):
                self.policy.write_text(text + "hang_watch:\n  miss_ticks: 2\n", encoding="utf-8")
                self.lists.entries = {}
                self.tool("--fleet", FLEET, "--lease-minutes", "1")
                self.assertEqual(self.lists.entries.get("captain", []), listed)

    def test_a_unit_that_starts_elsewhere_finds_the_work_root_from_the_policys_work_area(self):
        home = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, home)
        env = {key: value for key, value in self.env.items() if key != "AGENT_WORK_ROOT"}
        self.policy.write_text(f"{POLICY}".replace("name: captain\n", f"name: captain\n    work_area: {self.dir}\n"),
                               encoding="utf-8")
        self.stream()
        out = io.StringIO()
        process = seat_watch_cli.Process(env, home, lambda: self.now, io.StringIO(), ports=self.ports,
                                         sleep=self.clock.sleep, log=self.lines.append)
        status = seat_watch_cli.main(["--fleet", FLEET, "--lease-minutes", "1"], out, io.StringIO(), process)
        self.assertEqual(status, 0, out.getvalue())

    def test_the_fleet_name_switch_and_the_environment_name_the_fleet(self):
        self.stream()
        self.assertEqual(self.tool("--fleet-name", FLEET, "--lease-minutes", "1").status, 0)
        self.stream()
        run = self.tool("--lease-minutes", "1", env={**self.env, "FLEET_MONITOR_FLEET": FLEET})
        self.assertEqual((run.status, run.notes[0]["code"]), (0, "defaulted"))


class RefusalTests(CliCase):
    """What stops the tool before it watches."""

    def test_a_held_instance_lock_exits_lock_held_and_writes_nothing(self):
        self.state.parent.mkdir(parents=True)
        with lock_path(self.state.parent / "seat-watch.lock").open("a+", encoding="utf-8") as handle:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            run = self.tool("--fleet", FLEET)
        self.assertEqual((run.status, run.error["code"]), (12, "lock_timeout"))
        self.assertIn("another seat-watch already watches this fleet", run.error["message"])
        self.assertIn("exits without watching", run.error["message"])
        self.assertEqual((self.built, self.state.exists(), self.events()), ([], False, []))

    def test_another_lock_failure_is_not_taken_for_a_held_lock(self):
        with mock.patch.object(seat_watch_cli, "locked", side_effect=FleetError("internal_error", "boom")):
            run = self.tool("--fleet", FLEET)
        self.assertEqual((run.status, run.error["code"]), (1, "internal_error"))

    def test_a_bad_fleet_name_is_a_usage_error(self):
        run = self.tool("--fleet", "Bad Name")
        self.assertEqual((run.status, run.error["code"]), (2, "identity_invalid"))
        self.assertEqual(self.built, [])

    def test_a_lease_that_is_not_a_whole_number_of_minutes_is_a_usage_error(self):
        for text in ("0", "-1", "1.5", "soon", "\u00b2"):
            with self.subTest(text=text):
                run = self.tool("--fleet", FLEET, f"--lease-minutes={text}")
                self.assertEqual((run.status, run.error["code"]), (2, "usage"))
        self.assertEqual(self.built, [])

    def test_a_bad_policy_is_an_integrity_failure(self):
        for text in (None, "captains: 3\n", "hang_watch: {miss_ticks: 0}\ncaptains: [{name: c}]\n", "x: [open\n"):
            with self.subTest(text=text):
                if text is None:
                    self.policy.unlink()
                else:
                    self.policy.write_text(text, encoding="utf-8")
                run = self.tool("--fleet", FLEET)
                self.assertEqual((run.status, run.error["code"]), (16, "config_invalid"))
        self.assertEqual(self.built, [])

    def test_help_is_printed(self):
        run = self.tool("--help")
        self.assertEqual(run.status, 0)
        self.assertIn("--lease-minutes", run.out)


class BuildTests(HerdrSkillCase):
    """The real ports of the tool, from the herdr skill next to it."""

    runner = "class HerdrRunner:\n    def __init__(self, environ):\n        self.environ = environ\n"

    def test_the_port_and_the_list_are_built_from_the_skill_and_the_policy_tool_beside_the_code(self):
        herdr, lists = seat_watch_cli.build(self.env, FLEET, self.tool)
        self.assertIsInstance(herdr, seat_ports.HerdrSeats)
        self.assertEqual((lists.fleet, lists.script.name), (FLEET, "fleet_monitor_policy.py"))
        self.assertEqual(lists.script.parent.name, "scripts")

    def test_the_process_defaults_wait_and_log_for_real(self):
        process = seat_watch_cli.Process()
        self.assertIs(process.ports, seat_watch_cli.build)
        err = io.StringIO()
        with mock.patch.object(sys, "stderr", err):
            process.log("{a: b}")
        self.assertEqual(err.getvalue(), "{a: b}\n")
        self.assertIs(process.sleep, time.sleep)

    def test_the_tool_runs_as_a_script(self):
        out = io.StringIO()
        script = Path(__file__).resolve().parents[2] / "skills" / "agent-fleet" / "scripts" / "seat_watch.py"
        with mock.patch.object(sys, "argv", ["seat_watch.py", "--help"]), mock.patch.object(sys, "stdout", out):
            with self.assertRaises(SystemExit) as caught:
                runpy.run_path(str(script), run_name="__main__")
        self.assertEqual(caught.exception.code, 0)
        self.assertIn("--lease-minutes", out.getvalue())
        self.assertIn("main", runpy.run_path(str(script)))
