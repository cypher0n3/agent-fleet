"""Tests of the herdr command-line runner, the run context, and the stored time forms.

Cites R-IMPL-005 (the herdr command line is one seam, faked in the other tests; here it is exercised against a
stand-in program), R-STATE-016 (a failed herdr command is the reason `herdr_error`), R-CONF-001 (the state folder is
`HERDR_SEND_STATE_DIR`, else `$XDG_STATE_HOME/herdr-send`, with the usual fallback), R-FLEET-070 and R-FLEET-218 (the
one selected configuration), R-FMT-014 (stored times are ISO 8601 with the local offset).
"""

import contextlib
import os
import shutil
import signal
import stat
import sys
import tempfile
import time
import unittest
from pathlib import Path

from agent_fleet_lib.errors import FleetError
from herdr_lib import context, runner, stamps

from ..run_support import gone
from .support import EPOCH, HerdrCase, write_fleet


class RunnerTests(unittest.TestCase):
    """HerdrRunner over a stand-in `herdr` script."""

    def setUp(self):
        stack = contextlib.ExitStack()
        self.addCleanup(stack.close)
        self.bin = Path(stack.enter_context(tempfile.TemporaryDirectory()))

    def program(self, body: str, shebang: str = "#!/bin/sh") -> runner.HerdrRunner:
        """Install a `herdr` script and return a runner whose PATH holds only it."""
        path = self.bin / "herdr"
        path.write_text(f"{shebang}\n{body}\n", encoding="utf-8")
        path.chmod(path.stat().st_mode | stat.S_IXUSR)
        return runner.HerdrRunner({"PATH": str(self.bin)})

    def code(self, call, *args) -> str:
        """Return the code a call raises."""
        with self.assertRaises(FleetError) as caught:
            call(*args)
        return caught.exception.code

    def test_a_json_object_is_parsed_and_the_arguments_are_passed(self):
        herdr = self.program('echo "{\\"args\\": \\"$*\\"}"')
        self.assertEqual(herdr.run(["agent", "list"]), {"args": "agent list"})

    def test_text_and_send_commands(self):
        herdr = self.program("echo hello")
        self.assertEqual(herdr.read_text(["pane", "read"]), "hello\n")
        self.assertIsNone(herdr.send(["pane", "run"]))

    def test_each_failure_is_a_herdr_error(self):
        self.assertEqual(self.code(self.program("echo 'not json'").run, ["x"]), "herdr_error")
        self.assertEqual(self.code(self.program("echo '[1]'").run, ["x"]), "herdr_error")
        self.assertEqual(self.code(self.program("exit 1").read_text, ["x"]), "herdr_error")
        self.assertEqual(self.code(self.program("echo broken >&2; exit 2").send, ["x"]), "herdr_error")
        self.assertEqual(self.code(self.program("echo out; exit 2").send, ["x"]), "herdr_error")
        self.assertEqual(self.code(self.program("true", "#!/no/such/interpreter").send, ["x"]), "herdr_error")

    def test_the_message_of_a_failed_command_is_its_error_text_else_its_output(self):
        with self.assertRaises(FleetError) as caught:
            self.program("echo broken >&2; exit 2").send(["x"])
        self.assertEqual(caught.exception.message, "broken")
        with self.assertRaises(FleetError) as caught:
            self.program("exit 2").send(["x"])
        self.assertEqual(caught.exception.message, "the herdr command failed")

    def test_a_call_past_the_time_limit_is_killed_with_every_process_it_started(self):
        marker = self.bin / "child.pid"
        herdr = self.program(f"{shutil.which('sleep')} 60 &\necho $! > {marker}\nwait")
        herdr.timeout = 1
        with self.assertRaises(FleetError) as caught:
            herdr.run(["agent", "list"])
        self.assertEqual((caught.exception.code, caught.exception.message),
                         ("herdr_error", "herdr ran longer than 1 seconds and was killed"))
        self.assertTrue(gone(int(marker.read_text(encoding="utf-8"))))

    def test_a_child_in_its_own_session_holding_the_pipe_does_not_delay_the_return(self):
        marker = self.bin / "child.pid"
        herdr = self.program(f"{shutil.which('setsid')} {shutil.which('sleep')} 20 &\necho $! > {marker}\nwait")
        herdr.timeout = 1
        started = time.monotonic()
        with self.assertRaises(FleetError):
            herdr.run(["agent", "list"])
        self.assertLess(time.monotonic() - started, 8)
        os.kill(int(marker.read_text(encoding="utf-8")), signal.SIGKILL)

    def test_a_call_with_its_own_timeout_runs_that_long_plus_thelimit_of(self):
        herdr = self.program(f"{shutil.which('sleep')} 2\necho '{{}}'")
        herdr.timeout = 1
        with self.assertRaises(FleetError):
            herdr.run(["agent", "list"])
        self.assertEqual(herdr.run(["agent", "start", "x", "--timeout", "3000"]), {})

    def test_a_timeout_that_is_not_a_whole_number_of_milliseconds_changes_nothing(self):
        herdr = self.program("echo '{}'")
        self.assertEqual(herdr.limit_of(["x", "--timeout", "soon"]), herdr.timeout)
        self.assertEqual(herdr.limit_of(["x", "--timeout"]), herdr.timeout)

    def test_the_time_limit_is_thirty_seconds(self):
        self.assertEqual(runner.HerdrRunner().timeout, 30)

    def test_a_missing_herdr_is_a_herdr_error(self):
        self.assertEqual(self.code(runner.HerdrRunner({"PATH": str(self.bin)}).send, ["x"]), "herdr_error")

    def test_without_an_environment_the_process_path_is_used(self):
        self.assertIsNone(runner.HerdrRunner().environ)


