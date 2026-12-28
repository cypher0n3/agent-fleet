"""Tests of hand-edited board files, their repair and refusal, the field rules, and the command line itself.

Cites R-TODOS-003, R-TODOS-009 to R-TODOS-013, R-TODOS-080, R-TODOS-081, R-TODOS-087, R-FLEET-094 to R-FLEET-096,
R-STATE-006, R-STATE-041, R-STATE-042, R-STATE-043, R-STATE-056, R-COMPAT-002, OQ-05.
"""

import io
from datetime import datetime
import runpy
import sys
import unittest
from pathlib import Path
from unittest import mock

from agent_fleet_lib import identity, yaml_subset
from agent_fleet_lib.errors import FleetError
from task_management import cli, models, seams, store
from task_management.session import Session
from .todos_support import BoardCase

HEADER = ("schema: 1\nkind: agent-fleet-todo\nmeta:\n  created: 2026-12-27T09:00:00-05:00\n"
          "  updated: 2026-12-27T09:00:00-05:00\n")
TASK = """  - id: a
    title: A
    status: pending
    status_history:
      - status: pending
        at: 2026-12-27T09:00:00-05:00
        actor:
          name: operator
          fleet: local
          type: human
"""


class FileCase(BoardCase):
    """A board written by hand."""

    def write(self, text):
        """Write the file as given."""
        self.board.write_text(text, encoding="utf-8")

    def tasks(self, text):
        """Write a valid header and the given tasks."""
        self.write(HEADER + "todos:\n" + text)


class LoadTests(FileCase):
    """What is refused on load."""

    def test_an_old_file_is_refused_and_never_changed(self):
        self.write("todos:\n  - id: a\n    title: A\n")
        result = self.refused("list")
        self.assertEqual((result.error["code"], result.code), ("old_format", 11))
        self.assertEqual(self.board.read_text(encoding="utf-8"), "todos:\n  - id: a\n    title: A\n")

    def test_a_newer_file_and_bad_yaml_and_wrong_shapes(self):
        self.write("schema: 2\nkind: agent-fleet-todo\ntodos: []\n")
        self.assertEqual(self.refused("list").error["code"], "unsupported_file")
        self.write("schema: 1\nkind: agent-fleet-todo\ntodos: [1\n")
        self.assertEqual(self.refused("list").error["code"], "yaml_invalid")
        self.write("schema: 1\nkind: agent-fleet-todo\n")
        self.assertEqual(self.refused("list").error["code"], "field_missing")
        self.write("schema: 1\nkind: agent-fleet-todo\n- a\n")
        self.assertEqual(self.refused("list").error["code"], "yaml_invalid")
        self.write(HEADER + "todos:\n  - plain\n")
        self.assertEqual(self.refused("list").error["code"], "file_invalid")
        self.write(HEADER + "todos:\n" + TASK + "    subtasks:\n      - plain\n")
        self.assertEqual(self.refused("list").error["code"], "file_invalid")
        self.write(HEADER + "todos:\n" + TASK + "    subtasks: 5\n")
        self.assertEqual(self.refused("list").error["code"], "file_invalid")

    def test_unknown_fields_and_missing_ids_are_refused_not_guessed(self):
        self.tasks(TASK + "    mystery: 1\n")
        self.assertEqual(self.refused("list").error["code"], "file_invalid")
        self.tasks("  - title: no id\n    status: pending\n")
        self.assertEqual(self.refused("list").error["code"], "field_missing")
        self.tasks("  - id: a\n    status: pending\n")
        self.assertEqual(self.refused("list").error["code"], "field_missing")

    def test_duplicate_ids_and_field_rule_violations(self):
        self.tasks(TASK + TASK)
        self.assertEqual(self.refused("list").error["code"], "task_id_taken")
        self.tasks(TASK.replace("status: pending\n    status_history", "status: pending\n    blocked_reason: x\n"
                                "    status_history"))
        self.assertEqual(self.refused("list").error["code"], "field_conflict")
        self.tasks(TASK.replace("status: pending\n    status_history", "status: pending\n    claim:\n      by:\n"
                                "        name: a\n        fleet: b\n        type: human\n"
                                "      at: 2026-12-27T09:00:00-05:00\n    status_history"))
        self.assertEqual(self.refused("list").error["code"], "field_conflict")
        self.tasks(TASK.replace("title: A", "title: A\n    superseded_by: zz"))
        self.assertEqual(self.refused("list").error["code"], "field_conflict")
        self.tasks(TASK.replace("title: A", "title: A\n    depends_on:\n      - a"))
        self.assertEqual(self.refused("list").error["code"], "dependency_invalid")

    def test_dependency_loops_and_unknown_pointers(self):
        two = TASK.replace("id: a", "id: b").replace("title: A", "title: B\n    depends_on:\n      - a")
        self.tasks(TASK.replace("title: A", "title: A\n    depends_on:\n      - b") + two)
        self.assertEqual(self.refused("list").error["code"], "dependency_loop")
        self.tasks(TASK.replace("status: pending\n    status_history", "status: superseded\n    superseded_by: a\n"
                                "    status_history").replace("- status: pending", "- status: superseded"))
        self.assertEqual(self.refused("list").error["code"], "dependency_invalid")

    def test_an_unknown_status_is_refused_with_the_states(self):
        self.tasks(TASK.replace("status: pending\n    status_history", "status: weird\n    status_history"))
        error = self.refused("list").error
        self.assertEqual(error["code"], "file_invalid")
        self.assertIn("status", error["problems"][0]["path"])
        self.tasks(TASK.replace("- status: pending", "- status: weird"))
        self.assertEqual(self.refused("list").error["code"], "file_invalid")


