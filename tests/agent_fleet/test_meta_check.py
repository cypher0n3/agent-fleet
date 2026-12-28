"""Tests of `fleet_meta.py check`: the needs of a meta repository, the inboxes, and the commands run on each root.

Cites R-META-009, R-META-012, R-META-013, R-META-014, docs/specs/meta-repos.md#meta-repository-needs.
"""

import shutil
import sys
import unittest

from . import git_support
from .meta_support import MetaCase
from .support import load, with_block

meta_check = load("meta_check")
JUST = ("".join(f"{name}:\n    echo {name}\n" for name in ("setup", "sync", "status", "commit", "lint"))
        + "wt-add child name branch='x':\n    echo\n")


class CheckCase(MetaCase):
    """A meta repository that has every need, so a test removes one."""

    def setUp(self):
        super().setUp()
        (self.meta / "justfile").write_text(JUST, encoding="utf-8")
        (self.meta / "meta.md").write_text("m\n", encoding="utf-8")
        (self.meta / "AGENTS.md").write_text("a\n", encoding="utf-8")
        (self.meta / "AGENTS.override.md").write_text("o\n", encoding="utf-8")
        (self.meta / "questions").mkdir()
        git_support.git(self.meta, "add", "-A")
        git_support.git(self.meta, "commit", "-q", "-m", "needs")
        self.tool("check")  # creates the inboxes, so later runs find nothing to make

    def codes(self, *argv):
        """Run check and return its status and the sorted codes of its findings."""
        run = self.tool("check", *argv)
        return run.status, sorted(item["code"] for item in run.doc["items"])


class NeedTests(CheckCase):
    """Each missing need is one finding with a code, a subject, a status, a path, and a detail."""

    def test_a_meta_repository_with_every_need_is_clean(self):
        run = self.tool("check")
        self.assertEqual((run.status, run.doc["items"], run.doc["summary"]),
                         (0, [], {"errors": 0, "checks": 0, "error_lines": 0}))
        self.assertEqual(list(run.doc), ["items", "created", "checks", "warnings", "summary"])

    def test_missing_needs_are_findings(self):
        (self.meta / "questions").rmdir()
        (self.meta / "meta.md").unlink()
        (self.meta / "justfile").write_text("setup:\n    echo\nname := 'x'\nexport y := 'z'\n# c\n", encoding="utf-8")
        (self.meta / ".gitignore").write_text("lib_worktrees/\n", encoding="utf-8")
        run = self.tool("check")
        found = {(item["code"], item["subject"]) for item in run.doc["items"]}
        self.assertEqual(run.status, 1)
        self.assertEqual(found, {("owner_questions_missing", "meta"), ("meta_missing", "meta.md"),
                                 ("gitignore_entry", "app_worktrees/"), ("gitignore_entry", "local/"),
                                 *(("recipe_missing", name) for name in ("sync", "status", "wt-add", "commit", "lint")),
                                 ("recipe_missing", "export")} - {("recipe_missing", "export")})
        first = run.doc["items"][0]
        self.assertEqual(sorted(first), ["code", "detail", "path", "status", "subject"])
        self.assertEqual(run.doc["summary"]["errors"], len(run.doc["items"]))

    def test_no_justfile_and_no_owner_questions_and_no_checkout(self):
        (self.meta / "justfile").unlink()
        self.config_text = with_block("meta:\n  path: meta\n")
        (self.dir / "agents" / "fleet-config.yaml").write_text(self.config_text.replace("DEFS", str(self.defs)),
                                                               encoding="utf-8")
        status, codes = self.codes()
        self.assertEqual((status, codes), (1, ["owner_questions_unset"] + ["recipe_missing"] * 6))
        shutil.rmtree(self.meta / ".git")
        run = self.tool("check")
        self.assertEqual([item["code"] for item in run.doc["items"]], ["meta_missing"])

    def test_an_uninitialized_child_and_the_hygiene_findings_are_included(self):
        shutil.rmtree(self.meta / "lib")
        (self.meta / "lib").mkdir()
        git_support.git(self.meta / "app", "worktree", "add", "-q", "-b", "a", str(self.dir / "elsewhere"))
        self.assertEqual(self.codes(), (1, ["child_uninitialized", "worktree_misplaced"]))

    def test_the_siblings_layout_needs_no_worktrees_entries(self):
        (self.dir / "agents" / "fleet-config.yaml").write_text(
            with_block("meta:\n  path: meta\n  worktree_layout: siblings\n  owner_questions: questions\n"
                       "  gates:\n    app: x\n    lib: x\n").replace("DEFS", str(self.defs)), encoding="utf-8")
        (self.meta / ".gitignore").write_text("local/\n", encoding="utf-8")
        self.assertEqual(self.codes(), (0, []))

    def test_warnings_do_not_count(self):
        (self.meta / "AGENTS.override.md").unlink()
        (self.dir / "agents" / "fleet-config.yaml").write_text(
            with_block("meta:\n  path: meta\n  owner_questions: questions\n  gates:\n    app: x\n").replace(
                "DEFS", str(self.defs)), encoding="utf-8")
        run = self.tool("check")
        self.assertEqual(run.status, 0)
        self.assertEqual([item["message"] for item in run.doc["warnings"]],
                         ["lib: meta.gates has no entry, so a pin that needs a gate stops",
                          "the meta root has no AGENTS.override.md"])

    def test_recipes_are_read_from_unindented_lines(self):
        self.assertEqual(meta_check.recipes("@quiet arg:\n  x\n\n\tindented:\nplain: dep\nv := 'a:b'\nw = 1\n# c: d\n"),
                         {"quiet", "plain"})


