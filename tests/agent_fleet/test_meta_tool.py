"""Tests of `fleet_meta.py`: inventory, hygiene, wt-add, evidence, and landing.

Cites R-META-001, R-META-003, R-META-004, R-META-005, R-META-006, R-META-007, docs/specs/meta-repos.md.
"""

import io
import runpy
import shutil
import sys
import unittest
from unittest import mock

from . import git_support
from .meta_support import GATE, MetaCase, task
from .support import SCRIPTS_TOOL, CONFIG, load

git_run, meta_hygiene = load("git_run"), load("meta_hygiene")


class InventoryTests(MetaCase):
    """The children are read live from `.gitmodules`."""

    def test_inventory_lists_the_children(self):
        run = self.tool("inventory")
        self.assertEqual(run.status, 0, run.out)
        self.assertEqual(run.doc["items"], [
            {"name": "app", "path": "app", "initialized": True, "target_branch": "main"},
            {"name": "lib", "path": "lib", "initialized": True, "target_branch": "main"}])

    def test_a_fleet_without_a_meta_block_is_refused(self):
        (self.dir / "agents" / "fleet-config.yaml").write_text(
            CONFIG.replace("DEFS", str(self.defs)), encoding="utf-8")
        run = self.tool("inventory")
        self.refused(run, "config_missing")

    def test_a_branch_that_is_an_option_is_refused_before_git_uses_it(self):
        git_support.git(self.meta, "config", "--file", ".gitmodules", "submodule.app.branch", "--upload-pack=x")
        run = self.tool("inventory")
        self.assertEqual((run.status, self.code(run)), (1, "invalid_branch"))


class HygieneTests(MetaCase):
    """Worktrees and branches the layout does not allow are flagged, and nothing is changed."""

    def rules(self):
        """Run hygiene and return its rules with the exit status."""
        run = self.tool("hygiene")
        return run.status, sorted((item["rule"], item["repo"]) for item in run.doc["items"])

    def test_a_clean_meta_repository_has_no_findings(self):
        self.assertEqual(self.rules(), (0, []))
        self.assertEqual(self.tool("hygiene").doc["items"], [])

    def test_an_added_worktree_is_allowed(self):
        self.assertEqual(self.tool("wt-add", "app", "worker1-u1", "feat/u1").status, 0)
        self.assertEqual(self.rules(), (0, []))

    def test_a_worktree_in_the_wrong_place_is_flagged_inside_or_outside_the_meta_checkout(self):
        git_support.git(self.meta / "app", "worktree", "add", "-q", "-b", "a", str(self.dir / "elsewhere"))
        nested = self.meta / "lib_worktrees" / "x" / "y"
        git_support.git(self.meta / "lib", "worktree", "add", "-q", "-b", "b", str(nested))
        status, found = self.rules()
        self.assertEqual(status, 1)
        self.assertEqual(found, [("folder_unlisted", "lib"), ("worktree_misplaced", "app"),
                                 ("worktree_misplaced", "lib")])

    def test_a_worktree_inside_a_child_and_a_meta_worktree_and_a_meta_branch_are_flagged(self):
        git_support.git(self.meta / "app", "worktree", "add", "-q", "-b", "a", str(self.meta / "app" / "inner"))
        git_support.git(self.meta, "worktree", "add", "-q", "-b", "m", str(self.dir / "meta_wt-x"))
        status, found = self.rules()
        self.assertEqual(status, 1)
        self.assertEqual(found, [("meta_branch", "meta"), ("meta_worktree", "meta"), ("worktree_in_child", "app")])

    def test_a_registered_worktree_whose_folder_is_gone_is_flagged(self):
        self.tool("wt-add", "app", "worker1-u1", "feat/u1")
        shutil.rmtree(self.meta / "app_worktrees" / "worker1-u1")
        self.assertEqual(self.rules(), (1, [("worktree_missing", "app")]))

    def test_a_folder_no_repository_lists_and_a_stray_folder_are_flagged(self):
        (self.meta / "app_worktrees" / "ghost").mkdir(parents=True)
        (self.meta / "docs" / "worktrees").mkdir(parents=True)
        (self.meta / "app_worktrees" / "file.txt").write_text("x", encoding="utf-8")
        self.assertEqual(self.rules(), (1, [("folder_unlisted", "app"), ("stray_worktree_folder", "meta")]))

    def test_a_worktrees_folder_that_gitignore_does_not_list_is_flagged(self):
        (self.meta / ".gitignore").write_text("lib_worktrees/\nlocal/\n", encoding="utf-8")
        (self.meta / "app_worktrees").mkdir()
        self.assertEqual(self.rules(), (1, [("worktrees_not_ignored", "app")]))

    def test_a_child_that_git_cannot_list_is_one_finding_and_the_others_are_still_scanned(self):
        (self.meta / "app" / ".git").unlink()
        (self.meta / "app" / ".git").write_text("gitdir: /nonexistent\n", encoding="utf-8")
        git_support.git(self.meta / "lib", "worktree", "add", "-q", "-b", "b", str(self.dir / "elsewhere"))
        status, found = self.rules()
        self.assertEqual((status, found), (1, [("child_unlistable", "app"), ("worktree_misplaced", "lib")]))
        first = self.tool("hygiene").doc["items"][0]
        self.assertEqual((first["code"], first["subject"], first["status"]), ("child_unlistable", "app", "wrong"))

    def test_an_uninitialized_child_is_skipped(self):
        shutil.rmtree(self.meta / "app")
        (self.meta / "app").mkdir()
        self.assertEqual(self.rules(), (0, []))

    def test_the_siblings_layout_allows_a_sibling_and_flags_the_rest(self):
        self.config_text = self.config_text.replace("path: meta\n", "path: meta\n  worktree_layout: siblings\n")
        (self.dir / "agents" / "fleet-config.yaml").write_text(
            (CONFIG + "meta:\n  path: meta\n  worktree_layout: siblings\n").replace("DEFS", str(self.defs)),
            encoding="utf-8")
        self.assertEqual(self.tool("wt-add", "app", "worker1-u1", "feat/u1").status, 0)
        self.assertEqual(self.rules(), (0, []))
        git_support.git(self.meta / "lib", "worktree", "add", "-q", "-b", "b", str(self.dir / "lib_other"))
        git_support.git(self.meta / "lib", "worktree", "add", "-q", "-b", "c", str(self.meta / "lib_wt-inside"))
        (self.meta / "lib_worktrees").mkdir()
        self.assertEqual(self.rules(), (1, [("stray_worktree_folder", "meta"), ("worktree_misplaced", "lib"),
                                            ("worktree_misplaced", "lib")]))

    def test_a_meta_checkout_that_is_not_a_repository_is_an_error(self):
        shutil.rmtree(self.meta / ".git")
        run = self.tool("hygiene")
        self.refused(run, "config_invalid")