class RepairTests(FileCase):
    """What is repaired, with a note and a copy of the original."""

    def test_drift_is_repaired_in_memory_for_a_reader_and_on_disk_for_a_writer(self):
        text = HEADER + ("todos:\n  - id: 7\n    name: Seven\n    state: Doing\n    labels:\n      - x\n"
                         "    created: 2026-12-01T10:00:00Z\n    depends_on:\n      - gone\n    spare: null\n"
                         "    files: []\n    PRIORITY: Low\n    status_history:\n      - status: Pending\n"
                         "        at: 2026-12-01T10:00:00Z\n        actor:\n          name: x\n          fleet: y\n"
                         "          type: human\n"
                         "      - status: Doing\n        at: 2026-12-02T10:00:00+00:00\n        actor:\n"
                         "          name: x\n          fleet: y\n          type: human\n"
                         "        recorded_at: 2026-12-02T10:00:00Z\n")
        self.write(text)
        shown = self.todos("list")
        self.assertEqual(shown.doc["items"][0]["id"], "7")
        codes = [note["code"] for note in shown.notes]
        self.assertEqual(set(codes), {"repaired", "dropped"})
        self.assertEqual(self.board.read_text(encoding="utf-8"), text)
        written = self.todos("update", "7", "--priority", "high")
        copy = [note for note in written.notes if note["code"] == "saved_original"]
        self.assertEqual(len(copy), 1)
        original = Path(copy[0]["file"])
        self.assertEqual(original.parent, self.root / "tmp" / "agent-tool-repair" / "todos")
        self.assertTrue(original.name.endswith("-todos.yaml"))
        self.assertEqual(original.stat().st_mode & 0o777, 0o600)
        self.assertEqual(original.read_text(encoding="utf-8"), text)
        task = self.task("7")
        self.assertEqual((task["title"], task["status"], task["tags"]), ("Seven", "in_progress", ["x"]))
        self.assertNotIn("depends_on", task)
        self.assertNotIn("files", task)
        self.assertTrue(task["created"].startswith("2026-12-01T"))
        self.assertNotIn("Z", task["created"])

    def test_comments_and_layout_of_a_hand_edited_board_survive_a_write(self):
        text = (HEADER.replace("meta:", "# the board of the team\nmeta:") + "todos:\n  # first, because it blocks\n"
                + TASK.replace("title: A", "title: A  # keep this") + "  - id: b\n    title: B\n"
                "    status: pending\n    status_history:\n      - status: pending\n"
                "        at: 2026-12-27T09:00:00-05:00\n        actor:\n          name: operator\n"
                "          fleet: local\n          type: human\n")
        self.write(text)
        self.todos("update", "b", "--priority", "high")
        self.todos("add", "C")
        after = self.board.read_text(encoding="utf-8")
        for kept in ("# the board of the team", "# first, because it blocks", "title: A  # keep this"):
            self.assertIn(kept, after)
        self.assertEqual([task["id"] for task in self.body()["todos"]], ["a", "b", "c"])

    def test_a_priority_alias_in_a_hand_edited_file_is_repaired(self):
        self.tasks(TASK.replace("title: A", "title: A\n    priority: Urgent"))
        result = self.todos("show", "a")
        self.assertEqual(result.doc["task"]["priority"], "critical")
        self.assertIn("alias_dictionary", [note.get("step") for note in result.notes])

    def test_a_missing_status_becomes_pending_and_a_missing_meta_is_made(self):
        self.write("schema: 1\nkind: agent-fleet-todo\ntodos:\n  - id: a\n    title: A\n")
        result = self.todos("show", "a")
        self.assertEqual(result.doc["task"]["status"], "pending")
        self.assertEqual(result.doc["task"]["status_history"][0]["status"], "pending")
        self.assertIn("defaulted", {note["code"] for note in result.notes})

    def test_a_dry_run_reports_would_repair_and_writes_no_copy(self):
        self.tasks(TASK.replace("title:", "name:"))
        before = self.board.read_text(encoding="utf-8")
        result = self.todos("update", "a", "--priority", "high", "--dry-run")
        codes = {note["code"] for note in result.notes}
        self.assertIn("would_repair", codes)
        self.assertFalse(codes & {"repaired", "saved_original"})
        self.assertEqual(self.board.read_text(encoding="utf-8"), before)
        self.assertFalse((self.root / "tmp").exists())
        self.assertIn("repaired", {note["code"] for note in self.todos("update", "a", "--priority", "high").notes})

    def test_a_second_copy_in_the_same_second_gets_a_number(self):
        self.board.write_text("text", encoding="utf-8")
        session = Session(self.board, environment=self.environment, clock=lambda: datetime(2026, 12, 27, 15, 4, 5))
        for _ in range(3):
            store.keep_original(session, self.board)
        names = sorted(path.name for path in (self.root / "tmp" / "agent-tool-repair" / "todos").iterdir())
        self.assertEqual([name.split("-", 1)[1] if "T" in name else name for name in names][0][-10:], "todos.yaml")
        self.assertEqual([name[-2:] for name in names if name[-2] == "-"], ["-1", "-2"])

    def test_a_status_edited_by_hand_degrades_the_board_and_keeps_the_other_tasks_editable(self):
        other = TASK.replace("id: a", "id: b").replace("title: A", "title: B")
        self.tasks(TASK.replace("status: pending\n    status_history", "status: done\n    status_history") + other)
        shown = self.todos("show", "a")
        conflict = [note for note in shown.notes if note["code"] == "field_conflict"]
        self.assertEqual([note["subject"] for note in conflict], ["a"])
        self.assertEqual(len(self.todos("list", "--all").doc["items"]), 1)
        for argv in (("update", "a", "--priority", "high"), ("remove", "a"), ("move", "a", "--root"),
                     ("move", "b", "--parent", "a"), ("add", "C", "--parent", "a")):
            error = self.refused(*argv).error
            self.assertEqual((error["code"], error["retryable"], error["subject"]), ("field_conflict", True, "a"))
            self.assertIn("'pending'", error["remedies"][0]["label"])
        self.todos("update", "b", "--priority", "high")
        self.assertEqual(self.task("b")["priority"], "high")

    def test_a_subtask_of_a_conflicted_task_is_guarded_and_so_is_clean(self):
        sub = TASK.replace("id: a", "id: s").replace("title: A", "title: S")
        parent = TASK.replace("status: pending\n    status_history", "status: done\n    status_history")
        self.tasks(parent + "    subtasks:\n" + "".join("  " + line + "\n" for line in sub.splitlines()))
        self.assertEqual(self.refused("update", "s", "--priority", "low").error["subject"], "a")

    def test_clean_refuses_to_remove_a_conflicted_task(self):
        self.tasks(TASK.replace("status: pending\n    status_history", "status: done\n    status_history"))
        self.assertEqual(self.refused("clean").error["code"], "field_conflict")

    def test_a_task_with_no_history_is_a_conflict_and_the_file_keeps_it_as_written(self):
        self.tasks(TASK + "  - id: b\n    title: B\n    status: done\n")
        error = self.refused("update", "b", "--priority", "low").error
        self.assertEqual(error["code"], "field_conflict")
        self.assertIn("status_history", error["remedies"][0]["label"])
        written = self.todos("update", "a", "--priority", "high")
        self.assertEqual([note["code"] for note in written.notes], ["field_conflict"])
        text = self.board.read_text(encoding="utf-8")
        self.assertIn("  - id: b\n    title: B\n    status: done\n", text)
        self.assertNotIn("[]", text)
        self.assertEqual(self.refused("update", "b", "--priority", "low").error["code"], "field_conflict")
        self.todos("update", "a", "--priority", "low", "--dry-run")
        self.assertEqual(self.board.read_text(encoding="utf-8").count("status_history"), 1)

    def test_odd_shapes_are_left_to_the_schema_check(self):
        self.tasks(TASK.replace("status_history:", "status_history_x:") + "    status_history: 5\n")
        self.assertEqual(self.refused("list").error["code"], "file_invalid")
        self.tasks(TASK + "    claim: 5\n")
        self.assertEqual(self.refused("list").error["code"], "file_invalid")
        self.tasks(TASK.replace("      - status: pending", "      - plain\n      - status: pending"))
        self.assertEqual(self.refused("list").error["code"], "file_invalid")
        self.tasks("  - id: a\n    title: A\n    status_history: []\n")
        self.assertEqual(self.todos("list").doc["items"][0]["id"], "a")

    def test_an_impossible_time_is_refused(self):
        self.tasks(TASK.replace("created", "x") + "    created: someday\n")
        self.assertEqual(self.refused("list").error["code"], "time_invalid")


