"""Tests of the task commands through the command line: init, add, update, start, done, remove, move, clean, meta.

Cites R-TODOS-001 to R-TODOS-008, R-TODOS-015 to R-TODOS-030, R-TODOS-033 to R-TODOS-035, R-TODOS-036 to R-TODOS-056,
R-TODOS-073 to R-TODOS-075, R-STATE-009, R-STATE-010, R-STATE-041, R-STATE-054 to R-STATE-056, R-FLEET-091.
"""

from .todos_support import BoardCase


class InitTests(BoardCase):
    """Creating a board."""

    def test_init_creates_an_empty_file_and_refuses_to_overwrite(self):
        result = self.init()
        self.assertEqual(result.doc["result"]["outcome"], "created")
        body = self.body()
        self.assertEqual((body["schema"], body["kind"], body["todos"]), (1, "agent-fleet-todo", []))
        self.assertEqual(body["meta"]["title"], "Board")
        self.assertEqual(self.refused("init").error["code"], "file_exists")

    def test_init_has_no_dry_run_and_writes_nothing_when_it_is_refused_for_one(self):
        result = self.run_todos("init", "--dry-run", "--file", str(self.board))
        self.assertEqual((result.code, result.error["code"]), (2, "unknown_switch"))
        self.assertFalse(self.board.exists())
        self.assertEqual(self.run_todos("meta", "--dry-run", "--file", str(self.board)).code, 2)

    def test_a_missing_board_is_an_error_and_nothing_is_created(self):
        result = self.refused("list")
        self.assertEqual(result.error["code"], "file_missing")
        self.assertFalse(self.board.exists())

    def test_the_board_comes_from_the_environment(self):
        result = self.run_todos("init", stdin_environment={"TODOS_FILE": str(self.board)})
        self.assertEqual(result.code, 0)
        self.assertTrue(self.board.exists())


