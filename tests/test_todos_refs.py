"""Tests of refs, settings, `config`, `list`, `show`, and `refs`.

Cites R-TODOS-058 to R-TODOS-070, R-TODOS-088 to R-TODOS-109, R-OUT-004, R-OUT-005.
"""

from pathlib import Path

from task_management import queries

from .todos_support import BoardCase


class RefTests(BoardCase):
    """Giving, editing, inheriting, and showing refs."""

    def prepare(self):
        """Start from a board."""
        self.init()
        self.todos("add", "Epic", "--ref", "epic:E1", "issue@github:o/r#1")
        self.todos("add", "Story", "--parent", "epic", "--ref", "chapter:3")

    def test_short_and_mapping_forms_are_stored(self):
        self.todos("update", "story", "--add-ref", '{"kind": "pr", "id": "9", "url": "https://x/9"}')
        self.assertEqual(self.task("story")["refs"][-1], {"type": "pr", "id": "9", "url": "https://x/9"})
        self.assertEqual(self.task("epic")["refs"][1], {"type": "issue", "tracker": "github", "id": "o/r#1"})

    def test_bad_refs_are_refused(self):
        for text in ("nocolon", ":x", "issue:", '{"kind": "pr"}', '{"kind": "pr", "id": "1", "x": "y"}',
                     '{"kind": "pr", "id": 1}', '{"kind": "pr", "type": "pr", "id": "1"}', "{broken"):
            self.assertEqual(self.refused("update", "story", "--add-ref", text).error["code"], "ref_invalid", text)

    def test_old_names_are_read_with_a_note(self):
        shown = self.todos("update", "story", "--add-ref", '{"kind": "pr", "id": "7"}')
        self.assertIn("kind", [note.get("from") for note in shown.notes])
        old = self.todos("config", "--ref-kind", "oldname")
        self.assertEqual(old.doc["result"]["outcome"], "updated")
        self.assertEqual(self.body()["config"]["ref_types"], ["oldname"])
        text = self.board.read_text(encoding="utf-8")
        text = text.replace("ref_types:", "ref_kinds:").replace("- type: ", "- kind: ")
        self.board.write_text(text, encoding="utf-8")
        steps = [note.get("step") for note in self.todos("list").notes]
        self.assertIn("key_synonym", steps)

    def test_kinds_are_read_by_case_and_unknown_ones_name_where_to_add_them(self):
        result = self.todos("update", "story", "--add-ref", "Plot_Thread:p1")
        self.assertEqual(self.task("story")["refs"][-1]["type"], "plot-thread")
        self.assertEqual(result.notes[0]["code"], "repaired")
        error = self.refused("update", "story", "--add-ref", "chaptr:3").error
        self.assertEqual(error["code"], "ref_invalid")
        self.assertIn("chapter", error["candidates"])
        self.assertEqual(self.refused("update", "story", "--add-ref", "zzzzqq:3").error["code"], "ref_invalid")
        self.todos("config", "--ref-type", "saga")
        self.todos("update", "story", "--add-ref", "saga:1")

    def test_trackers_are_checked_and_inferred(self):
        self.assertEqual(self.refused("update", "story", "--add-ref", "issue@nowhere:1").error["code"], "ref_invalid")
        self.todos("update", "story", "--add-ref", "issue@GitHub:o/r#2")
        self.assertEqual(self.task("story")["refs"][-1]["tracker"], "github")
        self.todos("update", "story", "--add-ref", "issue:o/r#3")
        self.assertNotIn("tracker", self.task("story")["refs"][-1])
        self.todos("config", "--tracker", "work", "--type", "github")
        result = self.todos("update", "story", "--add-ref", "issue:o/r#4")
        self.assertEqual(self.task("story")["refs"][-1]["tracker"], "work")
        self.assertEqual(result.notes[0]["code"], "defaulted")
        self.todos("config", "--tracker", "other-forge", "--type", "gitlab")
        self.assertEqual(self.refused("update", "story", "--add-ref", "issue:o/r#5").error["code"], "ref_ambiguous")
        self.todos("config", "--tracker", "tickets", "--type", "jira")
        self.todos("update", "story", "--add-ref", "issue:AB-12")
        self.assertEqual(self.task("story")["refs"][-1]["tracker"], "tickets")
        self.todos("update", "story", "--add-ref", "issue:plain")
        self.assertNotIn("tracker", self.task("story")["refs"][-1])

    def test_remove_and_clear(self):
        self.assertEqual(self.refused("update", "story", "--remove-ref", "epic:E1").error["code"], "ref_invalid")
        self.assertEqual(self.refused("update", "story", "--remove-ref", "epic:E1").error["holder"], "epic")
        self.assertIsNone(self.refused("update", "story", "--remove-ref", "epic:Z").error["holder"])
        self.todos("update", "epic", "--remove-ref", "issue:o/r#1")
        self.assertEqual(len(self.task("epic")["refs"]), 1)
        self.todos("update", "epic", "--add-ref", "epic:E1")
        self.assertEqual(len(self.task("epic")["refs"]), 1)
        self.todos("update", "epic", "--clear-refs")
        self.assertNotIn("refs", self.task("epic"))

    def test_a_ref_a_subtask_repeats_is_shown_once(self):
        self.todos("add", "Twin", "--parent", "epic", "--ref", "epic:E1")
        refs = self.todos("show", "twin").doc["task"]["refs"]
        self.assertEqual([ref.get("inherited_from") for ref in refs], [None, "epic"])

    def test_show_prints_links_and_inherited_refs(self):
        self.todos("config", "--tracker", "gh", "--type", "github", "--url", "https://h/{repo}/{number}/{id}")
        self.todos("update", "epic", "--add-ref", "issue@gh:o/r#7", "issue@jira:K-1", "issue:plain")
        shown = self.todos("show", "story").doc["task"]
        refs = shown["refs"]
        self.assertEqual(refs[0], {"type": "chapter", "id": "3"})
        self.assertEqual(refs[1]["inherited_from"], "epic")
        epic = self.todos("show", "epic").doc["task"]
        github = next(ref for ref in epic["refs"] if ref["id"] == "o/r#1")
        self.assertEqual(github["link"], "https://github.com/o/r/issues/1")
        self.assertEqual(next(ref for ref in epic["refs"] if ref["id"] == "o/r#7")["link"], "https://h/o/r/7/o/r#7")
        self.assertNotIn("link", next(ref for ref in epic["refs"] if ref["id"] == "K-1"))
        self.assertNotIn("inherited_from", epic["subtasks"][0]["refs"][0])
        self.todos("update", "epic", "--add-ref", '{"kind": "pr", "id": "5", "url": "https://u/5"}')
        pr = next(ref for ref in self.todos("show", "epic").doc["task"]["refs"] if ref["type"] == "pr")
        self.assertEqual(pr["link"], "https://u/5")
        self.todos("update", "epic", "--add-ref", "issue@gh:no-slash-id")
        bad = next(ref for ref in self.todos("show", "epic").doc["task"]["refs"] if ref["id"] == "no-slash-id")
        self.assertNotIn("link", bad)


