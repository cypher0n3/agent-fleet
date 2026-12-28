"""The real ports: the herdr reader and sender, the board source, and their assembly."""

import importlib
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from agent_fleet_lib import yaml_subset
from agent_fleet_lib.errors import FleetError

from .daemon_support import DaemonCase, daemon_ports, load

herdr_ports, board_source, real_ports = load("herdr_ports"), load("board_source"), load("real_ports")


def agent(status="idle", ready=True):
    """Return the `agent get` record of a pane."""
    return {"agent_status": status, "interactive_ready": ready}


def fault(code):
    """Return an error with a code of the herdr skill, which the shared closed list does not hold until it merges."""
    error = FleetError("internal_error", "refused")
    error.code = code
    return error


class FakeKit:
    """Stands in for the herdr skill's runner, detector and profiles."""

    faint = False

    def __init__(self, rows, agents, refusal=None, profile=True):
        self.seen = SimpleNamespace(rows=rows, agents=agents, refusal=refusal, reads=[])
        self.runner = SimpleNamespace(HerdrRunner=self.herdr_runner, list_agents=self.list_agents,
                                      get_agent=lambda _runner, pane: self.seen.agents[pane])
        self.detect = SimpleNamespace(screen_lines=lambda text, faint: [text, faint], classify=self.classify)
        self.profiles = SimpleNamespace(profile_for=lambda kind, _override: self.profile(kind) if profile else None)

    def herdr_runner(self, environ):
        """Return the runner."""
        return SimpleNamespace(environ=environ, read_text=lambda argv: self.seen.reads.append(argv) or "screen")

    def list_agents(self, _runner):
        """Return the rows, or fail the way herdr does."""
        if isinstance(self.seen.rows, FleetError):
            raise self.seen.rows
        return self.seen.rows

    def profile(self, _kind):
        """Return a profile."""
        return SimpleNamespace(faint_is_suggestion=self.faint)

    def classify(self, _lines, _profile):
        """Raise the configured refusal."""
        if self.seen.refusal:
            raise fault(self.seen.refusal)


ROWS = [{"name": "Captain", "pane_id": "p1", "agent": "claude"}, {"name": "other", "pane_id": "p2", "agent": "codex"}]


class ReaderTests(unittest.TestCase):
    """The fleet reader."""

    def read(self, kit, captains=("captain",)):
        """Return what the reader sees of the captains."""
        return herdr_ports.HerdrFleetReader(kit, {}).read(captains)

    def test_a_captain_is_found_by_name_without_regard_to_case(self):
        seen = self.read(FakeKit(ROWS, {"p1": agent("working")}))
        self.assertEqual(seen, {"captain": daemon_ports.Observation("working")})

    def test_a_captain_herdr_does_not_list_is_none(self):
        self.assertEqual(self.read(FakeKit(ROWS, {}), ("ghost",)), {"ghost": None})

    def test_idle_and_done_are_ready(self):
        for status in ("idle", "done"):
            with self.subTest(status=status):
                self.assertEqual(self.read(FakeKit(ROWS, {"p1": agent(status)}))["captain"].state, "ready")

    def test_a_blocked_agent_is_blocked_and_the_rest_unknown(self):
        for status, ready, state in (("blocked", True, "blocked"), ("unknown", True, "unknown"),
                                     ("weird", True, "unknown"), ("idle", False, "unknown")):
            with self.subTest(status=status, ready=ready):
                self.assertEqual(self.read(FakeKit(ROWS, {"p1": agent(status, ready)}))["captain"],
                                 daemon_ports.Observation(state))

    def test_a_kind_without_a_profile_has_an_unverified_input_box(self):
        seen = self.read(FakeKit(ROWS, {"p1": agent()}, profile=False))
        self.assertEqual(seen["captain"], daemon_ports.Observation("ready", "unverified", "no_profile"))

    def test_typed_text_is_a_draft_and_other_refusals_an_unverified_box(self):
        for refusal, expected in (("typed_text", daemon_ports.Observation("ready", "draft")),
                                  ("no_input_frame", daemon_ports.Observation("ready", "unverified", "no_frame"))):
            with self.subTest(refusal=refusal):
                self.assertEqual(self.read(FakeKit(ROWS, {"p1": agent()}, refusal))["captain"], expected)

    def test_a_faint_suggestion_profile_reads_the_screen_with_colors(self):
        kit = FakeKit(ROWS, {"p1": agent()})
        kit.faint = True
        self.read(kit)
        self.assertEqual(kit.seen.reads, [["pane", "read", "p1", "--source", "visible", "--ansi"]])

    def test_a_herdr_failure_is_herdr_down(self):
        with self.assertRaises(daemon_ports.HerdrDown):
            self.read(FakeKit(fault("herdr_error"), {}))