class AddTests(BoardCase):
    """Adding tasks."""

    def prepare(self):
        """Start from a board."""
        self.init()

    def test_ids_are_generated_and_unique_and_custom_ids_must_be_free(self):
        self.assertEqual(self.todos("add", "Write the tests!").doc["result"]["id"], "write-the-tests")
        self.assertEqual(self.todos("add", "Write the tests!", "--id", "other").doc["result"]["id"], "other")
        self.assertEqual(self.todos("add", "x" * 40, "--status", "done").doc["result"]["id"], "x" * 30)
        self.assertEqual(self.todos("add", "!!!").doc["result"]["id"], "task")
        self.assertEqual(self.refused("add", "again", "--id", "other").error["code"], "task_id_taken")
        self.assertEqual(self.refused("add", "  ").error["code"], "field_invalid")

    def test_a_generated_id_that_is_taken_gets_a_number(self):
        self.todos("add", "Same", "--status", "done")
        self.assertEqual(self.todos("add", "Same").doc["result"]["id"], "same-1")

    def test_a_retried_add_returns_the_existing_open_task(self):
        self.todos("add", "Once")
        result = self.todos("add", " Once ")
        self.assertEqual(result.doc["result"]["outcome"], "unchanged")
        self.assertEqual(result.notes[0]["code"], "returned_existing")
        self.assertEqual(len(self.body()["todos"]), 1)

    def test_a_retried_add_matches_only_the_same_place_and_open_tasks(self):
        self.todos("add", "Parent")
        self.todos("add", "Twin", "--parent", "parent")
        self.assertEqual(self.todos("add", "Twin").doc["result"]["outcome"], "created")
        self.assertEqual(self.todos("add", "Twin", "--parent", "parent").doc["result"]["outcome"], "unchanged")

    def test_subtasks_need_an_existing_parent(self):
        self.todos("add", "Top")
        self.todos("add", "Child", "--parent", "top")
        self.todos("add", "Grand", "--parent", "child")
        self.assertEqual(self.task("grand")["title"], "Grand")
        self.assertEqual(self.refused("add", "Lost", "--parent", "nope").error["code"], "task_not_found")

    def test_status_priority_and_dry_run(self):
        result = self.todos("add", "Dry", "--priority", "urgent", "--dry-run")
        self.assertTrue(result.doc["dry_run"])
        self.assertEqual(result.doc["result"]["outcome"], "would_create")
        self.assertEqual(self.body()["todos"], [])
        self.todos("add", "Real", "--status", "blocked", "--blocked-reason", "waiting", "--priority", "low")
        task = self.task("real")
        self.assertEqual((task["status"], task["blocked_reason"], task["priority"]), ("blocked", "waiting", "low"))
        self.assertEqual([entry["status"] for entry in task["status_history"]], ["pending", "blocked"])

    def test_a_backdated_add_is_marked_and_a_retry_matches_only_the_same_time(self):
        first = self.todos("add", "Old", "--at", "2026-12-01T10:00:00-05:00")
        task = self.task("old")
        self.assertTrue(task["historical"])
        self.assertEqual(task["created"], "2026-12-01T10:00:00-05:00")
        self.assertIn("recorded_at", task)
        again = self.todos("add", "Old", "--at", "2026-12-01T10:00:00-05:00")
        self.assertEqual(again.doc["result"]["outcome"], "unchanged")
        other = self.todos("add", "Old", "--at", "2026-12-02")
        self.assertEqual(other.doc["result"]["outcome"], "created")
        self.assertEqual(first.doc["result"]["id"], "old")
        self.assertEqual(self.refused("add", "Future", "--at", "2099-01-01").error["code"], "time_invalid")
        self.assertEqual(self.refused("add", "Bad", "--at", "yesterday").error["code"], "time_invalid")

    def test_text_fields_lists_and_flags(self):
        self.todos("add", "Full", "--description", "a\\nb", "--due", "2026-12-31", "--tags", "x", "y", "x",
                   "--repos", "r", "--acceptance-criteria", "c1", "c2", "--lands-together")
        task = self.task("full")
        self.assertEqual(task["description"], "a\nb")
        self.assertEqual((task["tags"], task["repos"], task["lands_together"]), (["x", "y"], ["r"], True))
        self.assertEqual(task["acceptance_criteria"], ["c1", "c2"])
        self.assertEqual(self.refused("add", "Late", "--due", "2026-02-30").error["code"], "field_invalid")
        self.assertEqual(self.refused("add", "Late", "--due", "tomorrow").error["code"], "field_invalid")
        self.assertEqual(self.refused("add", "Dep", "--depends-on", "missing").error["code"], "dependency_invalid")
        self.assertEqual(self.refused("add", "Prio", "--priority", "huge").error["code"], "input_unrecognized")

    def test_dependencies_and_loops(self):
        self.todos("add", "A")
        self.todos("add", "B", "--depends-on", "a")
        self.assertEqual(self.refused("update", "a", "--add-depends-on", "b").error["code"], "dependency_loop")
        self.assertEqual(self.refused("update", "a", "--add-depends-on", "a").error["code"], "dependency_invalid")
        self.assertEqual(self.refused("update", "a", "--add-depends-on", "zzz").error["code"], "dependency_invalid")


