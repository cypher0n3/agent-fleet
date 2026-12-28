"""Tests of the live herdr seam, with the herdr skill's runner and the safe-send process replaced.

Cites R-FLEET-005. A live herdr needs a server, so the runner and the process run are fakes that say what herdr answers.
"""

import subprocess
import sys
import types
import unittest
from pathlib import Path
from unittest import mock

from agent_fleet_lib.errors import FleetError

from .support import load

herdr_live = load("herdr_live")


class FakeRunner:
    """Stands in for `HerdrRunner`: answers by the first words of the command and records every command."""

    def __init__(self, answers=None, error=None):
        self.answers, self.error, self.commands = answers or {}, error, []

    def run(self, argv):
        """Return the answer for the command, or raise the configured error."""
        self.commands.append(argv)
        if self.error:
            raise self.error
        return self.answers.get(" ".join(argv[:2]), {})


def seam(runner):
    """Return a `Live` whose herdr skill and runner are fakes."""
    module = types.ModuleType("herdr_lib.runner")
    module.HerdrRunner = lambda: runner
    module.list_agents = lambda _runner: [{"name": "ada"}]
    with mock.patch.object(herdr_live, "require_skill", lambda name: Path("/skills/herdr/scripts")), \
            mock.patch.dict(sys.modules, {"herdr_lib.runner": module}):
        return herdr_live.Live({"HOME": "/h"})


class LiveTests(unittest.TestCase):
    """What the seam asks herdr."""

    def test_the_rows_are_herdrs_agent_list(self):
        self.assertEqual(seam(FakeRunner()).agents(), [{"name": "ada"}])

    def test_a_pane_is_at_a_prompt_when_the_shell_is_the_foreground_group(self):
        for info, expected in (({"shell_pid": 7, "foreground_process_group_id": 7}, True),
                               ({"shell_pid": 7, "foreground_process_group_id": 9}, False),
                               ({"shell_pid": 7}, None), ({}, None)):
            runner = FakeRunner({"pane process-info": {"result": info}})
            self.assertIs(seam(runner).at_prompt("w1:p1"), expected)
            self.assertEqual(runner.commands, [["pane", "process-info", "--pane", "w1:p1"]])

    def test_start_passes_the_arguments_after_a_separator_and_reports_ready(self):
        runner = FakeRunner()
        self.assertTrue(seam(runner).start("ada", "pilot", "w1:p1", ["--x"], 5000))
        self.assertTrue(seam(runner).start("ada", "pilot", "w1:p1", [], 5000))
        self.assertEqual(runner.commands[0], ["agent", "start", "ada", "--kind", "pilot", "--pane", "w1:p1",
                                              "--timeout", "5000", "--", "--x"])
        self.assertNotIn("--", runner.commands[1])

    def test_agent_not_ready_is_not_a_failed_start_and_any_other_error_is(self):
        self.assertFalse(seam(FakeRunner(error=FleetError("herdr_error", "agent_not_ready: no frame"))).start(
            "ada", "pilot", "w1:p1", [], 1))
        with self.assertRaises(FleetError):
            seam(FakeRunner(error=FleetError("herdr_error", "no such pane"))).start("ada", "pilot", "w1:p1", [], 1)

    def test_a_send_goes_through_herdr_send_and_only_its_result_counts(self):
        done = types.SimpleNamespace(stdout="result: sent\n")
        with mock.patch.object(subprocess, "run", return_value=done) as run:
            self.assertEqual(seam(FakeRunner()).send("ada", "/name ada", True), "sent")
            seam(FakeRunner()).send("ada", "/name ada", False)
        outside, inside = (call.args[0] for call in run.call_args_list)
        self.assertEqual(outside[1:4], ["/skills/herdr/scripts/herdr_send.py", "prompt", "ada"])
        self.assertIn("--no-handoff", outside)
        self.assertIn("--again", outside)
        self.assertEqual(outside[-3:], ["--external-caller", "--from", "fleet-agents"])
        self.assertNotIn("--external-caller", inside)
        for stdout in ("", "[]\n", "result: {\n"):
            with mock.patch.object(subprocess, "run", return_value=types.SimpleNamespace(stdout=stdout)):
                self.assertEqual(seam(FakeRunner()).send("ada", "x", False), "failed")


if __name__ == "__main__":
    unittest.main()