class QueryTests(BoardCase):
    """List, show, and the refs command."""

    def prepare(self):
        """Start from a board."""
        self.init()
        self.todos("add", "Alpha", "--priority", "high", "--tags", "pool", "--repos", "r1", "--ref", "epic:E1",
                   "--assignee", "pat", "--assignee-type", "human", "--description", "needle here")
        self.todos("add", "Beta", "--ref", "epic:E2", "--blocked-reason", "waiting",
                   "--assignee", "bob@demo", "--assignee-type", "coder")
        self.todos("add", "Gamma", "--parent", "alpha", "--status", "done")
        self.todos("add", "Delta", "--priority", "critical", "--status", "done")
        self.todos("add", "Child of done", "--parent", "delta", "--ref", "issue:5")
        self.todos("update", "alpha", "--created", "2026-01-01T00:00:00Z")

    def ids(self, *argv):
        """Return the ids that `list` prints."""
        return [row["id"] for row in self.todos("list", *argv).doc["items"]]

    def test_default_lists_open_tasks_sorted_and_hides_the_subtasks_of_closed_parents(self):
        self.assertEqual(self.ids(), ["alpha", "beta"])
        result = self.todos("list").doc
        self.assertEqual(result["items"][0]["assignee"], "pat")
        self.assertEqual(result["items"][1]["assignee"], "bob@demo")
        self.assertEqual(result["items"][1]["blocked_reason"], "waiting")
        self.assertEqual(result["summary"], {"count": 2, "text": "2 tasks listed"})

    def test_status_filter_includes_closed_tasks_and_their_subtasks(self):
        self.assertEqual(self.ids("--status", "done"), ["delta", "gamma"])
        self.assertEqual(self.ids("--status", "DONE"), ["delta", "gamma"])
        self.assertEqual(self.todos("list", "--status", "pending").doc["items"][-1]["parent"], "delta")

    def test_filters_combine(self):
        self.assertEqual(self.ids("human"), ["alpha"])
        self.assertEqual(self.ids("agent"), ["beta"])
        self.assertEqual(self.ids("unassigned"), [])
        self.assertEqual(self.ids("--priority", "high"), ["alpha"])
        self.assertEqual(self.ids("--tag", "pool"), ["alpha"])
        self.assertEqual(self.ids("--repo", "r1", "--tag", "pool"), ["alpha"])
        self.assertEqual(self.ids("--repo", "nope"), [])
        self.assertEqual(self.todos("list", "--repo", "nope").doc["summary"]["text"], "no tasks match")

    def test_ref_filters_and_search(self):
        self.assertEqual(self.ids("--ref", "epic"), ["alpha", "beta"])
        self.assertEqual(self.ids("--ref", "epic:E1"), ["alpha"])
        self.assertEqual(self.ids("--ref", "epic:E*"), ["alpha", "beta"])
        self.assertEqual(self.ids("--ref", "epic:E1", "--ref", "epic:E2"), [])
        self.assertEqual(self.ids("--ref", "epic:E1", "--ref", "epic:E2", "--any"), ["alpha", "beta"])
        self.assertEqual(self.ids("--ref", "epic@github"), [])
        self.assertEqual(self.ids("--search", "needle"), ["alpha"])
        self.assertEqual(self.ids("--search", "E2"), ["beta"])
        self.assertEqual(self.ids("-e", "BETA", "-s"), [])
        self.assertNotEqual(self.ids("-e", "BETA", "-i"), [])
        self.assertEqual(self.ids("--ref", "Epic:e1"), [])

    def test_ready_keeps_pending_tasks_whose_dependencies_are_all_done(self):
        self.todos("add", "Base", "--id", "base", "--status", "done")
        self.todos("add", "Dropped", "--id", "dropped", "--status", "cancelled", "--reason", "no")
        self.todos("add", "Open dep", "--id", "open-dep")
        self.todos("add", "Free", "--id", "free")
        self.todos("add", "Ok", "--id", "ok", "--depends-on", "base")
        self.todos("add", "Mixed", "--id", "mixed", "--depends-on", "base", "--depends-on", "open-dep")
        self.todos("add", "On cancelled", "--id", "on-cancelled", "--depends-on", "dropped")
        self.todos("add", "Sub", "--id", "sub", "--parent", "mixed", "--depends-on", "base")
        ready = self.ids("--ready")
        self.assertEqual(sorted(ready), ["alpha", "free", "ok", "open-dep", "sub"])
        self.assertNotIn("beta", ready)
        self.assertEqual(self.todos("list", "--ready").doc["filters"], {"ready": True})
        self.assertNotIn("ready", self.todos("list").doc["filters"])

    def test_a_dependency_that_names_no_task_is_not_done(self):
        """The loader drops such a dependency from a file, so this checks the rule on the loaded form."""
        pending = {"status": "pending", "depends_on": ["ghost"]}
        self.assertFalse(queries.is_ready(pending, {"base": "done"}))
        self.assertTrue(queries.is_ready({**pending, "depends_on": ["base"]}, {"base": "done"}))

    def test_list_rows_show_depends_on_when_set(self):
        self.todos("add", "Base", "--id", "base")
        self.todos("add", "Next", "--id", "next", "--depends-on", "base")
        rows = {row["id"]: row for row in self.todos("list").doc["items"]}
        self.assertEqual(rows["next"]["depends_on"], ["base"])
        self.assertNotIn("depends_on", rows["base"])

    def test_the_list_is_capped_unless_all_is_given(self):
        for number in range(25):
            self.todos("add", f"Bulk {number:02d}")
        capped = self.todos("list").doc
        self.assertEqual(len(capped["items"]), 20)
        self.assertEqual(capped["truncated"]["total"], 27)
        self.assertEqual(len(self.todos("list", "--all").doc["items"]), 27)

    def test_show_prints_subtasks_and_derived_fields(self):
        shown = self.todos("show", "alpha").doc["task"]
        self.assertEqual(shown["subtasks"][0]["completed_at"], shown["subtasks"][0]["status_history"][-1]["at"])
        self.assertEqual(self.refused("show", "nope").error["code"], "task_not_found")

    def test_refs_listing_and_rollup(self):
        listing = self.todos("refs").doc
        self.assertEqual(listing["refs"][0], {"ref": "epic:E1", "open": 1, "done": 1})
        self.assertEqual(listing["summary"]["text"], "3 refs in use")
        rollup = self.todos("refs", "epic:E*").doc
        self.assertEqual((rollup["tasks"], rollup["done"], rollup["open"]), (3, 1, 2))
        self.assertEqual([row["id"] for row in rollup["items"]], ["alpha", "gamma", "beta"])
        self.assertEqual(rollup["items"][1]["from"], "alpha")
        exact = self.todos("refs", "epic:E1", "--all").doc
        self.assertNotIn("link", exact)
        self.todos("update", "alpha", "--add-ref", "issue@github:o/r#1")
        self.assertEqual(self.todos("refs", "issue@github:o/r#1").doc["link"], "https://github.com/o/r/issues/1")
        self.assertEqual(self.todos("refs", "issue@github").doc["tasks"], 2)
        self.assertEqual(self.todos("refs", "book").doc["summary"]["text"], "book has 0 tasks, 0 done")
        for number in range(25):
            self.todos("add", f"R {number:02d}", "--ref", f"issue:n{number:02d}")
        self.assertEqual(len(self.todos("refs").doc["refs"]), 20)
        self.assertEqual(len(self.todos("refs", "--all").doc["refs"]), 29)

    def test_an_empty_board_has_no_refs(self):
        self.board.unlink()
        self.init()
        self.assertEqual(self.todos("refs").doc["summary"]["text"], "no refs in use")


