"""Tests of the edges: the entry script, usage errors, sparse answers in the export, and odd stored shapes.

Cites R-OUT-001 and R-OUT-005 (one document, YAML, no JSON mode), R-FLEET-079 and OQ-05 (a usage error is a
retryable record naming the way out), R-FLEET-074 (export), R-FLEET-094 to R-FLEET-096 (repair passes odd shapes
through to the schema), R-PKG-004 (the entry script runs from its own location), OQ-13 (a superseded card keeps
its answer and is dated by its closing).
"""

import io
import runpy
import sys
from pathlib import Path
from unittest import mock

from .support import LogCase, load

queries, repair, store = load("queries"), load("repair"), load("store")

SCRIPT = Path(__file__).resolve().parents[2] / "skills" / "decision-log" / "scripts" / "decision_log.py"


class EntryTests(LogCase):
    """The tool script and the command line shell."""

    def test_the_script_runs_and_exits_with_the_status(self):
        out = io.StringIO()
        with mock.patch.object(sys, "argv", [str(SCRIPT), "--file", str(self.path), "init"]), \
                mock.patch.object(sys, "stdout", out), self.assertRaises(SystemExit) as caught:
            runpy.run_path(str(SCRIPT), run_name="__main__")
        self.assertEqual(caught.exception.code, 0)
        self.assertIn("created", out.getvalue())

    def test_the_bootstrap_adds_the_shared_scripts_to_the_search_path_once(self):
        shared = str(SCRIPT.parents[2] / "agent-fleet-lib" / "scripts")
        with mock.patch.object(sys, "path", [item for item in sys.path if item != shared]):
            runpy.run_path(str(SCRIPT), run_name="not_main")
            self.assertEqual(sys.path.count(shared), 1)
            runpy.run_path(str(SCRIPT), run_name="not_main")
            self.assertEqual(sys.path.count(shared), 1)

    def test_a_missing_shared_skill_exits_13_naming_the_skill(self):
        for tty in (False, True):
            out, err = io.StringIO(), io.StringIO()
            err.isatty = lambda tty=tty: tty
            with mock.patch("os.path.isfile", return_value=False), mock.patch.object(sys, "stdout", out), \
                    mock.patch.object(sys, "stderr", err), self.assertRaises(SystemExit) as caught:
                runpy.run_path(str(SCRIPT), run_name="not_main")
            self.assertEqual(caught.exception.code, 13)
            self.assertIn("code: skill_missing", out.getvalue())
            self.assertEqual(bool(err.getvalue()), tty)

    def test_no_command_is_a_usage_error_with_a_remedy(self):
        run = self.run_log()
        self.assertEqual((run.status, run.error["code"]), (2, "usage"))

    def test_an_unknown_switch_is_a_usage_error(self):
        self.assertEqual(self.run_log("list", "--nope").status, 2)


class SparseExportTests(LogCase):
    """Answers with few fields, and cards that were closed after an answer."""

    def setUp(self):
        super().setUp()
        self.init()
        for number in range(3):
            self.ok("add", f"Q{number}?", "--type", "question", "--owner", "operator", "--context", "c",
                    "--session", "S")

    def test_a_note_only_answer_and_an_option_only_answer(self):
        self.ok("answer", "A", "--evidence", "yes", "--note", "just this")
        self.ok("add", "Pick?", "--session", "S", "--option", "x", "--option", "y", "--recommend", "A", "--reason", "r")
        self.ok("answer", "D", "--evidence", "yes", "--option", "B")
        lines = self.run_log("export", "--session", "S").out.splitlines()
        self.assertIn("  - Note: just this", lines)
        self.assertEqual(lines.count("  - Ruling: 1"), 1)
        self.assertIn("  - Option: B", lines)

    def test_a_superseded_answered_card_keeps_its_answer_and_is_dated_by_the_closing(self):
        self.ok("answer", "A", "--evidence", "yes", "--note", "n", "--operator")
        self.tick(days=1)
        self.ok("add", "Again?", "--type", "question", "--owner", "operator", "--context", "c", "--supersedes", "A")
        card = self.ok("show", "A").doc["card"]
        self.assertEqual((card["status"], card["answer"]["note"]), ("superseded", "n"))
        self.assertEqual(queries.changed_at(self.card("A")), "2026-12-28T10:00:00-05:00")
        self.assertEqual([item["letter"] for item in self.ok("list", "--status", "superseded", "--since", "12h")
                          .doc["items"]], ["A"])

    def test_an_answer_without_a_ruling_is_listed_without_one(self):
        self.ok("answer", "A", "--evidence", "yes", "--note", "n")
        item = self.ok("list", "--status", "answered").doc["items"][0]
        self.assertNotIn("ruling", item)


class OddShapeTests(LogCase):
    """What repair leaves alone, and a log path that cannot be read."""

    def test_a_non_mapping_answer_and_history_entries_are_left_to_the_schema(self):
        card = {"letter": "A", "history": ["x"], "answer": {"evidence": "x", "at": "2026-12-27 10:00"},
                "status": "answered", "created": "2026-12-27T10:00:00-05:00"}
        body, found = repair.repair({"meta": {"id": "x"}, "cards": [card, {"letter": "B", "answer": "x"}]})
        self.assertEqual(body["cards"][0]["history"], ["x"])
        self.assertEqual(body["cards"][0]["answer"]["at"], "2026-12-27T10:00:00-05:00")
        self.assertTrue(found)

    def test_a_log_path_that_is_a_directory_is_an_error_without_the_create_remedy(self):
        folder = self.dir / "dir.yaml"
        folder.mkdir()
        run = self.run_log("list", "--file", str(folder), path=False)
        self.assertNotEqual(run.status, 0)
        self.assertNotIn("init", str(run.error.get("remedies")))
        self.assertTrue(store.derive_log_id)
