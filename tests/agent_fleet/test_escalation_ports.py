"""The no-idle ladder's real ports: decision-log cards and the board as evidence."""

import sys
import unittest
from pathlib import Path

from agent_fleet_lib import yaml_subset

from .event_support import load

escalation_ports = load("escalation_ports")
SCRIPT = Path("/skills/decision-log/scripts/decision_log.py")


class CardTests(unittest.TestCase):
    """The decision-log adapter."""

    def setUp(self):
        self.calls, self.answer = [], (0, "")
        self.cards = escalation_ports.DecisionCards(SCRIPT, {"DECISION_LOG_FILE": "/x", "PATH": "/bin"}, "demo",
                                                    {"captain": "/work"}, self.execute)

    def execute(self, argv, text, environ):
        """Record the call and answer."""
        self.calls.append((argv, text, environ))
        return self.answer

    def test_a_card_is_added_with_the_strict_flags_the_work_area_and_no_log_file_override(self):
        self.assertIsNone(self.cards.open("captain", "no-idle:captain", "Inspect captain."))
        argv, text, environ = self.calls[0]
        self.assertEqual(argv[:4], [sys.executable, str(SCRIPT), "add", "Inspect captain."])
        for flag, value in (("--key", "no-idle:captain"), ("--requester", "fleet-monitor@demo"),
                            ("--by", "fleet-monitor@demo"), ("--fleet", "demo"), ("--recommend", "A")):
            self.assertEqual(argv[argv.index(flag) + 1], value)
        self.assertEqual(argv.count("--option"), 2)
        self.assertIn("--strict", argv)
        self.assertIsNone(text)
        self.assertEqual(environ, {"PATH": "/bin", "AGENT_WORK_ROOT": "/work"})

    def test_a_new_card_shows_a_desktop_note_and_its_result_is_kept_until_asked_for(self):
        shown = []
        self.cards.show = lambda title, body: shown.append((title, body)) or ("sent", None, None)
        self.answer = (0, "created: true\n")
        self.cards.open("captain", "k1", "Inspect it?")
        self.answer = (0, "created: false\n")
        self.cards.open("captain", "k1", "Inspect it?")
        self.assertEqual(shown, [("demo: decision needed", "captain: Inspect it? (decision log card k1)")])
        self.assertEqual(self.cards.pushes(), [("k1", "sent", None, None)])
        self.assertEqual(self.cards.pushes(), [])

    def test_a_card_that_failed_to_open_shows_no_note(self):
        self.cards.show = lambda title, body: self.fail("no note for a card that did not open")
        self.answer = (10, "error:\n  code: file_missing\n")
        self.cards.open("captain", "k1", "q")
        self.assertEqual(self.cards.pushes(), [])

    def test_a_card_with_its_own_options_passes_them_and_no_default(self):
        self.cards.open("captain", "k", "q", ("Fix it", "Leave it"))
        argv = self.calls[0][0]
        options = [argv[index + 1] for index, part in enumerate(argv) if part == "--option"]
        self.assertEqual(options, ["Fix it", "Leave it"])
        self.assertNotIn("--default", argv)

    def test_a_card_is_closed_by_key_with_the_reason(self):
        self.assertIsNone(self.cards.close("captain", "no-idle:captain", "closed_by_outcome"))
        argv = self.calls[0][0]
        self.assertEqual(argv[2:6], ["close", "--key", "no-idle:captain", "--reason"])
        self.assertEqual(argv[6], "closed_by_outcome")

    def test_a_refusal_returns_its_text_or_the_exit_status(self):
        self.answer = (10, "error:\n  code: file_missing\n")
        self.assertEqual(self.cards.open("captain", "k", "q"), "error:\n  code: file_missing")
        self.answer = (3, "")
        self.assertEqual(self.cards.close("captain", "k", "r"), "decision_log.py exited 3")

    def test_a_captain_without_a_work_area_gets_no_call(self):
        self.assertIn("no work_area", self.cards.open("other", "k", "q"))
        self.assertEqual(self.calls, [])


class EvidenceTests(unittest.TestCase):
    """The board as evidence."""

    def setUp(self):
        self.calls, self.answer = [], (0, "")
        self.evidence = escalation_ports.TodosEvidence(Path("/todos.py"), Path("/b.yaml"), {}, self.execute)

    def execute(self, argv, text, environ):
        """Record the call and answer."""
        self.calls.append((argv, text, environ))
        return self.answer

    def listing(self, *items):
        """Answer with a list of tasks."""
        self.answer = (0, yaml_subset.dumps({"items": list(items)}))

    def test_the_level_is_below_with_no_capacity_and_the_capacitys_with_one(self):
        self.assertEqual(self.evidence.level("captain"), "below")
        levels = type("Levels", (), {"level": staticmethod(lambda captain: f"{captain}-level")})
        self.evidence = escalation_ports.TodosEvidence(Path("/todos.py"), Path("/b.yaml"), {}, self.execute, levels)
        self.assertEqual(self.evidence.level("captain"), "captain-level")

    def test_a_captain_with_its_own_board_has_the_digest_of_that_board(self):
        self.evidence = escalation_ports.TodosEvidence(Path("/todos.py"), Path("/b.yaml"), {}, self.execute,
                                                       boards={"other": Path("/o/b.yaml")})
        self.listing()
        self.evidence.digest("other")
        self.evidence.digest("captain")
        self.assertEqual([call[0][4] for call in self.calls], ["/o/b.yaml", "/b.yaml"])

    def test_the_digest_depends_on_ids_statuses_and_assignees_but_not_order_or_titles(self):
        self.listing({"id": "t1", "status": "pending", "assignee": "a", "title": "x"},
                     {"id": "t2", "status": "done", "assignee": None})
        first = self.evidence.digest("captain")
        self.listing({"id": "t2", "status": "done"}, {"id": "t1", "status": "pending", "assignee": "a", "title": "y"},
                     "junk")
        self.assertEqual(self.evidence.digest("captain"), first)
        self.listing({"id": "t1", "status": "done", "assignee": "a"}, {"id": "t2", "status": "done"})
        self.assertNotEqual(self.evidence.digest("captain"), first)
        self.assertEqual(self.calls[0][0][2:], ["list", "--file", "/b.yaml", "--all"])

    def test_a_board_that_cannot_be_read_has_no_digest(self):
        for answer in ((1, ""), (0, "x: [\n"), (0, "- a\n"), (0, "items: 3\n")):
            with self.subTest(answer=answer):
                self.answer = answer
                self.assertEqual(self.evidence.digest("captain"), "")

    def test_a_changed_digest_is_a_board_outcome_and_an_unreadable_board_is_none(self):
        self.listing({"id": "t1", "status": "pending"})
        same = self.evidence.digest("captain")
        self.assertIsNone(self.evidence.outcome("captain", {"digest": same}))
        self.assertEqual(self.evidence.outcome("captain", {"digest": "old"}), "board")
        self.assertIsNone(self.evidence.outcome("captain", {}))
        self.answer = (1, "")
        self.assertIsNone(self.evidence.outcome("captain", {"digest": "old"}))