class UpdateTests(BoardCase):
    """Updating fields and status."""

    def prepare(self):
        """Start from a board."""
        self.init()
        self.todos("add", "Task one", "--tags", "t1")
        self.todos("add", "Task two")

    def test_no_change_is_unchanged_and_writes_nothing(self):
        before = self.board.read_text(encoding="utf-8")
        result = self.todos("update", "task-one")
        self.assertEqual((result.doc["result"]["outcome"], result.doc["result"]["changes"]), ("unchanged", []))
        self.assertEqual(self.board.read_text(encoding="utf-8"), before)

    def test_unknown_task_and_dry_run(self):
        self.assertEqual(self.refused("update", "nope", "--priority", "low").error["code"], "task_not_found")
        result = self.todos("update", "task-one", "--priority", "low", "--dry-run")
        self.assertEqual((result.doc["dry_run"], result.doc["result"]["outcome"]), (True, "would_update"))
        self.assertNotIn("priority", self.task("task-one"))
        self.todos("update", "task-one", "--priority", "low")
        same = self.todos("update", "task-one", "--priority", "low", "--dry-run")
        self.assertEqual(same.doc["result"]["outcome"], "unchanged")

    def test_text_priority_and_clearing(self):
        self.todos("update", "task-one", "--title", " New ", "--description", "d", "--due", "2026-12-31",
                   "--priority", "high", "--created", "2026-12-01T10:00:00Z")
        task = self.task("task-one")
        self.assertEqual((task["title"], task["description"], task["priority"]), ("New", "d", "high"))
        self.assertTrue(task["created"].startswith("2026-12-01T"))
        self.todos("update", "task-one", "--description", "", "--due", "", "--clear-priority")
        task = self.task("task-one")
        self.assertFalse({"description", "due", "priority"} & set(task))
        self.assertEqual(self.refused("update", "task-one", "--title", " ").error["code"], "field_invalid")
        self.todos("update", "task-one", "--created", "2026-12-01T10:00:00-05:00")
        self.assertEqual(self.task("task-one")["created"], "2026-12-01T10:00:00-05:00")

    def test_lists_apply_clear_remove_then_add(self):
        self.todos("update", "task-one", "--add-tags", "a", "b", "--remove-tags", "t1")
        self.assertEqual(self.task("task-one")["tags"], ["a", "b"])
        self.todos("update", "task-one", "--clear-tags", "--add-tags", "z")
        self.assertEqual(self.task("task-one")["tags"], ["z"])
        self.todos("update", "task-one", "--clear-tags")
        self.assertNotIn("tags", self.task("task-one"))
        self.todos("update", "task-one", "--lands-together")
        self.todos("update", "task-one", "--no-lands-together")
        self.assertNotIn("lands_together", self.task("task-one"))

    def test_rename_updates_dependencies_and_needs_a_free_id(self):
        self.todos("update", "task-two", "--add-depends-on", "task-one")
        self.todos("update", "task-one", "--new-id", "renamed")
        self.assertEqual(self.task("task-two")["depends_on"], ["renamed"])
        self.assertEqual(self.refused("update", "renamed", "--new-id", "task-two").error["code"], "task_id_taken")
        self.assertEqual(self.refused("update", "renamed", "--new-id", " ").error["code"], "field_invalid")
        self.todos("update", "renamed", "--new-id", "renamed")

    def test_status_changes_follow_the_machine_and_each_adds_history(self):
        self.todos("update", "task-one", "--status", "in_progress")
        self.todos("update", "task-one", "--status", "in_review")
        self.todos("update", "task-one", "--status", "done")
        task = self.task("task-one")
        self.assertEqual([entry["status"] for entry in task["status_history"]],
                         ["pending", "in_progress", "in_review", "done"])
        self.assertNotIn("completed", task)
        shown = self.todos("show", "task-one").doc["task"]
        self.assertEqual(shown["completed_at"], task["status_history"][-1]["at"])
        result = self.refused("update", "task-one", "--status", "pending")
        self.assertEqual(result.error["code"], "transition_refused")
        self.assertEqual(result.error["guarded"], ["pending"])
        self.assertIn("--reopen", result.error["remedies"][0]["label"])
        self.todos("update", "task-one", "--status", "pending", "--reopen")
        self.assertTrue(self.task("task-one")["status_history"][-1]["reopen"])
        self.assertEqual(self.refused("update", "task-two", "--status", "in_review").error["code"],
                         "transition_refused")

    def test_blocked_needs_a_reason_and_the_reason_goes_when_unblocked(self):
        self.assertEqual(self.refused("update", "task-one", "--status", "blocked").error["code"], "field_missing")
        self.todos("update", "task-one", "--blocked-reason", "waiting")
        self.assertEqual(self.task("task-one")["status"], "blocked")
        self.todos("update", "task-one", "--blocked-reason", "still waiting")
        self.assertEqual(self.task("task-one")["blocked_reason"], "still waiting")
        self.assertEqual(self.refused("update", "task-one", "--blocked-reason", "").error["code"], "field_missing")
        self.assertEqual(self.refused("update", "task-one", "--status", "done").error["code"], "transition_refused")
        self.todos("update", "task-one", "--status", "pending")
        self.assertNotIn("blocked_reason", self.task("task-one"))

    def test_conflicting_status_fields_are_refused(self):
        self.assertEqual(self.refused("update", "task-one", "--status", "done", "--blocked-reason", "x").error["code"],
                         "field_conflict")
        self.assertEqual(self.refused("update", "task-one", "--blocked-reason", "x", "--reason", "y").error["code"],
                         "field_conflict")

    def test_final_statuses_need_their_fields(self):
        self.todos("update", "task-one", "--status", "cancelled", "--reason", "not needed")
        self.assertEqual(self.task("task-one")["reason"], "not needed")
        self.todos("update", "task-two", "--superseded-by", "task-one")
        self.assertEqual(self.task("task-two")["status"], "superseded")
        self.todos("update", "task-two", "--status", "pending", "--reopen")
        self.assertNotIn("superseded_by", self.task("task-two"))
        self.assertEqual(self.refused("update", "task-two", "--duplicate-of", "task-two").error["code"],
                         "dependency_invalid")
        self.todos("update", "task-two", "--duplicate-of", "task-one")
        self.assertEqual(self.task("task-two")["status"], "duplicate")
        self.assertEqual(self.refused("update", "task-two", "--status", "cancelled").error["code"],
                         "transition_refused")
        self.todos("update", "task-two", "--status", "pending", "--reopen")
        self.assertEqual(self.refused("update", "task-two", "--status", "cancelled").error["code"], "field_missing")

    def test_a_backdated_change_is_marked_and_cannot_run_backwards(self):
        self.clock.moment = self.clock.moment.replace(day=28)
        self.todos("start", "task-one", "--at", "2026-12-27T10:00:00-05:00")
        entry = self.task("task-one")["status_history"][-1]
        self.assertTrue(entry["historical"])
        self.assertIn("recorded_at", entry)
        self.assertEqual(self.refused("done", "task-one", "--at", "2026-12-27T09:00:00-05:00").error["code"],
                         "time_invalid")
        self.assertEqual(self.refused("done", "task-one", "--at", "2099-01-01").error["code"], "time_invalid")
        self.assertEqual(self.refused("update", "task-one", "--status", "in_progress", "--at",
                                      "2026-12-27T11:00:00-05:00").error["code"], "field_invalid")

    def test_done_start_and_the_unchanged_cases(self):
        self.todos("done", "task-one")
        self.assertEqual(self.todos("done", "task-one").doc["result"]["outcome"], "unchanged")
        self.assertEqual(self.refused("start", "task-one").error["code"], "transition_refused")
        self.todos("start", "task-two")
        self.assertEqual(self.todos("start", "task-two").notes[0]["code"], "claim_skipped_no_fleet")

    def test_assignees(self):
        self.todos("update", "task-one", "--assignee", "pat", "--assignee-type", "human")
        self.assertEqual(self.task("task-one")["assignee"], {"name": "pat", "type": "human"})
        self.assertEqual(self.refused("update", "task-one", "--requires-human-review").error["code"],
                         "field_conflict")
        self.assertEqual(self.refused("update", "task-one", "--assignee", "x@f", "--assignee-type", "human")
                         .error["code"], "field_conflict")
        self.todos("update", "task-one", "--assignee", "bob@demo", "--assignee-type", "coder",
                   "--requires-human-review")
        self.assertEqual(self.task("task-one")["assignee"],
                         {"name": "bob", "fleet": "demo", "type": "coder", "requires_human_review": True})
        self.todos("update", "task-one", "--no-requires-human-review")
        self.assertNotIn("requires_human_review", self.task("task-one")["assignee"])
        self.todos("update", "task-one", "--assignee-type", "reviewer")
        self.assertEqual(self.task("task-one")["assignee"]["type"], "reviewer")
        self.todos("update", "task-one", "--clear-assignee")
        self.assertNotIn("assignee", self.task("task-one"))
        self.todos("update", "task-one", "--assignee", "bob", "--assignee-type", "coder", "--as", "cap@demo")
        self.todos("update", "task-one", "--assignee", "group", "--assignee-type", "lane", "--as", "cap@demo")
        self.assertEqual(self.refused("update", "task-one", "--requires-human-review").error["code"],
                         "field_conflict")

    def test_assignee_errors(self):
        self.assertEqual(self.refused("update", "task-one", "--assignee-type", "coder").error["code"], "field_missing")
        self.assertEqual(self.refused("update", "task-one", "--assignee", "bob").error["code"], "field_missing")
        self.assertEqual(self.refused("update", "task-one", "--assignee", "bob", "--assignee-type", "wizard",
                                      "--as", "cap@demo").error["code"], "agent_type_unknown")
        self.assertEqual(self.run_todos("update", "task-one", "--assignee", "bob", "--assignee-type", "coder",
                                        "--file", str(self.board)).code, 2)

    def test_file_entries(self):
        self.todos("update", "task-one", "--add-file", "a/b.py:update", "c.py:CREATE")
        self.assertEqual(self.task("task-one")["files"], [{"path": "a/b.py", "op": "update"},
                                                          {"path": "c.py", "op": "create"}])
        self.todos("update", "task-one", "--file-op", "c.py=read", "--file-reason", "c.py=why",
                   "--file-renamed-to", "c.py=d.py")
        self.assertEqual(self.task("task-one")["files"][1], {"path": "c.py", "op": "read", "renamed_to": "d.py",
                                                             "reason": "why"})
        self.todos("update", "task-one", "--file-reason", "c.py=", "--remove-file", "a/b.py")
        self.assertEqual(self.task("task-one")["files"], [{"path": "c.py", "op": "read", "renamed_to": "d.py"}])
        self.todos("update", "task-one", "--clear-files")
        self.assertNotIn("files", self.task("task-one"))
        for argv in (("--add-file", "nocolon"), ("--add-file", "p:bogus"), ("--file-op", "nopair"),
                     ("--file-op", "zzz=read"), ("--add-file", "p:read", "p:read")):
            self.assertEqual(self.refused("update", "task-one", *argv).error["code"], "field_invalid", argv)


