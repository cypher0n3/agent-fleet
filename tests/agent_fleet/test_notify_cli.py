"""Tests of the command line of `fleet_notify.py`: who may send, the card, the gate, the notifier, and the result.

Cites R-FLEET-162 to R-FLEET-169, R-FLEET-171, docs/specs/fleet-notifications.md#sending-a-note.
"""

import io
import runpy
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

from agent_fleet_lib.errors import FleetError

from .budget_support import BudgetCase, read_yaml
from .support import SCRIPTS_TOOL, Run, load

cli = load("notify_cli")
cards_mod = load("notify_cards")
notifier = load("notifier")

POLICY = """kind: agent-fleet-policy
schema: 1
admiral:
  name: Rear
quartermaster:
  name: Bond
captains:
  - name: captain
    worker_workspace_id: w1
  - name: second
    worker_workspace_id: w2
notify:
  desktop: on
  quiet_hours: {start: "13:00", end: "15:00"}
"""
NAMES = {"p1": "Captain", "p2": "bond", "p3": "REAR", "p4": "worker", "p5": "stranger"}
WORKSPACES = {"p4": "w1", "p5": "w9"}


class NoteCase(BudgetCase):
    """A fleet policy, a fake notifier, a fake card writer, and herdr panes."""

    policy_text = POLICY

    def setUp(self):
        super().setUp()
        self.cards, self.events, self.calls, self.open = [], [], [], set()
        self.status = 0
        self.machine = {"commands": ("notify-send",), "sockets": ("/run/user/1000/bus",)}
        self.card_error = None

    def write_policy(self, text):
        """Replace the fleet policy."""
        (self.dir / "config" / "agent-fleet" / "fleets" / "qm" / "policy.yaml").write_text(text, encoding="utf-8")

    def host(self):
        """Return the fake notifier host."""
        def run(argv, _timeout):
            self.calls.append(argv)
            return self.status

        return notifier.Host("Linux", {"XDG_RUNTIME_DIR": "/run/user/1000"}, "",
                             lambda name: name if name in self.machine["commands"] else None,
                             lambda path: path in self.machine["sockets"], run)

    def write(self, card):
        """Collect a card, or fail."""
        if self.card_error:
            raise self.card_error
        self.cards.append(card)

    def process(self, pane="p1", stdin=""):
        """Return the process of one call."""
        environ = {**self.env, **({"HERDR_PANE_ID": pane} if pane else {})}
        seams = cli.Seams(host=self.host(), cards=self.write, workspace_of=WORKSPACES.get,
                          open_keys=lambda fleet: self.open, exists=lambda text: text == "/tmp/ci.log",
                          audit=lambda event, data, detail=None: self.events.append((event, data, detail)))
        return cli.Process(environ=environ, clock=self.clock, stdin=io.StringIO(stdin), seams=seams,
                           pane_name=NAMES.get)

    def note(self, *argv, pane="p1", stdin=""):
        """Run `fleet_notify.py note` and return what it printed."""
        out, err = io.StringIO(), io.StringIO()
        status = cli.main(["note", *argv], out, err, self.process(pane, stdin))
        return Run(status, out.getvalue(), err.getvalue())

    def good(self, *extra, **kwargs):
        """Send a valid urgent note."""
        return self.note("--level", "urgent", "--title", "alpha: push blocked", "--body", "CI fails.", *extra, **kwargs)