class ModelTests(unittest.TestCase):
    """Functions that the commands do not reach in every branch."""

    def test_open_means_pending_in_progress_blocked_or_in_review(self):
        self.assertEqual([models.is_open({"status": status}) for status in models.TASK.states],
                         [True, True, True, True, False, False, False, False])
        self.assertFalse(models.is_open({}))

    def test_rename_repoints_status_pointers(self):
        todos = [{"id": "a", "superseded_by": "b", "depends_on": ["b"]}, {"id": "b", "duplicate_of": "b"},
                 {"id": "c", "depends_on": ["x"]}]
        models.rename(todos, "b", "z")
        self.assertEqual((todos[0]["superseded_by"], todos[0]["depends_on"], todos[1]["id"], todos[1]["duplicate_of"]),
                         ("z", ["z"], "z", "z"))
        self.assertEqual(todos[2]["depends_on"], ["x"])

    def test_a_history_that_does_not_end_at_the_status_is_refused(self):
        task = {"id": "a", "title": "A", "status": "done", "status_history": [{"status": "pending", "at": "t"}]}
        with self.assertRaises(FleetError) as caught:
            models.check_tree([task])
        self.assertEqual(caught.exception.code, "field_conflict")
        task["status_history"] = []
        with self.assertRaises(FleetError):
            models.check_tree([task])

    def test_completed_at_is_none_until_done(self):
        self.assertIsNone(models.completed_at({"status_history": [{"status": "pending", "at": "t"}]}))
        done = {"status_history": [{"status": "done", "at": "1"}, {"status": "pending", "at": "2"},
                                   {"status": "done", "at": "3"}]}
        self.assertEqual(models.completed_at(done), "3")