class ClaimTests(BoardCase):
    """Claims in a fleet."""

    def prepare(self):
        """Start from a board."""
        self.init()
        self.todos("add", "Work")

    def test_a_claim_is_kept_for_the_same_claimant_and_refused_for_another(self):
        self.todos("start", "work", "--as", "a@demo")
        self.assertEqual(self.task("work")["claim"]["by"],
                         {"name": "a", "fleet": "demo", "type": "coder", "tui": "claude"})
        first = self.task("work")["claim"]["at"]
        self.todos("start", "work", "--as", "a@demo")
        self.assertEqual(self.task("work")["claim"]["at"], first)
        result = self.refused("start", "work", "--as", "b@demo")
        self.assertEqual((result.error["code"], result.error["claimant"]), ("claim_held", "a@demo"))
        self.todos("update", "work", "--status", "pending")
        self.assertNotIn("claim", self.task("work"))
        self.todos("start", "work", "--as", "b@demo")
        self.todos("update", "work", "--status", "in_review")
        self.assertNotIn("claim", self.task("work"))

    def test_only_the_assigned_agent_may_start(self):
        self.todos("update", "work", "--assignee", "a", "--assignee-type", "coder", "--as", "cap@demo")
        self.assertEqual(self.refused("start", "work", "--as", "b@demo").error["code"], "not_assignee")
        self.todos("start", "work", "--as", "a@demo")
        self.todos("update", "work", "--status", "pending")

    def test_only_a_peer_of_the_assigned_lane_may_start_a_lane_task(self):
        self.fleet_config(["b", "c", "cap"], {"b": "g"})
        self.todos("update", "work", "--assignee", "g", "--assignee-type", "lane", "--as", "cap@demo")
        self.assertEqual(self.refused("start", "work", "--as", "c@demo").error["code"], "not_assignee")
        self.assertEqual(self.refused("start", "work", "--as", "stranger@demo").error["code"], "agent_type_unknown")
        self.assertEqual(self.refused("start", "work", "--as", "b@other").error["code"], "not_assignee")
        self.todos("start", "work", "--as", "b@demo")
        self.assertEqual(self.task("work")["claim"]["by"],
                         {"name": "b", "fleet": "demo", "type": "coder", "tui": "claude"})