class SenderTests(NoteCase):
    """Who may send."""

    def test_a_captain_sends_an_urgent_note_and_it_is_shown(self):
        run = self.good("--link", "/tmp/ci.log")
        self.assertEqual(run.status, 0, run.out)
        result = run.doc["result"]
        self.assertEqual((result["outcome"], result["shown"], result["card_written"], result["level"]),
                         ("sent", True, True, "urgent"))
        self.assertRegex(result["key"], r"^note:qm:Captain:\d{8}T\d{12}-0500$")
        card = self.cards[0]
        self.assertEqual((card.question, card.requester, card.fleet), ("alpha: push blocked", "Captain@qm", "qm"))
        self.assertEqual(card.context, "CI fails.\n\nLevel: urgent\nLink: file:///tmp/ci.log")
        self.assertEqual(self.calls[0][:3], ["notify-send", "--urgency", "critical"])
        self.assertEqual(self.calls[0][-1], "CI fails.\nfile:///tmp/ci.log")
        self.assertEqual(self.events[0], ("notify", {"key": result["key"], "result": "sent"}, None))

    def test_the_quartermaster_and_the_admiral_send_in_any_case(self):
        for pane in ("p2", "p3"):
            self.assertEqual(self.good(pane=pane).status, 0)
        self.assertEqual([card.requester for card in self.cards], ["bond@qm", "REAR@qm"])

    def test_a_coder_sends_only_while_its_captain_is_missing_or_hung(self):
        run = self.good(pane="p4")
        self.assertEqual((run.status, run.error["code"]), (2, "usage"))
        self.assertEqual(self.cards, [])
        for key, state in (("captain-missing:captain", "missing"), ("captain-missing:captain:3", "missing"),
                           ("no-idle:captain", "hung")):
            self.open = {key}
            self.cards.clear()
            self.tick(minutes=20)
            run = self.good(pane="p4")
            self.assertEqual(run.status, 0, run.out)
            self.assertIn(f"Captain: captain is {state}", self.cards[0].context)
            self.assertIn(f"Captain: captain is {state}", self.calls[-1][-1])

    def test_a_coder_in_an_unknown_workspace_has_no_captain_unless_the_fleet_has_one(self):
        self.open = {"captain-missing:captain"}
        self.assertEqual(self.good(pane="p5").status, 2)

    def test_the_only_captain_serves_a_coder_of_another_workspace(self):
        self.write_policy(POLICY.replace("  - name: second\n    worker_workspace_id: w2\n", ""))
        self.open = {"no-idle:captain"}
        self.assertEqual(self.good(pane="p5").status, 0)

    def test_a_caller_with_no_live_seat_is_refused(self):
        for pane in (None, "p9"):
            run = self.good(pane=pane)
            self.assertEqual((run.status, run.error["code"]), (2, "usage"))
            self.assertIn("not a live herdr seat", run.error["message"])
        self.assertEqual(self.cards, [])

    def test_identify_compares_names_without_case(self):
        policy = cli.Policy(({"name": "Captain"},), "Bond", None, {})
        self.assertEqual(cli.identify(policy, "CAPTAIN", None, set()).role, "captain")
        self.assertEqual(cli.identify(policy, "bond", None, set()).role, "quartermaster")
        with self.assertRaises(Exception):
            cli.identify(policy, "", None, set())


class ContentTests(NoteCase):
    """The content checks and the card."""

    def test_content_that_breaks_a_limit_writes_nothing(self):
        for argv in (["--level", "urgent", "--title", "t" * 61, "--body", "b"],
                     ["--level", "urgent", "--title", "t", "--body", "b" * 301],
                     ["--level", "urgent", "--title", "t", "--body", "b", "--link", "/nowhere"]):
            run = self.note(*argv)
            self.assertEqual((run.status, run.error["code"]), (2, "usage"))
        self.assertEqual((self.cards, self.calls), ([], []))

    def test_the_level_and_required_fields(self):
        self.assertEqual(self.note("--level", "loud", "--title", "t", "--body", "b").status, 10)
        self.assertEqual(self.note("--level", "fyi", "--title", "t").status, 10)

    def test_the_fleet_is_named_by_a_switch_or_the_environment(self):
        self.assertEqual(self.good("--fleet", "qm").status, 0)
        out = io.StringIO()
        process = self.process()
        process.environ = {key: value for key, value in process.environ.items() if key != "FLEET_MONITOR_FLEET"}
        status = cli.main(["note", "--level", "fyi", "--title", "t", "--body", "b"], out, io.StringIO(), process)
        self.assertEqual(status, 2)
        self.assertIn("name the fleet", out.getvalue())

    def test_a_policy_that_cannot_be_read_is_policy_invalid(self):
        self.write_policy("- a\n")
        self.assertEqual(self.good().error["code"], "policy_invalid")
        (self.dir / "config" / "agent-fleet" / "fleets" / "qm" / "policy.yaml").unlink()
        self.assertEqual(self.good().error["code"], "policy_invalid")

    def test_a_card_that_cannot_be_written_stops_before_the_notification(self):
        self.card_error = FleetError("card_failed", "no log", subject="k")
        run = self.good()
        self.assertEqual(run.status, 1)
        self.assertEqual((run.doc["result"]["cause"], run.doc["result"]["card_written"], run.doc["result"]["shown"]),
                         ("card_failed", False, False))
        self.assertEqual(self.calls, [])


