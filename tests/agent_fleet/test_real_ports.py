"""The real ports: the herdr reader and sender, the board source, and their assembly."""

import hashlib
import importlib
import os
import shutil
import signal
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from agent_fleet_lib import fleet_config, yaml_subset
from agent_fleet_lib.errors import FleetError

from ..run_support import gone
from .daemon_support import DaemonCase, daemon_ports, load

herdr_ports, board_source, real_ports = load("herdr_ports"), load("board_source"), load("real_ports")
notifier, temp_agents = load("notifier"), load("temp_agents")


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
        for refusal, expected in (("typed_text", daemon_ports.Observation(
            "ready", "draft", draft_hash=hashlib.sha256(b"screen\nFalse").hexdigest())),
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

    def test_a_reminder_is_added_to_the_wake_text_and_to_a_retried_one(self):
        self.sender.send("captain", self.reasons, self.now, None, "Be busy.")
        self.assertTrue(self.calls[0][1].endswith("Be busy.\n"))
        self.sender.send("captain", self.reasons, self.now, "earlier-id", "Be busy.")
        self.assertEqual(self.calls[1][1], "WAKE: work_pending:t1\nWake id: earlier-id\nBe busy.\n")

    def test_an_admiral_note_is_sent_as_a_prompt_and_a_failure_names_its_outcome(self):
        self.assertIsNone(self.sender.notify("admiral", "Captain missed."))
        self.assertEqual(self.calls[0][0][2:6], ["prompt", "admiral", "-", "--from"])
        self.assertEqual(self.calls[0][1], "Captain missed.")
        self.out = "outcome: refused_retryable\nreason: typed_text\n"
        self.assertEqual(self.sender.notify("admiral", "x"), "refused_retryable")
        self.out = "nonsense: [\n"
        self.assertEqual(self.sender.notify("admiral", "x"), "herdr_error")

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

    def test_a_command_past_the_limit_is_killed_with_its_children_and_fails_at_once(self):
        with tempfile.TemporaryDirectory() as folder:
            marker = Path(folder) / "child.pid"
            script = f"{shutil.which('sleep')} 60 &\necho $! > {marker}\nwait"
            started = time.monotonic()
            status, out = herdr_ports.system_run(["sh", "-c", script], None, {"PATH": os.environ["PATH"]}, timeout=1)
            self.assertEqual((status, out), (herdr_ports.TIMED_OUT, ""))
            self.assertLess(time.monotonic() - started, 10)
            self.assertTrue(gone(int(marker.read_text(encoding="utf-8"))))

    def test_a_child_in_its_own_session_holding_the_pipe_does_not_delay_the_return(self):
        with tempfile.TemporaryDirectory() as folder:
            marker = Path(folder) / "child.pid"
            script = f"{shutil.which('setsid')} {shutil.which('sleep')} 20 &\necho $! > {marker}\nwait"
            started = time.monotonic()
            status, _ = herdr_ports.system_run(["sh", "-c", script], None, {"PATH": os.environ["PATH"]}, timeout=1)
            self.assertEqual(status, herdr_ports.TIMED_OUT)
            self.assertLess(time.monotonic() - started, 8)
            os.kill(int(marker.read_text(encoding="utf-8")), signal.SIGKILL)

    def test_the_limit_is_120_seconds(self):
        self.assertEqual(herdr_ports.RUN_SECONDS, 120)


class BoardTests(DaemonCase):
    """The board source."""

    def setUp(self):
        super().setUp()
        self.board_file = self.dir / "board.yaml"
        self.board_file.write_text("todos: []\n", encoding="utf-8")
        self.answers, self.calls = [], []
        self.source = board_source.TodosBoard(Path("/skills/task-management/scripts/todos.py"), self.board_file,
                                              self.env, self.execute)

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
        self.assertEqual(self.calls[0][0][2:], ["list", "--file", str(self.board_file), "--ready", "--all"])

    def test_a_captain_with_its_own_board_reads_that_board_and_its_own_last_good_copy(self):
        own = self.dir / "own" / "board.yaml"
        self.source.boards = {"captain": own}
        copy = board_source.last_good(self.env, own)
        copy.parent.mkdir(parents=True)
        copy.write_text("todos: []\n", encoding="utf-8")
        self.answers += [(1, "error: {code: file_invalid}\n"), self.listing({"id": "t3"})]
        reasons = self.source.reasons("captain", self.now, False)
        self.assertEqual((reasons.reasons[0]["subject"], reasons.stale), ("t3", True))
        self.assertEqual([call[0][4] for call in self.calls], [str(own), str(copy)])

    def test_an_unassigned_task_is_ready_for_any_captain(self):
        self.answers.append(self.listing({"id": "t2"}))
        self.assertEqual(self.source.reasons("captain", self.now, True).reasons[0]["subject"], "t2")

    def test_no_ready_task_is_no_reason(self):
        self.answers.append(self.listing({"id": "t9", "assignee": "other"}))
        self.assertEqual(self.source.reasons("captain", self.now, False), daemon_ports.Reasons([]))

    def test_the_last_good_copy_is_where_the_writer_keeps_it(self):
        digest = hashlib.sha256(str(self.board_file.resolve()).encode("utf-8")).hexdigest()[:12]
        self.assertEqual(self.source.copy, self.dir / "state" / "agent-tool-good" / f"{digest}-board.yaml")
        home = {"HOME": str(self.dir)}
        self.assertEqual(board_source.last_good(home, self.board_file).parent, self.dir / ".local" / "state" /
                         "agent-tool-good")

    def test_a_board_that_does_not_read_is_read_from_the_last_good_copy_and_marked_stale(self):
        self.source.copy.parent.mkdir(parents=True)
        self.source.copy.write_text("todos: [old]\n", encoding="utf-8")
        self.answers += [(1, "error: {code: file_invalid}\n"), self.listing({"id": "t3"})]
        reasons = self.source.reasons("captain", self.now, False)
        self.assertEqual((reasons.reasons[0]["subject"], reasons.stale), ("t3", True))
        self.assertEqual(self.calls[1][0][4], str(self.source.copy))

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
        for skill in ("agent-fleet", "decision-log", "herdr", "task-management"):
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
        self.assertEqual(ports.escalation.cards.script, self.tool.parents[2] / "decision-log" / "scripts"
                         / "decision_log.py")
        self.assertEqual(ports.escalation.evidence.board, ports.board.board)
        self.assertEqual(ports.escalation.alerts.clock(), self.clock.now())
        self.assertEqual(ports.upkeep.notifier().mode, "auto")
        self.assertIsInstance(ports.upkeep.capacity, real_ports.LiveCapacity)
        self.assertIs(ports.escalation.evidence.capacity, ports.upkeep.capacity)
        self.assertEqual(ports.upkeep.capacity.config.fleet, "demo")

    def test_each_captains_board_is_under_its_work_area_and_a_captain_with_none_reads_the_work_roots(self):
        area, other = self.dir / "area", self.dir / "other"
        for folder in (area, other):
            folder.mkdir()
        self.policy.write_text(f"captains:\n  - name: captain\n    work_area: {area}\n  - name: second\n"
                               f"    work_area: {other}\n  - name: third\nwork:\n  todos: b.yaml\n",
                               encoding="utf-8")
        with mock.patch("pathlib.Path.cwd", return_value=self.dir / "elsewhere"):
            ports = real_ports.assemble(self.env, "demo", self.clock, self.tool)
        self.assertEqual(ports.board.boards, {"captain": area / "b.yaml", "second": other / "b.yaml"})
        self.assertEqual(ports.board.board, self.dir / "b.yaml")
        self.assertEqual(ports.escalation.evidence.boards, ports.board.boards)
        self.assertEqual(ports.upkeep.pool.boards, (area / "b.yaml", other / "b.yaml", self.dir / "b.yaml"))

    def test_the_notes_follow_the_policys_desktop_mode_and_the_cards_show_them(self):
        host = notifier.Host("Linux", {}, "", lambda name: None, lambda path: False)
        for text, mode in (("", "auto"), ("notify: {desktop: off}\n", "off")):
            self.policy.write_text(f"captains:\n  - name: captain\n{text}work:\n  todos: b.yaml\n", encoding="utf-8")
            with mock.patch.object(notifier, "real_host", return_value=host), \
                    mock.patch("pathlib.Path.cwd", return_value=self.dir):
                ports = real_ports.assemble(self.env, "demo", self.clock, self.tool)
            self.assertEqual(ports.upkeep.notifier().mode, mode)
            self.assertEqual(ports.escalation.cards.show.__self__.notice.desktop, mode)

    def test_the_detector_records_the_workspaces_agents_and_leaves_the_rest_and_the_known(self):
        rows = [{"name": "Scout", "agent": "codex", "pane_id": "w1:p1", "workspace_id": "w1"},
                {"name": "Far", "agent": "codex", "pane_id": "w2:p1", "workspace_id": "w2"},
                {"name": "worker1", "agent": "claude", "pane_id": "w1:p2", "workspace_id": "w1"},
                {"name": "Odd Name", "agent": "codex", "pane_id": "w1:p3", "workspace_id": "w1"}]
        kit = SimpleNamespace(runner=SimpleNamespace(HerdrRunner=lambda environ: None,
                                                     list_agents=lambda runner: rows))
        file = temp_agents.path(self.env)
        detect = real_ports.detector(kit, self.env, "demo", [self.dir], {"w1"}, self.clock)
        refused = detect()
        self.assertEqual(list(refused), ["Odd Name"])
        self.assertEqual([row["agent"] for row in temp_agents.load(file)], ["Scout"])
        self.assertEqual(real_ports.detector(kit, self.env, "demo", [self.dir], set(), self.clock)(), {})

    def test_a_row_is_left_alone_when_nothing_changed_and_dropped_once_the_name_is_in_the_map(self):
        rows = [{"name": "Scout", "agent": "codex", "pane_id": "w1:p1", "workspace_id": "w1"},
                {"name": "worker1", "agent": "claude", "pane_id": "w1:p2", "workspace_id": "w1"}]
        kit = SimpleNamespace(runner=SimpleNamespace(HerdrRunner=lambda environ: None,
                                                     list_agents=lambda runner: rows))
        file = temp_agents.path(self.env)
        detect = real_ports.detector(kit, self.env, "demo", [self.dir], {"w1"}, self.clock)
        detect()
        temp_agents.update(file, lambda found: found.append(
            {"fleet": "demo", "agent": "worker1", "pane": "w1:p2", "started_at": "2026-01-01T00:00:00-05:00"}))
        before = file.stat().st_mtime_ns
        detect()
        self.assertEqual([row["agent"] for row in temp_agents.load(file)], ["Scout"])
        after = file.stat().st_mtime_ns
        self.assertNotEqual(before, after)
        detect()
        self.assertEqual(file.stat().st_mtime_ns, after)

    def test_the_work_root_variable_does_not_override_the_areas_the_policy_names(self):
        other = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, other)
        (other / "agents").mkdir()
        (other / "agents" / "fleet-config.yaml").write_text(
            "schema: 1\nkind: agent-fleet-config\nfleet: demo\nagents:\n  Scout: {purpose: x, tui: claude}\n",
            encoding="utf-8")
        document = {"captains": [{"name": "one", "work_area": str(self.dir)},
                                 {"name": "two", "work_area": str(other)}, {"name": "three"}]}
        default = fleet_config.load(None, self.env, self.dir)
        configs = real_ports.captain_configs(self.env, "demo", document, default)
        self.assertEqual({name: config.work_root for name, config in configs.items()},
                         {"one": self.dir, "two": other, "three": self.dir})
        rows = [{"name": "Scout", "agent": "claude", "pane_id": "w1:p1", "workspace_id": "w1"}]
        kit = SimpleNamespace(runner=SimpleNamespace(HerdrRunner=lambda environ: None,
                                                     list_agents=lambda runner: rows))
        real_ports.detector(kit, self.env, "demo", [other], {"w1"}, self.clock)()
        self.assertFalse(temp_agents.path(self.env).exists())
        self.assertEqual(real_ports.work_config(self.env, "demo", self.dir / "x").work_root, self.dir)

    def test_the_work_start_is_the_first_captains_work_area_else_none(self):
        self.assertIsNone(real_ports.work_start(self.env, "demo"))
        self.policy.write_text("captains:\n  - name: one\n    work_area: /a\n  - name: two\n    work_area: /b\n",
                               encoding="utf-8")
        self.assertEqual(real_ports.work_start(self.env, "demo"), Path("/a"))
        self.policy.write_text("captains:\n  - name: one\n", encoding="utf-8")
        self.assertIsNone(real_ports.work_start(self.env, "demo"))

    def test_the_work_root_variable_does_not_win_when_the_tool_starts_in_the_first_area_itself(self):
        other = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, other)
        (other / "agents").mkdir()
        (other / "agents" / "fleet-config.yaml").write_text(
            "schema: 1\nkind: agent-fleet-config\nfleet: demo\n", encoding="utf-8")
        self.policy.write_text(f"captains:\n  - name: one\n    work_area: {self.dir}\n", encoding="utf-8")
        env = {**self.env, "AGENT_WORK_ROOT": str(other)}
        self.assertEqual(real_ports.work_config(env, "demo", self.dir).work_root, self.dir)
        self.policy.write_text("captains:\n  - name: one\n", encoding="utf-8")
        self.assertEqual(real_ports.work_config(env, "demo", self.dir).work_root, other)

    def test_an_agent_in_the_map_of_any_captains_work_root_is_known_to_the_detector(self):
        other = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, other)
        (other / "agents").mkdir()
        (other / "agents" / "fleet-config.yaml").write_text(
            "schema: 1\nkind: agent-fleet-config\nfleet: demo\nagents:\n  Scout: {purpose: x, tui: claude}\n",
            encoding="utf-8")
        env = {key: value for key, value in self.env.items() if key != "AGENT_WORK_ROOT"}
        rows = [{"name": "Scout", "agent": "claude", "pane_id": "w1:p1", "workspace_id": "w1"},
                {"name": "Stray", "agent": "claude", "pane_id": "w1:p2", "workspace_id": "w1"}]
        kit = SimpleNamespace(runner=SimpleNamespace(HerdrRunner=lambda environ: None,
                                                     list_agents=lambda runner: rows))
        detect = real_ports.detector(kit, env, "demo", [self.dir, other], {"w1"}, self.clock)
        self.assertEqual(detect(), {})
        self.assertEqual([row["agent"] for row in temp_agents.load(temp_agents.path(env))], ["Stray"])

    def test_the_fleet_view_adds_the_agents_and_tuis_of_the_other_roots_where_the_first_has_none(self):
        first = fleet_config.FleetConfig(Path("/a"), None, "demo",
                                         {"agents": {"one": {"x": 1}}, "tuis": {"t": {"a": 1}}})
        second = fleet_config.FleetConfig(Path("/b"), None, "demo", {"agents": {"one": {"x": 2}, "two": {}},
                                                                     "tuis": {"u": {}}})
        view = real_ports.fleet_view(first, [second])
        self.assertEqual((view.work_root, view.agents, sorted(view.tuis)), (Path("/a"), {"one": {"x": 1}, "two": {}},
                                                                            ["t", "u"]))

    def test_each_work_root_gives_its_agents_to_its_first_captain_only(self):
        first = fleet_config.FleetConfig(Path("/a"), None, "demo", {"agents": {"one": {}}})
        second = fleet_config.FleetConfig(Path("/b"), None, "demo", {"agents": {"two": {}}})
        configs = {"c1": first, "c2": first, "c3": second}
        self.assertEqual(real_ports.root_agents(["c1", "c2", "c3"], configs), {"c1": ["one"], "c3": ["two"]})

    def test_the_detector_scans_the_workspaces_the_captains_name(self):
        document = {"captains": [{"name": "one", "workspace_id": "w1", "worker_workspace_id": "w2"},
                                 {"name": "two", "workspace_id": "w3"}, {"name": "three"}]}
        self.assertEqual(real_ports.captain_workspaces(document), {"w1", "w2", "w3"})

    def test_the_cards_know_each_captains_work_area(self):
        self.policy.write_text(f"captains:\n  - name: captain\n    work_area: {self.dir}\n  - name: other\n"
                               "  - name: odd\n    work_area: 3\nwork:\n  todos: b.yaml\n", encoding="utf-8")
        with mock.patch("pathlib.Path.cwd", return_value=self.dir):
            ports = real_ports.assemble(self.env, "demo", self.clock, self.tool)
        self.assertEqual(ports.escalation.cards.work_areas, {"captain": str(self.dir)})

    def test_the_default_build_finds_the_skills_from_the_running_tool(self):
        self.policy.write_text("work:\n  todos: b.yaml\n", encoding="utf-8")
        with mock.patch.object(sys.modules["__main__"], "__file__", str(self.tool), create=True), \
                mock.patch("pathlib.Path.cwd", return_value=self.dir):
            ports = real_ports.build(self.env, "demo", self.clock)
        self.assertEqual(ports.board.board, self.dir / "b.yaml")

    def test_the_watcher_gets_the_workspaces_and_the_kinds(self):
        self.policy.write_text("captains:\n  - name: captain\n    worker_workspace_id: w2\n  - name: other\n  - 3\n"
                               "work:\n  todos: b.yaml\n", encoding="utf-8")
        with mock.patch("pathlib.Path.cwd", return_value=self.dir):
            ports = real_ports.assemble(self.env, "demo", self.clock, self.tool)
        self.assertEqual((ports.watcher.workspaces, sorted(ports.watcher.captains)),
                         ({"captain": "w2"}, ["captain", "other"]))

    def test_a_policy_without_a_board_or_that_cannot_be_read_is_a_configuration_error(self):
        for text in ("captains: []\n", "work: {}\n", "work: {todos: ''}\n", "- a\n"):
            with self.subTest(text=text):
                self.policy.write_text(text, encoding="utf-8")
                with self.assertRaises(FleetError) as caught:
                    real_ports.board_path(real_ports.policy_document(self.env, "demo"), self.config)
                self.assertEqual(caught.exception.code, "config_invalid")
        self.assertEqual(real_ports.captains_of({"captains": "x"}), [])
        self.policy.write_text("x: [unclosed\n", encoding="utf-8")
        with self.assertRaises(FleetError):
            real_ports.policy_document(self.env, "demo")
        self.policy.unlink()
        with self.assertRaises(FleetError):
            real_ports.policy_document(self.env, "demo")

    def test_a_missing_sibling_skill_is_named(self):
        self.policy.write_text("work:\n  todos: b.yaml\n", encoding="utf-8")
        with mock.patch("pathlib.Path.cwd", return_value=self.dir), self.assertRaises(FleetError) as caught:
            real_ports.assemble(self.env, "demo", self.clock, self.dir / "a" / "b" / "c" / "tool.py")
        self.assertEqual(caught.exception.code, "skill_missing")


