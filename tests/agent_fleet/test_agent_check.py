"""Tests of `fleet_agents.py agent check`.

Cites R-FLEET-132, R-FLEET-212, R-FLEET-005.
"""

import sys
import types
import unittest
from unittest import mock

from agent_fleet_lib.errors import FleetError

from .support import FleetCase, load

herdr_names = load("herdr_names")


class AgentCheckTests(FleetCase):
    """The differences between the map and the rows herdr lists."""

    def row(self, name, tui="claude", home=None):
        """Return a herdr row for `name`, in its home unless `home` says otherwise."""
        return {"name": name, "agent": tui, "cwd": str(home or self.dir / "agents" / name.lower()), "pane_id": "w1:p1"}

    def codes(self, run):
        """Return the finding codes and agents of a run."""
        return [(item["code"], item["agent"]) for item in run.doc["findings"]]

    def test_a_matching_fleet_has_only_agents_not_running_and_exits_zero(self):
        (self.dir / "agents" / "worker1").mkdir()
        rows = [self.row("Captain"), self.row("worker1")]
        run = self.agent("check", rows=rows)
        self.assertEqual(run.status, 0, run.out)
        self.assertEqual(run.doc["findings"], [])
        self.assertEqual(run.doc["left_out"], 2)
        self.assertEqual(run.doc["summary"]["counts"]["not_running"], 2)
        self.assertIn("--all", run.doc["remedies"][0]["command"])
        listed = self.agent("check", "--all", rows=rows)
        self.assertEqual(self.codes(listed), [("not_running", "worker2"), ("not_running", "worker3")])
        self.assertEqual(listed.doc["findings"][0]["command"], ["fleet_agents.py", "agent", "launch", "worker2"])
        self.assertNotIn("left_out", listed.doc)

    def test_each_fault_is_reported_with_its_command_and_the_exit_is_one(self):
        (self.dir / "agents" / "stray").mkdir()
        (self.dir / "agents" / "newbie").mkdir()
        rows = [self.row("worker1", "codex"), self.row("Captain", home=self.dir / "elsewhere"),
                self.row("newbie"), self.row("outsider", home=self.dir / "elsewhere")]
        run = self.agent("check", rows=rows)
        self.assertEqual(run.status, 1)
        self.assertEqual(self.codes(run), [("wrong_tui", "worker1"), ("wrong_home", "Captain"),
                                           ("unlisted", "newbie"), ("unmapped", "newbie"), ("unmapped", "stray")])
        unlisted = run.doc["findings"][2]
        self.assertEqual(unlisted["command"][:4], ["fleet_agents.py", "entry", "add", "newbie"])
        self.assertNotIn("error", run.doc)

    def test_a_lane_home_counts_and_model_and_effort_stay_unverified(self):
        (self.dir / "agents" / "+crew" / "fresh").mkdir(parents=True)
        path = self.dir / "agents" / "fleet-config.yaml"
        path.write_text(path.read_text(encoding="utf-8").replace("  worker1:\n", "  worker1:\n    model: opus\n"),
                        encoding="utf-8")
        rows = [self.row("worker1"), self.row("fresh", home=self.dir / "agents" / "+crew" / "fresh")]
        run = self.agent("check", rows=rows)
        self.assertEqual(self.codes(run), [("unlisted", "fresh"), ("unmapped", "fresh")])
        self.assertEqual(run.doc["unverified"], [{"agent": "worker1", "model": "unverified", "effort": "unverified"}])

    def test_an_unknown_action_is_a_usage_error(self):
        self.assertEqual(self.agent("launch", "worker1").status, 2)

    def test_the_live_rows_come_from_the_herdr_skill_runner(self):
        module = types.ModuleType("herdr_lib.runner")
        module.HerdrRunner = object
        module.list_agents = lambda _runner: [{"name": "a"}]
        with mock.patch.object(herdr_names, "require_skill", lambda name: None), \
                mock.patch.dict(sys.modules, {"herdr_lib.runner": module}):
            self.assertEqual(herdr_names.live_agents(), [{"name": "a"}])

    def test_a_missing_herdr_skill_is_reported(self):
        def missing(name):
            raise FleetError("skill_missing", f"{name} is not installed", subject=name)

        with mock.patch.object(herdr_names, "require_skill", missing), self.assertRaises(FleetError):
            herdr_names.live_agents()


if __name__ == "__main__":
    unittest.main()