class InstructionTests(CheckCase):
    """The root `meta.md` is `meta_missing`, and the root `AGENTS.md` is `instruction_file_missing`."""

    def test_each_missing_root_file_has_its_own_code(self):
        (self.meta / "AGENTS.md").unlink()
        self.assertEqual(self.codes(), (1, ["instruction_file_missing"]))
        (self.meta / "meta.md").unlink()
        self.assertEqual(self.codes(), (1, ["instruction_file_missing", "meta_missing"]))


class InboxTests(CheckCase):
    """The check makes the known agents' missing inboxes, and only those."""

    def inbox(self, name="worker1"):
        """Return the inbox folder of an agent."""
        return self.home(name)

    def test_a_missing_inbox_is_created_and_listed_and_is_no_finding(self):
        shutil.rmtree(self.inbox())
        run = self.tool("check")
        self.assertEqual((run.status, run.doc["items"]), (0, []))
        self.assertTrue(self.inbox().is_dir())
        self.assertIn(str(self.inbox()), run.doc["created"])
        self.assertEqual({note["code"] for note in run.notes}, {"created"})

    def test_a_dry_run_creates_nothing(self):
        shutil.rmtree(self.inbox())
        run = self.tool("check", "--dry-run")
        self.assertEqual(run.status, 0)
        self.assertFalse(self.inbox().exists())
        self.assertEqual(list(run.doc)[:2], ["items", "would_create"])
        self.assertIn(str(self.inbox()), run.doc["would_create"])
        self.assertEqual({note["code"] for note in run.notes}, {"would_create"})

    def test_a_file_where_the_inbox_belongs_is_an_unusable_finding_and_the_check_goes_on(self):
        shutil.rmtree(self.inbox())
        self.inbox().write_text("x", encoding="utf-8")
        (self.meta / "meta.md").unlink()
        status, codes = self.codes()
        self.assertEqual((status, codes), (1, ["inbox_unusable", "meta_missing"]))

    def test_a_folder_that_cannot_be_made_is_an_unusable_finding(self):
        shutil.rmtree(self.inbox().parent)
        (self.inbox().parent.parent / "worker1").write_text("x", encoding="utf-8")
        self.assertEqual(self.codes()[1], ["inbox_unusable"])


class CommandTests(CheckCase):
    """Each `--command` runs on every root, and a failure never stops the others."""

    def test_a_command_runs_on_the_meta_checkout_each_child_and_each_worktree(self):
        self.tool("wt-add", "app", "worker1-u1", "feat/u1")
        run = self.tool("check", "--command", f"{sys.executable} -c \"print('{{root}}')\"")
        self.assertEqual(run.status, 0, run.out)
        names = [item["name"] for item in run.doc["checks"]]
        self.assertEqual(names, [
            "{child: meta, path: ., branch: main}", "{child: app, path: app, branch: main}",
            "{child: app, path: app_worktrees/worker1-u1, branch: feat/u1}", "{child: lib, path: lib, branch: main}"])
        self.assertEqual(run.doc["checks"][2]["output_tail"], [str(self.meta / "app_worktrees" / "worker1-u1")])

    def test_a_failing_command_is_an_error_and_the_other_roots_still_run(self):
        argv = ["check", "--command", f"{sys.executable} -c \"import sys; sys.exit(3)\""]
        run = self.tool(*argv)
        self.assertEqual(run.status, 1)
        self.assertEqual([item["status"] for item in run.doc["checks"]], ["failed"] * 3)
        self.assertEqual(run.doc["summary"], {"errors": 3, "checks": 3, "error_lines": 3})
        self.assertEqual(self.tool(*argv, "--text").out.splitlines()[-1],
                         "Summary: 3 errors in 3 checks; 3 error lines above")

    def test_the_text_view_ends_in_one_summary_line_after_the_warnings_and_errors(self):
        (self.meta / "meta.md").unlink()
        (self.meta / "AGENTS.override.md").unlink()
        run = self.tool("check", "--text")
        tail = run.out.splitlines()[-3:]
        self.assertEqual(tail, ["warning: the meta root has no AGENTS.override.md",
                                "error: [meta_missing] meta.md: the meta root has no meta.md",
                                "Summary: 1 errors in 1 checks; 1 error lines above"])

    def test_a_command_that_cannot_start_is_one_error_per_root(self):
        run = self.tool("check", "--command", "/no/such/program")
        self.assertEqual([item["status"] for item in run.doc["checks"]], ["error"] * 3)


if __name__ == "__main__":
    unittest.main()