class GateTests(NoteCase):
    """Levels, rate limits, quiet hours, and the notifier."""

    def test_a_second_fyi_in_the_hour_is_held_with_its_card_written(self):
        first = self.note("--level", "fyi", "--title", "one", "--body", "b")
        self.assertEqual(first.status, 0)
        self.tick(minutes=10)
        second = self.note("--level", "fyi", "--title", "two", "--body", "b")
        self.assertEqual(second.status, 1)
        result = second.doc["result"]
        self.assertEqual((result["outcome"], result["cause"], result["shown"], result["card_written"]),
                         ("skipped", "rate_limit", False, True))
        self.assertEqual(len(self.cards), 2)
        self.assertEqual(self.events[-1][1]["cause"], "rate_limit")
        self.assertEqual(self.state_body()["notes"]["held"][0]["cause"], "rate_limit")
        self.tick(hours=2)
        third = self.note("--level", "fyi", "--title", "three", "--body", "b")
        self.assertEqual(third.status, 0)
        self.assertIn("+1 more since 10:00; see the decision log", self.calls[-1][-1])

    def test_quiet_hours_hold_an_fyi_and_send_an_urgent(self):
        self.now = self.now.replace(hour=13, minute=30)
        held = self.note("--level", "fyi", "--title", "one", "--body", "b")
        self.assertEqual((held.status, held.doc["result"]["cause"]), (1, "quiet_hours"))
        self.assertEqual(self.good().status, 0)

    def test_a_dropped_fyi_reports_quiet_hours(self):
        self.write_policy(POLICY + "  notes:\n    fyi:\n      quiet_hours: drop\n")
        self.now = self.now.replace(hour=14)
        run = self.note("--level", "fyi", "--title", "one", "--body", "b")
        self.assertEqual((run.status, run.doc["result"]["cause"]), (1, "quiet_hours_dropped"))
        self.assertEqual(self.state_body()["notifications"][run.doc["result"]["key"]]["state"], "dropped")

    def test_desktop_off_and_a_missing_notifier_and_a_failing_one_are_not_shown(self):
        self.write_policy(POLICY.replace("desktop: on", "desktop: off"))
        run = self.good()
        self.assertEqual((run.status, run.doc["result"]["outcome"], run.doc["result"]["cause"]),
                         (1, "skipped", "desktop_off"))
        self.write_policy(POLICY)
        self.machine["commands"] = ()
        run = self.good()
        self.assertEqual((run.doc["result"]["outcome"], run.doc["result"]["cause"], run.doc["result"]["notifier"]),
                         ("failed", "notifier_missing", ["notifier_missing"]))
        self.machine["commands"], self.status = ("notify-send",), 4
        self.tick(minutes=20)
        run = self.good()
        self.assertEqual((run.doc["result"]["cause"], run.doc["result"]["notifier"]),
                         ("notifier_failing", ["notifier_failing"]))
        self.assertIn("exited 4", self.events[-1][2])

    def test_the_urgency_key_overrides_the_level(self):
        self.write_policy(POLICY + "  urgency: low\n")
        self.good()
        self.assertEqual(self.calls[0][2], "low")


