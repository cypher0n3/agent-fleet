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

from agent_fleet_lib import yaml_subset

from .support import LogCase, load

cli, queries, repair, store = load("cli"), load("queries"), load("repair"), load("store")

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

    def test_importing_the_script_runs_nothing(self):
        runpy.run_path(str(SCRIPT), run_name="not_main")

    def test_no_command_is_a_usage_error_with_a_remedy(self):
        run = self.run_log()
        self.assertEqual((run.status, run.error["code"]), (10, "input_unrecognized"))
        self.assertIn("init", run.error["candidates"])
        self.assertEqual(self.run_log("lisst").error["candidates"][0], "init")

    def test_an_unknown_switch_is_stripped_with_a_note_and_the_command_runs(self):
        self.init()
        run = self.ok("list", "--nope", "x")
        self.assertEqual([item["step"] for item in run.notes], ["unknown_key_stripped"])

    def test_help_is_a_document_for_the_tool_and_for_one_command(self):
        tool = self.ok("--help").doc
        self.assertIn("add", [item["command"] for item in tool["commands"]])
        self.assertNotIn("switches", tool["commands"][0])
        one = self.ok("add", "--help").doc
        self.assertEqual(one["command"], "add")
        switches = [item["switch"] for item in one["switches"]]
        self.assertIn("--supersedes", switches)
        self.assertNotIn("--kind", switches)
        shorts = [item.get("short") for item in self.ok("list", "--help").doc["switches"]]
        self.assertIn("-e", shorts)

    def test_card_letters_and_agent_names_are_never_close_matched(self):
        exact = {item.name for command in cli.CLI.commands for item in command.spec.fields if item.exact}
        self.assertEqual(exact, set(cli.EXACT))

    def test_help_exit_codes_is_the_shared_lookup(self):
        run = self.run_log("help", "exit-codes", path=False)
        self.assertTrue(yaml_subset.loads(run.out)["exit_codes"])
        run = self.run_log("help", "exit_codes", "10", path=False)
        self.assertEqual(yaml_subset.loads(run.out)["exit_codes"][0]["code"], 10)


class SparseExportTests(LogCase):
    """Answers with few fields, and cards that were closed after an answer."""

    def setUp(self):
        super().setUp()
        self.init()
        for number in range(3):
            self.ok("add", f"Q{number}?", "--type", "question", "--owner", "operator", "--context", "c",
                    "--session", "S")

    def test_a_note_only_answer_and_an_option_only_answer(self):
        home = self.install_agents()
        self.by = None
        self.ok("answer", "A", "--evidence", "yes", "--note", "just this", cwd=home)
        self.by = "operator@alpha"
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


class BatchTests(LogCase):
    """Several operations in one document (R-FLEET-151 to R-FLEET-156)."""

    def setUp(self):
        super().setUp()
        self.init()
        self.env["DECISION_LOG_FILE"] = str(self.path)

    def document(self, text):
        """Write an input document and return its path."""
        path = self.dir / "ops.yaml"
        path.write_text(text, encoding="utf-8")
        return str(path)

    def test_operations_run_in_order_and_each_is_reported(self):
        ops = self.document("""- add:
    question: One?
    type: question
    owner: operator
    context: c
- add:
    question: Two?
    type: question
    owner: operator
    context: c
""")
        run = self.run_log("--input", ops, path=False)
        self.assertEqual((run.status, [item["status"] for item in run.doc["operations"]]), (0, ["done", "done"]))
        self.assertEqual([card["question"] for card in self.body()["cards"]], ["One?", "Two?"])

    def test_the_first_failure_stops_the_rest_and_sets_the_exit(self):
        ops = self.document("""- add:
    question: One?
    type: question
    owner: operator
    context: c
- close:
    letter: Z
    reason: r
- add:
    question: Three?
    type: question
    owner: operator
    context: c
""")
        run = self.run_log("--input", ops, path=False)
        self.assertEqual(run.status, 10)
        self.assertEqual([item["status"] for item in run.doc["operations"]], ["done", "failed", "skipped"])
        self.assertEqual(run.doc["operations"][1]["code"], "card_unknown")
        self.assertEqual(len(self.body()["cards"]), 1)

    def test_a_file_on_the_command_line_applies_to_every_operation_of_a_document(self):
        other = self.dir / "other.yaml"
        self.ok("init", "--file", str(other), path=False)
        ops = self.document("- add:\n    question: One?\n    type: question\n    owner: operator\n    context: c\n"
                            "- add:\n    question: Two?\n    type: question\n    owner: operator\n    context: c\n")
        run = self.run_log("--input", ops, "--file", str(other), path=False)
        self.assertEqual(run.status, 0, run.out)
        self.assertEqual(len(yaml_subset.loads(other.read_text(encoding="utf-8"))["cards"]), 2)
        self.assertEqual(self.body()["cards"], [])

    def test_a_document_on_standard_input_and_a_failing_exit_code_of_a_done_operation(self):
        ops = ("- add:\n    question: One?\n    type: question\n    owner: operator\n    context: c\n"
               "- check:\n    letter: A\n")
        run = self.run_log(path=False, stdin=io.StringIO(ops))
        self.assertEqual((run.status, [item["status"] for item in run.doc["operations"]]), (0, ["done", "done"]))
        self.answer("A", "--operator")
        both = self.document("- check:\n    letter: A\n- check:\n    letter: A\n")
        self.assertEqual(self.run_log("--input", both, path=False).status, 10)