herdr_watch = load("herdr_watch")


class WatchRunner:
    """Answers the herdr commands the watcher runs."""

    def __init__(self, panes=None, shells=None, unreadable=()):
        self.panes, self.shells, self.unreadable, self.asked = panes or [], shells or {}, set(unreadable), []

    def run(self, argv):
        """Answer `pane list` and `pane process-info`."""
        self.asked.append(argv)
        if argv[:2] == ["pane", "list"]:
            return {"result": {"panes": self.panes}}
        shell = self.shells[argv[3]]
        if shell is None:
            raise fault("herdr_error")
        return {"result": {"process_info": {"foreground_process_group_id": 5, "shell_pid": 5 if shell else 6}}}

    def read_text(self, argv):
        """Return the tail of a pane, or fail."""
        if argv[2] in self.unreadable:
            raise fault("herdr_error")
        return f"tail of {argv[2]}"


def watch_kit(rows, runner):
    """Return a kit whose runner is `runner` and whose agent list is `rows`."""
    def list_agents(_runner):
        if isinstance(rows, FleetError):
            raise rows
        return rows

    return SimpleNamespace(runner=SimpleNamespace(HerdrRunner=lambda _environ: runner, list_agents=list_agents))


def row(name, pane, workspace="w1", status="working", kind="claude"):
    """Return an `agent list` row."""
    return {"name": name, "pane_id": pane, "workspace_id": workspace, "agent_status": status, "agent": kind}