class WorktreeAddTests(MetaCase):
    """`wt-add` puts the worktree where the layout says and refuses any other place."""

    def test_the_worktree_and_its_branch_are_created_from_the_child_head(self):
        run = self.tool("wt-add", "app", "worker1-u1", "feat/u1")
        self.assertEqual(run.status, 0, run.out)
        result = run.doc["result"]
        self.assertEqual((result["path"], result["branch"], result["created_branch"]),
                         (str(self.meta / "app_worktrees" / "worker1-u1"), "feat/u1", True))
        self.assertEqual(git_support.git(self.meta / "app_worktrees" / "worker1-u1", "branch", "--show-current"),
                         "feat/u1")

    def test_an_existing_branch_is_used(self):
        git_support.git(self.meta / "app", "branch", "feat/old")
        result = self.tool("wt-add", "app", "worker1-u1", "feat/old").doc["result"]
        self.assertFalse(result["created_branch"])

    def test_refusals(self):
        self.assertEqual(self.tool("wt-add", "app", "worker1-u1", "feat/u1").status, 0)
        again = self.tool("wt-add", "app", "worker1-u1", "feat/u2")
        self.assertEqual((again.status, self.code(again)), (1, "worktree_refused"))
        (self.meta / ".gitignore").write_text("local/\n", encoding="utf-8")
        loose = self.tool("wt-add", "lib", "worker1-u1", "feat/u1")
        self.assertEqual((loose.status, self.code(loose)), (1, "worktree_refused"))
        shutil.rmtree(self.meta / "lib")
        (self.meta / "lib").mkdir()
        gone = self.tool("wt-add", "lib", "worker1-u2", "feat/u2")
        self.assertEqual((gone.status, self.code(gone)), (1, "child_uninitialized"))
        self.assertEqual(gone.doc["error"]["remedies"][0]["command"], ["just", "sync"])

    def test_bad_input_is_refused(self):
        for name, branch, child, code in (("worker1", "feat/u1", "app", "invalid_input"),
                                          ("Worker1-U1", "feat/u1", "app", "invalid_input"),
                                          ("worker1-u1", "bad..name", "app", "invalid_branch"),
                                          ("worker1-u1", "feat/u1", "nope", "config_invalid")):
            run = self.tool("wt-add", child, name, branch)
            self.refused(run, code)

    def test_a_branch_that_is_already_checked_out_is_a_git_failure(self):
        self.tool("wt-add", "app", "worker1-u1", "feat/u1")
        run = self.tool("wt-add", "app", "worker1-u2", "feat/u1")
        self.assertEqual((run.status, self.code(run)), (1, "git_failed"))

    def test_a_missing_argument_is_a_usage_error(self):
        self.assertNotEqual(self.tool("wt-add", "app", "worker1-u1").status, 0)