class ListingTests(unittest.TestCase):
    """The listing helpers over a fake runner."""

    class Fake:
        """Answers every run with one result."""

        def __init__(self, result):
            self.result = result

        def run(self, _):
            """Return the canned answer."""
            return self.result

    def test_agents_workspaces_and_one_agent(self):
        fake = self.Fake({"result": {"agents": [{"pane_id": "w1:p2"}], "workspaces": [{"id": "w1"}],
                                     "agent": {"pane_id": "w1:p2"}}})
        self.assertEqual(runner.list_agents(fake), [{"pane_id": "w1:p2"}])
        self.assertEqual(runner.list_workspaces(fake), [{"id": "w1"}])
        self.assertEqual(runner.get_agent(fake, "w1:p2"), {"pane_id": "w1:p2"})

    def test_an_empty_answer_is_an_empty_list_and_no_agent_is_a_herdr_error(self):
        fake = self.Fake({})
        self.assertEqual((runner.list_agents(fake), runner.list_workspaces(fake)), ([], []))
        with self.assertRaises(FleetError) as caught:
            runner.get_agent(fake, "w1:p2")
        self.assertEqual(caught.exception.code, "herdr_error")

    def test_a_result_that_is_not_an_object_is_a_herdr_error(self):
        with self.assertRaises(FleetError) as caught:
            runner.list_agents(self.Fake({"result": [1]}))
        self.assertEqual(caught.exception.code, "herdr_error")


class StateRootTests(unittest.TestCase):
    """state_root."""

    def test_the_variable_wins_then_xdg_then_the_home_folder(self):
        self.assertEqual(context.state_root({"HERDR_SEND_STATE_DIR": "/s", "XDG_STATE_HOME": "/x"}), Path("/s"))
        self.assertEqual(context.state_root({"XDG_STATE_HOME": "/x"}), Path("/x/herdr-send"))
        self.assertEqual(context.state_root({"HOME": "/home/user"}), Path("/home/user/.local/state/herdr-send"))
        self.assertEqual(context.state_root({"HERDR_SEND_STATE_DIR": " ", "XDG_STATE_HOME": " ", "HOME": "/h"}),
                         Path("/h/.local/state/herdr-send"))
        self.assertEqual(context.state_root({}), Path.home() / ".local" / "state" / "herdr-send")


class ContextTests(HerdrCase):
    """Context."""

    def test_the_state_dir_and_own_pane_come_from_the_environment(self):
        self.assertEqual(self.ctx.state_dir, self.state)
        self.assertEqual(self.ctx.own_pane, "w1:p1")
        self.environ["HERDR_PANE_ID"] = ""
        self.assertIsNone(self.ctx.own_pane)

    def test_no_work_root_is_no_configuration_and_a_found_one_is_read_once(self):
        self.assertIsNone(self.ctx.config())
        write_fleet(self)
        found = self.ctx.config()
        self.assertEqual(found.fleet, "demo")
        self.assertIs(self.ctx.config(), found)

    def test_any_other_configuration_failure_is_raised(self):
        write_fleet(self)
        (self.root / "agents" / "fleet-config.yaml").write_text("not: valid\n", encoding="utf-8")
        with self.assertRaises(FleetError):
            self.ctx.config()

    def test_the_interpreter_is_this_python_and_the_tool(self):
        self.assertEqual(self.ctx.interpreter(), [sys.executable, str(context.TOOL)])

    def test_a_detached_process_runs_on_and_its_error_output_is_appended(self):
        log = self.root / "run" / "err.log"
        process = context.spawn_detached([sys.executable, "-c", "import sys; sys.stderr.write('oops')"], log)
        self.addCleanup(process.wait)
        deadline = time.time() + 10
        while time.time() < deadline and not (log.exists() and log.read_text(encoding="utf-8")):
            time.sleep(0.05)
        self.assertEqual(log.read_text(encoding="utf-8"), "oops")
        self.assertEqual(log.parent.stat().st_mode & 0o777, 0o700)


class StampTests(unittest.TestCase):
    """stamps."""

    def test_an_instant_has_the_local_offset_and_reads_back(self):
        text = stamps.instant(EPOCH)
        self.assertRegex(text, r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d[+-]\d\d:\d\d$")
        self.assertEqual(stamps.seconds_of(text), EPOCH)
        self.assertEqual(stamps.moment(EPOCH).utcoffset(), stamps.moment(EPOCH + 1).utcoffset())


if __name__ == "__main__":
    unittest.main()