class InputTests(NoteCase):
    """Piped input."""

    def test_piped_plain_text_is_the_body(self):
        run = self.note("--level", "fyi", "--title", "t", stdin="the body\n")
        self.assertEqual(run.status, 0, run.out)
        self.assertEqual(self.cards[0].context, "the body\n\nLevel: fyi")

    def test_a_piped_document_is_the_note(self):
        run = self.note(stdin="level: urgent\ntitle: T\nbody: |\n  line one\n  line two\n")
        self.assertEqual(run.status, 0, run.out)
        self.assertEqual(self.cards[0].question, "T")
        self.assertIn("line one\nline two", self.cards[0].context)

    def test_the_body_flag_wins_over_piped_text_and_a_path_is_a_document(self):
        self.tick(hours=1)
        run = self.note("--level", "fyi", "--title", "t", "--body", "flag", stdin="body: from document\n")
        self.assertEqual(run.status, 0, run.out)
        self.assertIn("flag", self.cards[0].context)
        self.assertEqual(self.note("--level", "fyi", "--title", "t", stdin="bogus: 1\n").status, 2)
        document = self.dir / "note.yaml"
        document.write_text("level: fyi\ntitle: T2\nbody: from file\n", encoding="utf-8")
        self.tick(minutes=65)
        run = self.note("--input", str(document))
        self.assertEqual(run.status, 0, run.out)
        self.assertEqual(self.cards[-1].question, "T2")

    def test_no_input_and_a_terminal_are_left_alone(self):
        self.assertEqual(self.good().status, 0)
        process = self.process()
        process.stdin = mock.Mock(isatty=lambda: True)
        self.assertEqual(cli.piped_body(process, ["note"]), ["note"])

    def test_a_list_or_a_nested_value_is_refused(self):
        for text in ("- a\n- b\n", "title: [a, b]\n", "title:\n  x: 1\n"):
            run = self.note("--level", "fyi", stdin=text)
            self.assertEqual((run.status, run.error["code"]), (2, "usage"), text)
        self.assertEqual(self.cards, [])


class EdgeTests(unittest.TestCase):
    """The real seams and the entry."""

    def test_the_default_seams_do_nothing_and_find_nothing(self):
        seams = cli.Seams()
        self.assertEqual((seams.workspace_of("p"), seams.open_keys("f")), (None, set()))
        self.assertFalse(seams.exists("/nonexistent-agent-fleet-test"))
        self.assertIs(cli.Process().seams.host, None)

    def test_thereal_host_reads_the_machine_without_running_anything(self):
        host = cli.real_host({"HOME": "/h"})
        self.assertIsInstance(host.osrelease, str)
        self.assertIsNone(host.which("agent-fleet-no-such-command"))
        self.assertFalse(host.socket_exists("/nonexistent-agent-fleet-socket"))
        with mock.patch.object(Path, "read_text", side_effect=OSError):
            self.assertEqual(cli.real_host({}).osrelease, "")

    def test_thelog_runner_joins_the_output(self):
        done = mock.Mock(returncode=3, stdout="out", stderr="err")
        with mock.patch.object(subprocess, "run", return_value=done):
            self.assertEqual(cli.log_run(["x"]), (3, "outerr"))

    def test_main_reads_the_real_arguments_and_the_script_runs(self):
        out = io.StringIO()
        with mock.patch.object(sys, "argv", ["fleet_notify.py", "--help"]), mock.patch.object(sys, "stdout", out), \
                mock.patch.object(sys, "stdin", io.StringIO()):
            self.assertEqual(cli.main(), 0)
            with self.assertRaises(SystemExit) as caught:
                runpy.run_path(str(SCRIPTS_TOOL / "fleet_notify.py"), run_name="__main__")
        self.assertEqual(caught.exception.code, 0)
        self.assertIn("note", out.getvalue())
        self.assertIn("main", runpy.run_path(str(SCRIPTS_TOOL / "fleet_notify.py")))
        self.assertIsNotNone(read_yaml)


if __name__ == "__main__":
    unittest.main()