class EvidenceTests(MetaCase):
    """`evidence` appends one entry to the unit's `gate_evidence`, in the form the spec gives."""

    def test_a_gate_entry_is_recorded_with_the_full_commit_and_the_time(self):
        commit = self.land()
        run = self.tool("evidence", "--unit", "U1", "--child", "app", "--commit", commit[:10], "--gate-command",
                        GATE, "--exit-status", "0")
        self.assertEqual(run.status, 0, run.out)
        self.assertEqual(run.doc["result"]["entries"], 1)
        self.assertEqual(self.board_task()["gate_evidence"], [{
            "child": "app", "commit": commit, "command": GATE, "exit_status": 0, "at": "2026-12-27T10:00:00-05:00"}])

    def test_a_request_entry_and_a_second_entry_are_appended(self):
        commit = self.land()
        run = self.tool("evidence", "--unit", "U1", "--child", "app", "--commit", commit, "--request", "http://x/1")
        self.assertEqual(run.status, 0, run.out)
        self.assertEqual(self.record("app", commit).doc["result"]["entries"], 2)
        first = self.board_task()["gate_evidence"][0]
        self.assertEqual((first["request"], first["passed"]), ("http://x/1", True))

    def test_a_board_without_a_meta_block_is_still_written(self):
        self.board_path.write_text("schema: 1\nkind: agent-fleet-todo\ntodos:\n  - id: U1\n    title: t\n"
                                   "    status: pending\n", encoding="utf-8")
        self.assertEqual(self.record("app", self.land()).status, 0)
        self.assertNotIn("updated", self.board_path.read_text(encoding="utf-8"))

    def test_the_boards_comments_survive_the_write(self):
        text = self.board_path.read_text(encoding="utf-8")
        self.board_path.write_text("# kept comment\n" + text, encoding="utf-8")
        self.record("app", self.land())
        self.assertIn("# kept comment", self.board_path.read_text(encoding="utf-8"))

    def test_wrong_forms_are_usage_errors(self):
        commit = self.land()
        base = ["evidence", "--unit", "U1", "--child", "app", "--commit", commit]
        for extra in ([], ["--gate-command", GATE], ["--exit-status", "0"],
                      ["--request", "u", "--gate-command", GATE], ["--gate-command", GATE, "--exit-status", "x"]):
            self.assertEqual(self.tool(*base, *extra).status, 2, extra)

    def test_unknown_things_are_refused(self):
        commit = self.land()
        for argv, code in ((("--unit", "NOPE", "--child", "app", "--commit", commit), "unit_not_found"),
                           (("--unit", "U1", "--child", "nope", "--commit", commit), "config_invalid"),
                           (("--unit", "U1", "--child", "app", "--commit", "-x"), "invalid_input"),
                           (("--unit", "U1", "--child", "app", "--commit", "0" * 40), "git_failed")):
            run = self.tool("evidence", *argv, "--request", "u")
            self.refused(run, code)

    def test_an_uninitialized_child_is_refused(self):
        shutil.rmtree(self.meta / "lib")
        (self.meta / "lib").mkdir()
        run = self.tool("evidence", "--unit", "U1", "--child", "lib", "--commit", "x", "--request", "u")
        self.assertEqual((run.status, self.code(run)), (1, "child_uninitialized"))

    def test_the_board_named_by_the_policy_is_used(self):
        other = self.dir / "elsewhere.yaml"
        other.write_text(self.board_path.read_text(encoding="utf-8"), encoding="utf-8")
        path = self.dir / "xdg" / "agent-fleet" / "fleets" / "demo" / "policy.yaml"
        path.parent.mkdir(parents=True)
        path.write_text("schema: 1\nkind: agent-fleet-policy\ncaptains:\n  - name: Captain\n"
                        f"    work_area: {self.dir}\nwork:\n  todos: {other}\n", encoding="utf-8")
        self.assertEqual(self.record("app", self.land()).status, 0)
        self.assertIn("gate_evidence", other.read_text(encoding="utf-8"))
        self.assertNotIn("gate_evidence", self.board_path.read_text(encoding="utf-8"))

    def test_an_unusable_policy_is_refused(self):
        path = self.dir / "xdg" / "agent-fleet" / "fleets" / "demo" / "policy.yaml"
        path.parent.mkdir(parents=True)
        path.write_text("schema: 1\nkind: agent-fleet-policy\n: bad: [\n", encoding="utf-8")
        self.refused(self.record("app", self.land()), "yaml_invalid")