class NotesTests(LogCase):
    """Notes that reach the output, a named configuration, and the recording agent."""

    def test_a_repaired_switch_on_init_is_a_note(self):
        run = self.ok("init", "--Title", "T")
        self.assertEqual([item["step"] for item in run.notes], ["case_fold"])

    def test_a_named_configuration_that_does_not_exist_is_an_error(self):
        run = self.run_log("list", "--config", str(self.dir / "nope.yaml"), path=False)
        self.assertEqual(run.error["code"], "config_missing")

    def test_seconds_must_be_whole_numbers(self):
        self.init()
        self.decision()
        self.assertEqual(self.run_log("check", "A", "--interim-max-age", "soon").error["code"], "input_invalid")
        self.env["DECISION_LOG_INTERIM_MAX_AGE_SECONDS"] = "-5"
        self.assertEqual(self.run_log("check", "A").error["subject"], "DECISION_LOG_INTERIM_MAX_AGE_SECONDS")

    def test_the_recording_agent_is_the_caller_whose_home_holds_the_working_directory(self):
        home = self.install_agents()
        self.path = self.dir / "agents" / "_data" / "decisions.yaml"
        self.ok("init")
        self.decision()
        self.by = None
        run = self.run_log("answer", "A", "--evidence", "yes", "--note", "n", cwd=home, path=False)
        self.assertEqual(run.status, 0, run.out)
        card = self.card("A")
        self.assertEqual(card["answer"]["recorded_by"], {"agent": "ada@alpha", "pane": "w1:p1"})
        self.assertEqual(card["history"][-1]["actor"], {"name": "ada", "fleet": "alpha", "type": "coder",
                                                        "tui": "claude"})

    def test_a_change_with_no_caller_and_no_by_is_refused_naming_the_remedy(self):
        self.init()
        self.install_agents()
        self.by = None
        run = self.run_log("add", "Next?", "--option", "a", "--option", "b", "--recommend", "A", "--reason", "r")
        self.assertEqual((run.status, run.error["code"], run.error["switch"]), (10, "input_invalid", "--by"))
        self.assertEqual(run.error["remedies"][0]["command"], ["--by", "NAME@FLEET"])
        self.assertEqual(self.body()["cards"], [])

    def test_the_fleet_comes_from_the_flag_then_the_log_id_when_nothing_else_names_it(self):
        home = self.install_agents("")
        self.env.pop("FLEET_MONITOR_FLEET")
        self.path = self.dir / "agents" / "_data" / "decisions.yaml"
        self.ok("init", "--log-id", "beta")
        self.decision()
        self.decision("Two?")
        run = self.run_log("answer", "A", "--evidence", "yes", "--note", "n", cwd=home, path=False)
        self.assertEqual(run.status, 0, run.out)
        self.assertEqual(self.card("A")["answer"]["recorded_by"]["agent"], "ada@beta")
        run = self.run_log("answer", "B", "--evidence", "yes", "--note", "n", "--fleet", "gamma", cwd=home, path=False)
        self.assertEqual(run.status, 0, run.out)
        self.assertEqual(self.card("B")["answer"]["recorded_by"]["agent"], "ada@gamma")

    def test_by_is_an_identity_record_of_a_human_or_a_typed_agent_and_never_a_guess(self):
        self.install_agents()
        self.init()
        self.decision()
        self.decision("Two?")
        self.ok("interim", "A", "--option", "A", "--reason", "r", "--by", "operator")
        self.ok("interim", "B", "--option", "A", "--reason", "r", "--by", "coder")
        self.assertEqual(self.card("A")["interim"]["applied_by"], {"name": "operator", "fleet": "alpha",
                                                                   "type": "human"})
        self.assertEqual(self.card("B")["interim"]["applied_by"]["type"], "coder")
        refused = self.run_log("interim", "A", "--option", "A", "--reason", "r", "--by", "stranger")
        self.assertEqual((refused.status, refused.error["code"], refused.error["switch"]),
                         (10, "agent_type_unknown", "--by"))

    def test_a_broken_configuration_or_an_untyped_agent_is_refused_and_not_guessed(self):
        home = self.install_agents()
        self.init()
        self.decision()
        self.by = None
        config = self.dir / "agents" / "fleet-config.yaml"
        good = config.read_text(encoding="utf-8")
        config.write_text(good.replace("    type: coder\n  ada", "  ada").replace("    type: coder\n", ""),
                          encoding="utf-8")
        run = self.run_log("answer", "A", "--evidence", "yes", "--note", "n", cwd=home)
        self.assertEqual(run.error["code"], "agent_type_unknown")
        config.write_text("agents: [\n", encoding="utf-8")
        run = self.run_log("answer", "A", "--evidence", "yes", "--note", "n", cwd=home)
        self.assertNotEqual(run.status, 0)
        self.assertEqual(self.card("A")["status"], "open")

    def test_a_session_with_no_directory_has_no_agent(self):
        session = load("session").Session(self.path, self.env, lambda: self.now)
        self.assertIsNone(session.agent())