class SenderTests(DaemonCase):
    """The sender."""

    def setUp(self):
        super().setUp()
        self.calls, self.status = [], 0
        self.out = "outcome: sent\nreason: null\nretryable: false\nstop: false\n"
        scripts = Path("/skills/herdr/scripts")
        self.sender = herdr_ports.HerdrSender(scripts, self.env, "demo", self.config, self.execute)
        self.reasons = [{"code": "work_pending", "subject": "t1"}]

    def execute(self, argv, text, environ):
        """Record the command and answer with the canned report."""
        self.calls.append((argv, text, environ))
        return self.status, self.out

    def test_a_wake_is_sent_as_one_prompt_from_the_daemon_and_the_report_is_read(self):
        report = self.sender.send("captain", self.reasons, self.now)
        argv, text, _ = self.calls[0]
        self.assertEqual(argv[1], "/skills/herdr/scripts/herdr_send.py")
        self.assertEqual(argv[2:], ["prompt", "captain", "-", "--from", "fleet-monitor@demo", "--external-caller",
                                    "--no-handoff", "--wait", "0"])
        self.assertTrue(text.startswith("WAKE: work_pending:t1\nWake id: "))
        self.assertEqual((report.outcome, report.reason, report.retryable, report.stop, report.kept, report.exit_code),
                         ("sent", None, False, False, False, 0))
        self.assertEqual(report.composed.text, text)

    def test_a_refusal_carries_its_reason_and_what_was_kept(self):
        self.status = 3
        self.out = "outcome: refused_retryable\nreason: typed_text\nretryable: true\nstop: true\nkept: true\n"
        report = self.sender.send("captain", self.reasons, self.now)
        self.assertEqual((report.outcome, report.reason, report.retryable, report.stop, report.kept, report.exit_code),
                         ("refused_retryable", "typed_text", True, True, True, 3))

    def test_output_that_is_not_a_report_is_a_herdr_error(self):
        for out in ("{{ not yaml", "just: text\n", "- a\n"):
            with self.subTest(out=out):
                self.out, self.status = out, 1
                report = self.sender.send("captain", self.reasons, self.now)
                self.assertEqual((report.outcome, report.exit_code), ("herdr_error", 1))

    def test_a_retry_keeps_the_wake_id_it_is_given(self):
        report = self.sender.send("captain", self.reasons, self.now, "earlier-id")
        self.assertEqual((report.composed.id, self.calls[0][1]),
                         ("earlier-id", "WAKE: work_pending:t1\nWake id: earlier-id\n"))

    def test_a_retry_of_a_long_wake_sends_the_file_it_wrote(self):
        reasons = [{"code": "work_pending", "subject": "t" * 400} for _ in range(8)]
        report = self.sender.send("captain", reasons, self.now, "earlier-id")
        self.assertEqual(report.composed.form, "file")
        self.assertTrue(self.calls[0][1].startswith("WAKE "))

    def test_the_sweep_drops_what_the_daemon_left_saved(self):
        self.sender.sweep("captain")
        self.assertEqual(self.calls[0][0][2:],
                         ["pending", "drop", "--target", "captain", "--from", "fleet-monitor@demo"])


class SystemRunTests(unittest.TestCase):
    """The subprocess runner."""

    def test_a_command_gets_its_text_and_returns_its_status_and_output(self):
        status, out = herdr_ports.system_run([sys.executable, "-c", "import sys; print(sys.stdin.read().upper()); "
                                              "raise SystemExit(4)"], "abc", {})
        self.assertEqual((status, out.strip()), (4, "ABC"))


class BoardTests(DaemonCase):
    """The board source."""

    def setUp(self):
        super().setUp()
        self.board_file = self.dir / "board.yaml"
        self.board_file.write_text("todos: []\n", encoding="utf-8")
        self.answers, self.calls = [], []
        self.source = board_source.TodosBoard(Path("/skills/task-management/scripts/todos.py"), self.board_file,
                                              self.folder, self.env, self.execute)

    def execute(self, argv, text, environ):
        """Answer with the next canned list."""
        self.calls.append((argv, text, environ))
        return self.answers.pop(0)

    @staticmethod
    def listing(*items):
        """Return a successful `todos.py list` answer."""
        return 0, yaml_subset.dumps({"items": list(items)})

    def test_the_first_ready_task_of_the_captain_is_the_reason(self):
        self.answers.append(self.listing({"id": "t9", "assignee": "other@demo"},
                                         {"id": "t1", "assignee": "Captain@demo"}, {"id": "t2"}))
        reasons = self.source.reasons("captain", self.now, False)
        self.assertEqual(reasons, daemon_ports.Reasons([{"code": "work_pending", "subject": "t1"}]))
        self.assertEqual(self.calls[0][0][2:], ["list", "--file", str(self.board_file), "--status", "pending", "--all"])

    def test_an_unassigned_task_is_ready_for_any_captain(self):
        self.answers.append(self.listing({"id": "t2"}))
        self.assertEqual(self.source.reasons("captain", self.now, True).reasons[0]["subject"], "t2")

    def test_no_ready_task_is_no_reason_and_the_board_is_copied(self):
        self.answers.append(self.listing({"id": "t9", "assignee": "other"}))
        self.assertEqual(self.source.reasons("captain", self.now, False).reasons, [])
        self.assertEqual((self.folder / board_source.LAST_GOOD).read_text(encoding="utf-8"), "todos: []\n")

    def test_a_board_that_does_not_read_is_read_from_the_last_good_copy(self):
        self.folder.mkdir(parents=True, exist_ok=True)
        (self.folder / board_source.LAST_GOOD).write_text("todos: [old]\n", encoding="utf-8")
        self.answers += [(1, "error: {code: file_invalid}\n"), self.listing({"id": "t3"})]
        self.assertEqual(self.source.reasons("captain", self.now, False).reasons[0]["subject"], "t3")
        self.assertEqual(self.calls[1][0][4], str(self.folder / board_source.LAST_GOOD))

    def test_a_board_with_no_copy_is_unreadable(self):
        for answer in ((1, "error: {code: file_invalid}\n"), (0, "{{ no"), (0, "items: nope\n"), (0, "- a\n")):
            with self.subTest(answer=answer):
                self.answers[:] = [answer]
                with self.assertRaises(daemon_ports.BoardUnreadable) as caught:
                    self.source.reasons("captain", self.now, False)
                self.assertEqual(str(caught.exception), str(self.board_file))