class LandingTests(MetaCase):
    """`landing` tells the captain which case a unit is in, from the latest evidence of each child."""

    def setUp(self):
        super().setUp()
        self.write_board(task("U1", ("meta", "app", "lib")))

    def landing(self):
        """Run landing and return the run."""
        return self.tool("landing", "--unit", "U1")

    def test_a_unit_with_no_evidence_holds(self):
        run = self.landing()
        self.assertEqual((run.status, run.doc["landing"]["result"]), (10, "hold"))
        self.assertEqual([row["state"] for row in run.doc["landing"]["children"]], ["pending", "pending"])
        self.assertEqual(list(run.doc["landing"]), ["result", "children", "detail"])

    def test_green_children_land_in_order_and_the_first_unlanded_is_next(self):
        commits = self.green("app", "lib")
        git_support.git(self.meta / "app", "update-ref", "-d", "refs/remotes/origin/main")
        side = self.side("app")
        self.record("app", side)
        run = self.landing()
        self.assertEqual((run.status, run.doc["landing"]["result"], run.doc["landing"]["next"]), (0, "land", "app"))
        self.assertEqual([row["state"] for row in run.doc["landing"]["children"]], ["green", "landed"])
        self.assertEqual(commits["lib"], run.doc["landing"]["children"][1]["commit"])

    def test_every_child_landed_is_ready_to_pin(self):
        self.green("app", "lib")
        run = self.landing()
        self.assertEqual((run.status, run.doc["landing"]["result"]), (0, "ready_to_pin"))

    def test_a_failed_gate_holds_and_a_failure_after_a_landing_is_blocked(self):
        self.green("app")
        self.record("lib", self.land("lib"), status="1")
        run = self.landing()
        self.assertEqual((run.status, run.doc["landing"]["result"]), (1, "blocked"))
        self.assertIn("landed: app; failed: lib", run.doc["landing"]["detail"])
        self.assertEqual(run.doc["landing"]["children"][1]["problem"], "the gate exited with 1")

    def test_a_failed_gate_with_nothing_landed_holds(self):
        self.record("app", self.side("app"), status="2")
        run = self.landing()
        self.assertEqual((run.status, run.doc["landing"]["result"]), (10, "hold"))

    def problem(self):
        """Return the problem of the first child's red state."""
        return self.landing().doc["landing"]["children"][0]["problem"]

    def test_a_wrong_command_and_a_missing_gate_and_an_unpassed_request_are_red_with_a_problem(self):
        commit = self.land("app")
        self.record("app", commit, command="make")
        self.assertIn("is not the configured", self.problem())
        (self.dir / "agents" / "fleet-config.yaml").write_text(
            (CONFIG + "meta:\n  path: meta\n").replace("DEFS", str(self.defs)), encoding="utf-8")
        self.assertIn("no gate is configured", self.problem())
        entry = {"child": "app", "commit": commit, "request": "u", "passed": False, "at": "2026-12-27T10:00:00-05:00"}
        self.write_board(task("U1", ("app",), gate_evidence=[entry]))
        self.assertIn("not recorded as passed", self.problem())

    def test_the_latest_entry_of_a_child_decides(self):
        commit = self.land("app")
        self.record("app", commit, status="1")
        self.record("app", commit)
        self.assertEqual(self.landing().doc["landing"]["children"][0]["state"], "landed")

    def test_a_task_that_names_a_non_child_and_an_unknown_unit_are_refused(self):
        self.write_board(task("U1", ("meta", "ghost")))
        run = self.landing()
        self.assertEqual((run.status, self.code(run)), (1, "invalid_input"))
        self.assertEqual(self.tool("landing", "--unit", "NOPE").status, 1)

    def test_a_unit_with_no_child_is_ready_to_pin_vacuously(self):
        self.write_board(task("U1", ("meta",)))
        self.assertEqual(self.landing().doc["landing"]["result"], "ready_to_pin")


class FindingTests(unittest.TestCase):
    """A finding's code and status come from closed lists."""

    def test_a_code_outside_the_list_is_a_programming_error(self):
        findings = load("meta_findings")
        with self.assertRaises(ValueError):
            findings.finding("nope", "x", "wrong", "p", "d")
        self.assertEqual(findings.finding("meta_branch", "m", "wrong", "p", "d", repo="m")["rule"], "meta_branch")


class ScriptTests(unittest.TestCase):
    """The script runs the command line as `__main__`."""

    def test_the_script_prints_the_help_of_its_commands(self):
        out = io.StringIO()
        with mock.patch.object(sys, "argv", ["fleet_meta.py", "--help"]), mock.patch.object(sys, "stdout", out):
            with self.assertRaises(SystemExit) as caught:
                runpy.run_path(str(SCRIPTS_TOOL / "fleet_meta.py"), run_name="__main__")
        self.assertEqual(caught.exception.code, 0)
        self.assertIn("wt-add", out.getvalue())
        self.assertIn("main", runpy.run_path(str(SCRIPTS_TOOL / "fleet_meta.py")))