class FakeLists:
    """A hang watch list in memory."""

    def __init__(self):
        self.entries, self.removed, self.error = ["listed"], [], None

    def read(self, captain):
        """Return the entries."""
        del captain
        return self.entries

    def remove(self, captain, entry):
        """Take an entry off, or fail."""
        self.removed.append((captain, entry))
        return self.error


class WatcherTests(unittest.TestCase):
    """The hang watch's herdr port."""

    TUIS = {"claude": {"verified": True, "stall_ignore": [r"\d+s"], "blocked_pattern": "Allow"}, "bad": {
        "stall_ignore": ["("]}}

    def watcher(self, rows, runner=None):
        """Return a watcher over the rows."""
        return herdr_watch.HerdrWatcher(watch_kit(rows, runner or WatchRunner()), {}, {"captain": "w1"}, self.TUIS,
                                        ["Captain"], FakeLists())

    def test_the_agents_of_the_worker_workspace_are_scanned_without_the_captain(self):
        rows = [row("captain", "p0"), row("w1", "p1", status="idle"), row("far", "p2", "w9"), row("listed", "p3", "w9")]
        scan = self.watcher(rows).scan("captain", ["listed"], [])
        seen = {name: (item.pane, item.status, item.tui, item.tail) for name, item in scan.agents.items()}
        self.assertEqual(seen, {"w1": ("p1", "idle", "claude", "tail of p1"),
                                "listed": ("p3", "working", "claude", "tail of p3")})
        self.assertEqual((scan.elsewhere, scan.bare), (frozenset(), {}))

    def test_an_agent_in_a_workspace_the_captain_does_not_watch_is_not_scanned(self):
        scan = herdr_watch.HerdrWatcher(watch_kit([row("w1", "p1")], WatchRunner()), {}, {}, {}, [], FakeLists()).scan(
            "captain", [], [])
        self.assertEqual(scan.agents, {})

    def test_a_tracked_pane_shown_outside_the_scope_is_elsewhere(self):
        scan = self.watcher([row("far", "p2", "w9")]).scan("captain", [], ["p2", "p7"])
        self.assertEqual((scan.agents, scan.elsewhere), ({}, frozenset({"p2"})))

    def test_a_tracked_pane_with_no_agent_is_read_and_checked_for_its_shell(self):
        runner = WatchRunner(panes=[{"pane_id": "p5", "agent_status": "unknown"}, {"pane_id": "p6"},
                                    {"pane_id": "p7"}, {"pane_id": "p8"}], shells={"p5": True, "p6": False, "p7": None},
                             unreadable={"p8"})
        scan = self.watcher([row("w1", "p1")], runner).scan("captain", [], ["p5", "p6", "p7", "p8", "p1"])
        self.assertEqual({pane: (seen.at_shell, seen.status, seen.tail) for pane, seen in scan.bare.items()},
                         {"p5": (True, "unknown", "tail of p5"), "p6": (False, "unknown", "tail of p6"),
                          "p7": (None, "unknown", "tail of p7")})

    def test_a_pane_whose_tail_cannot_be_read_is_left_out(self):
        scan = self.watcher([row("w1", "p1")], WatchRunner(unreadable={"p1"})).scan("captain", [], [])
        self.assertEqual(scan.agents, {})

    def test_the_pane_listing_is_not_asked_when_no_pane_is_tracked(self):
        runner = WatchRunner()
        self.watcher([row("w1", "p1")], runner).scan("captain", [], [])
        self.assertEqual(runner.asked, [])

    def test_a_herdr_failure_is_herdr_down(self):
        with self.assertRaises(daemon_ports.HerdrDown):
            self.watcher(fault("herdr_error")).scan("captain", [], [])

    def test_the_kinds_come_from_the_configured_tuis_and_a_bad_pattern_makes_none_verified(self):
        watcher = self.watcher([])
        kind = watcher.kind("claude")
        self.assertEqual((kind.verified, [p.pattern for p in kind.ignore], kind.blocked.pattern),
                         (True, [r"\d+s"], "Allow"))
        for name in ("bad", "other", None):
            self.assertEqual(watcher.kind(name), herdr_watch.Kind())

    def test_the_list_is_read_and_written_through_the_lists(self):
        watcher = self.watcher([])
        watcher.lists.error = "locked"
        self.assertEqual((watcher.listed("captain"), watcher.drop("captain", "w1")), (["listed"], "locked"))
        self.assertEqual(watcher.lists.removed, [("captain", "w1")])

    def test_a_listed_pane_entry_is_found_by_its_pane_id_and_names_are_compared_in_lowercase(self):
        rows = [row("Listed", "p3", "w9"), row("Other", "p4", "w9"), row("Far", "p5", "w9")]
        scan = self.watcher(rows).scan("captain", ["listed", "pane:p4"], [])
        self.assertEqual(sorted(scan.agents), ["listed", "pane:p4"])