class RemoveMoveCleanTests(BoardCase):
    """Remove, move, clean, and meta."""

    def prepare(self):
        """Start from a board."""
        self.init()
        self.todos("add", "A")
        self.todos("add", "B", "--parent", "a")
        self.todos("add", "C", "--depends-on", "b")
        self.todos("add", "D")

    def test_remove_needs_recursive_and_prunes_dependencies(self):
        self.assertEqual(self.refused("remove", "a").error["code"], "subtasks_present")
        result = self.todos("remove", "a", "--recursive")
        self.assertEqual([item["id"] for item in result.doc["removed"]], ["a", "b"])
        self.assertEqual(result.doc["pruned_dependencies"], [{"task": "c", "removed": ["b"]}])
        self.assertEqual(result.doc["remaining"], 2)
        self.assertNotIn("depends_on", self.task("c"))
        self.assertEqual(self.refused("remove", "a").error["code"], "task_not_found")
        self.assertEqual(self.todos("remove", "d", "--dry-run").doc["result"]["outcome"], "would_remove")
        self.assertIsNotNone(self.task("d"))

    def test_removing_the_last_subtask_removes_the_empty_list(self):
        self.todos("remove", "b")
        self.assertNotIn("subtasks", self.task("a"))

    def test_move(self):
        self.todos("move", "d", "--parent", "a")
        self.assertEqual(self.task("a")["subtasks"][-1]["id"], "d")
        self.assertEqual(self.todos("move", "d", "--parent", "a").doc["result"]["outcome"], "unchanged")
        self.todos("move", "d", "--root")
        self.assertEqual(self.todos("move", "d", "--root").doc["result"]["outcome"], "unchanged")
        self.todos("move", "b", "--root")
        self.assertNotIn("subtasks", self.task("a"))
        self.assertEqual(self.refused("move", "d").error["code"], "move_invalid")
        self.assertEqual(self.refused("move", "d", "--root", "--parent", "a").error["code"], "move_invalid")
        self.todos("move", "b", "--parent", "a")
        self.assertEqual(self.refused("move", "a", "--parent", "b").error["code"], "move_invalid")
        self.assertEqual(self.refused("move", "a", "--parent", "a").error["code"], "move_invalid")
        self.assertEqual(self.refused("move", "a", "--parent", "zzz").error["code"], "task_not_found")

    def test_clean_removes_done_tasks_and_keeps_a_done_parent_with_subtasks(self):
        self.assertEqual(self.todos("clean").doc["result"]["outcome"], "unchanged")
        self.todos("done", "b")
        self.todos("done", "a")
        self.todos("done", "d")
        dry = self.todos("clean", "--dry-run")
        self.assertEqual([item["id"] for item in dry.doc["removed"]], ["b", "a", "d"])
        self.assertIsNotNone(self.task("d"))
        result = self.todos("clean")
        self.assertEqual(result.doc["pruned_dependencies"], [{"task": "c", "removed": ["b"]}])
        self.assertEqual([item["id"] for item in self.body()["todos"]], ["c"])

    def test_a_done_parent_with_an_open_subtask_stays(self):
        self.todos("done", "a")
        self.todos("clean")
        self.assertEqual(self.task("a")["subtasks"][0]["id"], "b")

    def test_meta(self):
        self.assertEqual(self.todos("meta").doc["meta"]["title"], "Board")
        self.assertEqual(self.todos("meta", "--show", "--title", "x").doc["meta"]["title"], "Board")
        result = self.todos("meta", "--title", "Renamed", "--created", "2026-12-01T10:00:00Z")
        self.assertEqual(result.doc["result"]["outcome"], "updated")
        self.assertEqual(result.notes[0]["code"], "normalized")
        self.assertEqual(self.todos("meta", "--title", "Renamed").doc["result"]["outcome"], "unchanged")
        self.todos("meta", "--title", "")
        self.assertNotIn("title", self.body()["meta"])
        self.assertEqual(self.refused("meta", "--created", "").error["code"], "validation_failed")
        self.assertEqual(self.refused("meta", "--created", "junk").error["code"], "time_invalid")