class CommandLineTests(BoardCase):
    """The parser, the entry script, and notes."""

    def test_bad_input_is_a_retryable_refusal_that_lists_what_was_tried(self):
        result = self.run_todos("bogus")
        self.assertEqual((result.code, result.error["code"]), (10, "input_unrecognized"))
        self.assertTrue(result.error["retryable"])
        self.init()
        self.assertEqual(self.run_todos("add", "--file", str(self.board)).code, 10)
        refused = self.run_todos("add", "T", "--nope", "x", "--file", str(self.board))
        self.assertEqual((refused.code, refused.error["code"]), (2, "unknown_switch"))
        stripped = self.run_todos("list", "--nope", "x", "--file", str(self.board))
        self.assertEqual((stripped.code, stripped.notes[0]["step"]), (0, "unknown_key_stripped"))
        for command in ("init", "meta"):
            self.assertEqual(self.run_todos(command, "--nope", "x", "--file", str(self.board)).code, 2)

    def test_no_command_prints_the_commands(self):
        result = self.run_todos()
        self.assertEqual(result.code, 0)
        self.assertIn("add", [item["command"] for item in result.doc["commands"]])
        detail = self.run_todos("add", "--help")
        self.assertEqual(detail.doc["command"], "add")
        self.assertIn("title", detail.doc["positionals"])

    def test_the_values_of_a_repeatable_switch_may_follow_it(self):
        self.init()
        self.todos("add", "T", "--tags", "x", "y", "--priority", "low")
        self.assertEqual(self.task("t")["tags"], ["x", "y"])
        self.assertEqual(cli.spread_values(["--tags", "x"]), ["--tags", "x"])

    def test_keys_are_read_after_a_synonym_and_before_the_command(self):
        self.init()
        before = self.run_todos("--file", str(self.board), "add", "Early")
        self.assertEqual(before.code, 0)
        self.assertEqual(self.todos("list", "--status", "Pending").notes[0]["step"], "case_fold")

    def test_the_caller_must_be_an_address(self):
        self.init()
        self.assertEqual(self.refused("start", "x", "--as", "nobody").error["code"], "identity_invalid")

    def test_a_terminal_gets_an_error_line_too(self):
        out, err = io.StringIO(), io.StringIO()
        err.isatty = lambda: True
        code = cli.main(["list", "--file", str(self.board)], out, err, {}, self.root / "skills")
        self.assertEqual(code, 10)
        self.assertTrue(err.getvalue().startswith("Error:"))

    def test_the_entry_script_runs_main(self):
        script = Path(__file__).resolve().parents[1] / "skills" / "task-management" / "scripts" / "todos.py"
        out = io.StringIO()
        with mock.patch.object(sys, "argv", ["todos.py", "init", "--file", str(self.board)]), \
                mock.patch.object(sys, "stdout", out), self.assertRaises(SystemExit) as stop:
            runpy.run_path(str(script), run_name="__main__")
        self.assertEqual(stop.exception.code, 0)
        self.assertEqual(yaml_subset.loads(out.getvalue())["result"]["outcome"], "created")

    def test_the_default_clock_and_environment_are_used_without_hooks(self):
        out = io.StringIO()
        with mock.patch.object(sys, "argv", ["todos.py", "init", "--file", str(self.board)]), \
                mock.patch.object(sys, "stdout", out):
            self.assertEqual(cli.main(), 0)

    def test_the_entry_script_finds_the_shared_skill_by_its_own_location_or_reports_it_missing(self):
        script = Path(__file__).resolve().parents[1] / "skills" / "task-management" / "scripts" / "todos.py"
        runpy.run_path(str(script), run_name="not_main")
        without = [entry for entry in sys.path if "agent-fleet-lib" not in entry]
        with mock.patch.object(sys, "path", without):
            runpy.run_path(str(script), run_name="not_main")
            self.assertTrue(any("agent-fleet-lib" in entry for entry in sys.path))
        out = io.StringIO()
        with mock.patch.object(sys, "stdout", out), mock.patch.object(Path, "is_file", return_value=False), \
                self.assertRaises(SystemExit) as stop:
            runpy.run_path(str(script), run_name="not_main")
        self.assertEqual(stop.exception.code, 13)
        self.assertEqual(yaml_subset.loads(out.getvalue())["error"]["code"], "skill_missing")

    def test_a_document_of_commands_runs_in_order_and_stops_at_the_first_failure(self):
        self.init()
        document = self.root / "ops.yaml"
        board = str(self.board)
        document.write_text(f"- add:\n    title: One\n    file: {board}\n    tags:\n      - x\n"
                            f"- add:\n    title: One\n    parent: nope\n    file: {board}\n"
                            f"- add:\n    title: Three\n    file: {board}\n", encoding="utf-8")
        result = self.run_todos("--input", str(document))
        self.assertEqual(result.code, 10)
        self.assertEqual([entry["status"] for entry in result.doc["operations"]], ["done", "failed", "skipped"])
        self.assertEqual(self.task("one")["tags"], ["x"])
        document.write_text(f"- add:\n    title: Two\n    file: {board}\n", encoding="utf-8")
        self.assertEqual(self.run_todos("--input", str(document)).code, 0)
        self.assertEqual(self.task("two")["title"], "Two")

    def test_the_caller_is_the_agent_of_the_working_folder(self):
        home = self.root / "agents" / "coder"
        home.mkdir(parents=True)
        (self.root / "agents" / "fleet-config.yaml").write_text(
            "schema: 1\nkind: agent-fleet-config\nfleet: demo\nagents:\n  coder:\n    purpose: build\n"
            "    tui: claude\n    type: coder\n", encoding="utf-8")
        environment = {"AGENT_WORK_ROOT": str(self.root), "XDG_CONFIG_HOME": str(self.root / "none")}
        types = identity.agent_types(identity.definitions_source(self.root / "agent_sources"))
        notes = []

        def who(given, env=None, cwd=home):
            return seams.caller_record(given, env or environment, cwd, lambda: types, notes)

        self.assertEqual(who(None), {"name": "coder", "fleet": "demo", "type": "coder", "tui": "claude"})
        self.assertEqual(who("Coder@Demo"), {"name": "coder", "fleet": "demo", "type": "coder", "tui": "claude"})
        with self.assertRaises(FleetError) as unknown:
            who("Reviewer@Demo")
        self.assertEqual((unknown.exception.code, unknown.exception.candidates), ("agent_type_unknown", ["coder"]))
        self.assertTrue(unknown.exception.retryable)
        self.assertEqual(who("Operator@Demo"), {"name": "operator", "fleet": "demo", "type": "human"})
        self.assertIsNone(who(None, cwd=self.root / "agents"))
        self.assertIsNone(who(None, {"XDG_CONFIG_HOME": str(self.root / "none")}, self.root / "elsewhere"))
        with self.assertRaises(FleetError):
            who("a@b", {"XDG_CONFIG_HOME": str(self.root / "none")}, self.root / "elsewhere")
        with self.assertRaises(FleetError):
            seams.caller_record(None, environment, home, lambda: frozenset({"human"}), notes)
        missing = {**environment, "AGENT_FLEET_CONFIG": str(self.root / "missing")}
        with self.assertRaises(FleetError):
            who(None, missing)
        with self.assertRaises(FleetError):
            seams.lane_of(who(None), missing, home)
        self.assertIsNone(seams.lane_of(who(None), environment, home))
        self.assertIsNone(seams.lane_of(who(None), {"XDG_CONFIG_HOME": str(self.root / "none")}, Path("/nowhere")))