class ConfigTests(BoardCase):
    """The `config` command and the user's settings file."""

    def prepare(self):
        """Start from a board."""
        self.init()
        self.user = self.root / "config" / "agent-fleet" / "todos-config.yaml"

    def test_show_lists_each_kind_and_tracker_with_its_layer(self):
        self.todos("config", "--ref-type", "boardkind")
        self.todos("config", "--user", "--ref-type", "userkind", "--tracker", "mine", "--type", "other")
        shown = self.todos("config").doc
        self.assertEqual(shown["ref_types"]["board"], ["boardkind"])
        self.assertEqual(shown["ref_types"]["user"], ["userkind"])
        self.assertIn("epic", shown["ref_types"]["built_in"])
        self.assertEqual(shown["trackers"]["mine"], {"type": "other", "from": "user"})
        self.assertEqual(shown["trackers"]["github"]["from"], "built-in")
        self.assertEqual(shown["user_file"], str(self.user))

    def test_board_changes(self):
        result = self.todos("config", "--ref-type", "Saga", "saga", "--tracker", "T1", "--type", "jira", "--url", "u")
        self.assertEqual(result.doc["result"]["outcome"], "updated")
        self.assertEqual(self.body()["config"]["trackers"], {"t1": {"type": "jira", "url": "u"}})
        self.assertEqual(self.todos("config", "--ref-type", "saga").doc["result"]["outcome"], "unchanged")
        self.todos("config", "--remove-ref-type", "saga", "--remove-tracker", "t1")
        self.assertNotIn("config", self.body())
        self.assertEqual(self.run_todos("config", "--ref-type", "saga", "--dry-run").code, 2)
        self.assertNotIn("config", self.body())

    def test_config_errors(self):
        self.assertEqual(self.refused("config", "--ref-type", "Bad Name").error["code"], "field_invalid")
        self.assertEqual(self.refused("config", "--remove-ref-type", "epic").error["code"], "settings_invalid")
        self.assertIn("built-in", self.refused("config", "--remove-ref-type", "epic").error["message"])
        self.assertNotIn("built-in", self.refused("config", "--remove-ref-type", "zzz").error["message"])
        self.assertEqual(self.refused("config", "--remove-tracker", "zzz").error["code"], "settings_invalid")
        self.assertEqual(self.refused("config", "--tracker", "x").error["code"], "usage")
        self.assertEqual(self.refused("config", "--type", "jira").error["code"], "usage")
        self.assertEqual(self.refused("config", "--tracker", "x", "--type", "weird").error["code"],
                         "input_unrecognized")

    def test_user_file_changes_and_there_is_no_dry_run(self):
        self.assertEqual(self.run_todos("config", "--user", "--ref-type", "k", "--dry-run").code, 2)
        self.assertFalse(self.user.exists())
        self.todos("config", "--user", "--ref-type", "k")
        self.assertTrue(self.user.exists())
        self.assertEqual(self.user.read_text(encoding="utf-8").splitlines()[:2],
                         ["schema: 1", "kind: agent-fleet-todo-settings"])
        self.assertEqual(self.todos("config", "--user", "--ref-type", "k").doc["result"]["outcome"], "unchanged")
        self.todos("config", "--user", "--remove-ref-type", "k")

    def test_an_old_key_in_the_user_file_is_read_and_a_change_rewrites_it_with_a_copy(self):
        self.user.parent.mkdir(parents=True)
        original = "schema: 1\nkind: agent-fleet-todo-settings\nref_kinds:\n  - saga\n"
        self.user.write_text(original, encoding="utf-8")
        shown = self.todos("config")
        self.assertEqual(shown.doc["ref_types"]["user"], ["saga"])
        self.assertEqual([note["step"] for note in shown.notes], ["key_synonym"])
        self.assertEqual(self.user.read_text(encoding="utf-8"), original)
        written = self.todos("config", "--user", "--ref-type", "k")
        self.assertEqual([note["code"] for note in written.notes], ["repaired", "saved_original"])
        self.assertEqual(Path(written.notes[1]["file"]).read_text(encoding="utf-8"), original)
        stored = self.user.read_text(encoding="utf-8")
        self.assertIn("ref_types:", stored)
        self.assertNotIn("ref_kinds", stored)
        self.assertEqual(self.todos("config", "--user", "--ref-type", "k").notes, [])

    def test_both_the_old_and_the_new_key_in_the_user_file_are_an_ambiguity(self):
        self.user.parent.mkdir(parents=True)
        self.user.write_text("schema: 1\nkind: agent-fleet-todo-settings\nref_kinds:\n  - saga\nref_types:\n  - epos\n",
                             encoding="utf-8")
        self.assertIn("source_ignored", [note["code"] for note in self.todos("config").notes])
        error = self.refused("config", "--user", "--ref-type", "k").error
        self.assertEqual(error["code"], "settings_invalid")
        self.assertIn("fix or remove", error["remedies"][0]["label"])
        self.assertTrue(self.refused("config", "--remove-ref-type", "zzz").error["remedies"])
        self.assertTrue(self.refused("config", "--remove-tracker", "zzz").error["remedies"])

    def test_a_user_file_without_its_header_is_ignored_with_a_note(self):
        self.user.parent.mkdir(parents=True)
        self.user.write_text("ref_types:\n  - plain\n", encoding="utf-8")
        shown = self.todos("config")
        self.assertEqual(shown.doc["ref_types"]["user"], [])
        self.assertEqual(shown.notes[0]["code"], "source_ignored")

    def test_an_invalid_user_file_is_ignored_with_a_note_and_never_overwritten(self):
        self.user.parent.mkdir(parents=True)
        self.user.write_text("ref_types: 3\n", encoding="utf-8")
        shown = self.todos("config")
        self.assertEqual(shown.notes[0]["code"], "source_ignored")
        self.assertEqual(set(shown.notes[0]), {"code", "file"})
        self.assertEqual(self.refused("config", "--user", "--ref-type", "k").error["code"], "settings_invalid")
        self.user.write_text("a: [1\n", encoding="utf-8")
        self.assertEqual(self.todos("config").notes[0]["code"], "source_ignored")
        self.user.write_bytes(b"\xff\xfe")
        self.assertEqual(self.todos("config").notes[0]["code"], "source_ignored")
        self.user.write_text("- a\n", encoding="utf-8")
        self.assertEqual(self.todos("config").notes[0]["code"], "source_ignored")
        self.assertEqual(self.refused("config", "--user", "--ref-type", "k").error["code"], "settings_invalid")
        self.user.write_text("", encoding="utf-8")
        self.todos("config", "--user", "--ref-type", "k")