class AssemblyTests(DaemonCase):
    """The assembly of the real ports from the sibling skills."""

    def setUp(self):
        super().setUp()
        root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, root)
        for skill in ("agent-fleet", "herdr", "task-management"):
            (root / "skills" / skill / "scripts").mkdir(parents=True)
            (root / "skills" / skill / "SKILL.md").write_text("---\nname: x\n---\n", encoding="utf-8")
        library = root / "skills" / "herdr" / "scripts" / "herdr_lib"
        library.mkdir()
        (library / "__init__.py").write_text("", encoding="utf-8")
        (library / "runner.py").write_text(
            "class HerdrRunner:\n    def __init__(self, environ):\n        self.environ = environ\n", encoding="utf-8")
        for name in ("detect", "profiles"):
            (library / f"{name}.py").write_text("", encoding="utf-8")
        self.tool = root / "skills" / "agent-fleet" / "scripts" / "fleet_monitor.py"
        self.herdr_scripts = root / "skills" / "herdr" / "scripts"
        self.addCleanup(self.forget)
        policy = self.dir / "xdg" / "agent-fleet" / "fleets" / "demo"
        policy.mkdir(parents=True, exist_ok=True)
        self.policy = policy / "policy.yaml"

    def forget(self):
        """Remove the fake herdr library from the interpreter."""
        for name in [name for name in sys.modules if name == "herdr_lib" or name.startswith("herdr_lib.")]:
            del sys.modules[name]
        sys.path[:] = [item for item in sys.path if item != str(self.herdr_scripts)]
        importlib.invalidate_caches()

    def test_the_ports_are_built_from_the_skills_and_the_policys_board(self):
        self.policy.write_text("captains:\n  - name: captain\nwork:\n  todos: boards/main.yaml\n", encoding="utf-8")
        with mock.patch.dict(self.env, {}), mock.patch("pathlib.Path.cwd", return_value=self.dir):
            ports = real_ports.assemble(self.env, "demo", self.clock, self.tool)
        self.assertEqual(ports.board.board, self.dir / "boards" / "main.yaml")
        self.assertEqual(ports.board.script, self.tool.parents[2] / "task-management" / "scripts" / "todos.py")
        self.assertEqual(ports.sender.script, str(self.herdr_scripts / "herdr_send.py"))
        self.assertIs(ports.clock, self.clock)

    def test_the_default_build_finds_the_skills_from_the_running_tool(self):
        self.policy.write_text("work:\n  todos: b.yaml\n", encoding="utf-8")
        with mock.patch.object(sys.modules["__main__"], "__file__", str(self.tool), create=True), \
                mock.patch("pathlib.Path.cwd", return_value=self.dir):
            ports = real_ports.build(self.env, "demo", self.clock)
        self.assertEqual(ports.board.board, self.dir / "b.yaml")

    def test_a_policy_without_a_board_or_that_cannot_be_read_is_a_configuration_error(self):
        config = self.config
        for text in ("captains: []\n", "work: {}\n", "work: {todos: ''}\n", "- a\n", "x: [unclosed\n"):
            with self.subTest(text=text):
                self.policy.write_text(text, encoding="utf-8")
                with self.assertRaises(FleetError) as caught:
                    real_ports.board_path(self.env, "demo", config)
                self.assertEqual(caught.exception.code, "config_invalid")
        self.policy.unlink()
        with self.assertRaises(FleetError):
            real_ports.board_path(self.env, "demo", config)

    def test_a_missing_sibling_skill_is_named(self):
        with mock.patch("pathlib.Path.cwd", return_value=self.dir), self.assertRaises(FleetError) as caught:
            real_ports.assemble(self.env, "demo", self.clock, self.dir / "a" / "b" / "c" / "tool.py")
        self.assertEqual(caught.exception.code, "skill_missing")
