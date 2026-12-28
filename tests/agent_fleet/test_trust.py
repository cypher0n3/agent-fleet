"""Tests of the trust switch: the main checkout, the proof, the decision, and the atomic write of `~/.claude.json`.

Cites R-FLEET-241 to R-FLEET-243 and docs/specs/fleet-config.md#the-trust-switch. The git tests run the real `git`
program in scratch folders.
"""

import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from agent_fleet_lib.errors import FleetError

from .support import load

trust_repo, trust_file, trust_records, trust_grant = (load(name) for name in (
    "trust_repo", "trust_file", "trust_records", "trust_grant"))

CLAUDE = {"trust": {"step": "prompt_per_folder", "record": "~/.claude.json", "form": "claude_json"}}
GIT_ENV = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
           "GIT_COMMITTER_EMAIL": "t@t"}


def git(folder, *argv):
    """Run git in a scratch folder."""
    subprocess.run(["git", *argv], cwd=folder, check=True, capture_output=True, env=GIT_ENV)


class TrustCase(unittest.TestCase):
    """A scratch home folder with a claude record."""

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, self.dir)
        self.env = {"HOME": str(self.dir)}
        self.record = self.dir / ".claude.json"

    def write(self, projects, indent=2):
        """Write the claude record with these projects."""
        self.record.write_text(json.dumps({"projects": projects, "other": 1}, indent=indent) + "\n", encoding="utf-8")

    def repo(self):
        """Create a repository with a worktree; return (main, worktree)."""
        main = self.dir / "main"
        main.mkdir()
        git(main, "init", "-q", "-b", "main")
        git(main, "commit", "-q", "--allow-empty", "-m", "x")
        tree = self.dir / "tree"
        git(main, "worktree", "add", "-q", str(tree), "-b", "other")
        return main, tree


class MainCheckoutTests(TrustCase):
    """The main checkout of a home."""

    def test_a_worktree_has_the_first_entry_of_the_list_as_its_main_checkout(self):
        main, tree = self.repo()
        self.assertEqual(trust_repo.main_checkout(tree), main)
        self.assertEqual(trust_repo.main_checkout(main), main)

    def test_no_repository_a_bare_one_or_no_git_program_has_none(self):
        self.assertIsNone(trust_repo.main_checkout(self.dir))
        bare = self.dir / "bare"
        bare.mkdir()
        git(bare, "init", "-q", "--bare")
        self.assertIsNone(trust_repo.main_checkout(bare))
        main, _tree = self.repo()
        with mock.patch.object(subprocess, "run", side_effect=FileNotFoundError):
            self.assertIsNone(trust_repo.main_checkout(main))

    def test_a_home_that_is_not_an_entry_of_the_list_has_none(self):
        main, _tree = self.repo()
        sub = main / "sub"
        sub.mkdir()
        with mock.patch.object(trust_repo, "_git", side_effect=[[str(self.dir / "x"), str(main / ".git")],
                                                                [f"worktree {main}"]]):
            self.assertIsNone(trust_repo.main_checkout(sub))
        with mock.patch.object(trust_repo, "_git", side_effect=[[str(main), str(main / ".git")],
                                                                [f"worktree {main}", "bare"]]):
            self.assertIsNone(trust_repo.main_checkout(sub))
        with mock.patch.object(trust_repo, "_git", side_effect=[["one line only"]]):
            self.assertIsNone(trust_repo.main_checkout(sub))


class RecordTests(TrustCase):
    """What the record proves."""

    def test_the_proof_needs_the_main_checkout_itself(self):
        self.write({str(self.dir): {"hasTrustDialogAccepted": True}})
        self.assertTrue(trust_records.proves(CLAUDE, self.dir, self.env))
        self.assertFalse(trust_records.proves(CLAUDE, self.dir / "below", self.env))
        self.assertFalse(trust_records.proves({"trust": {"step": "prompt_per_folder"}}, self.dir, self.env))


class FileTests(TrustCase):
    """The write."""

    def test_the_entry_is_set_and_the_rest_and_the_indent_are_kept(self):
        self.write({"/a": {"hasTrustDialogAccepted": False, "keep": 1}}, indent=4)
        self.record.chmod(0o600)
        trust_file.grant_claude_json(self.record, "/a")
        text = self.record.read_text(encoding="utf-8")
        self.assertEqual(json.loads(text)["projects"]["/a"], {"hasTrustDialogAccepted": True, "keep": 1})
        self.assertIn('\n    "projects"', text)
        self.assertTrue(text.endswith("\n"))
        self.assertEqual(self.record.stat().st_mode & 0o777, 0o600)
        self.assertEqual([item.name for item in self.dir.iterdir() if item.name.startswith(".")], [".claude.json"])

    def test_a_new_project_and_a_compact_file_without_a_final_newline(self):
        self.record.write_text("{}", encoding="utf-8")
        trust_file.grant_claude_json(self.record, "/b")
        self.assertEqual(self.record.read_text(encoding="utf-8"),
                         '{"projects": {"/b": {"hasTrustDialogAccepted": true}}}')

    def test_a_link_is_followed_so_the_link_stays(self):
        real = self.dir / "real.json"
        real.write_text("{}", encoding="utf-8")
        self.record.symlink_to(real)
        trust_file.grant_claude_json(self.record, "/b")
        self.assertTrue(self.record.is_symlink())
        self.assertIn("hasTrustDialogAccepted", real.read_text(encoding="utf-8"))

    def test_a_repeated_key_bad_json_and_a_wrong_shape_are_refused_and_change_nothing(self):
        for text in ('{"a": 1, "a": 2}', "{", "[]", '{"projects": []}', '{"projects": {"/b": 3}}'):
            self.record.write_text(text, encoding="utf-8")
            with self.assertRaises(FleetError) as caught:
                trust_file.grant_claude_json(self.record, "/b")
            self.assertEqual(caught.exception.code, "trust_refused")
            self.assertEqual(self.record.read_text(encoding="utf-8"), text)
            with self.assertRaises(FleetError):
                trust_file.preview(self.record, "/b")

    def test_a_preview_of_a_good_record_writes_nothing_and_of_a_missing_one_refuses(self):
        self.record.write_text('{"projects": {}}', encoding="utf-8")
        trust_file.preview(self.record, "/b")
        self.assertEqual(self.record.read_text(encoding="utf-8"), '{"projects": {}}')
        self.record.unlink()
        with self.assertRaises(FleetError) as caught:
            trust_file.preview(self.record, "/b")
        self.assertEqual(caught.exception.code, "trust_refused")

    def test_a_record_that_changes_under_the_write_is_made_again_then_refused(self):
        self.record.write_text("{}", encoding="utf-8")
        original = Path.read_text
        reads = []

        def changing(path, *args, **kwargs):
            reads.append(1)
            if not len(reads) % 2:
                path.write_text(json.dumps({"n": len(reads)}), encoding="utf-8")
            return original(path, *args, **kwargs)

        with mock.patch.object(Path, "read_text", changing), self.assertRaises(FleetError) as caught:
            trust_file.grant_claude_json(self.record, "/b")
        self.assertIn("3 times", caught.exception.message)
        self.assertEqual([item.name for item in self.dir.iterdir() if item.name.startswith(".")], [".claude.json"])

    def test_a_change_between_two_reads_is_picked_up_by_the_second_try(self):
        self.record.write_text('{"x": 1}', encoding="utf-8")
        original = Path.read_text
        calls = []

        def once(path, *args, **kwargs):
            calls.append(1)
            if len(calls) == 2:
                path.write_text('{"x": 2}', encoding="utf-8")
            return original(path, *args, **kwargs)

        with mock.patch.object(Path, "read_text", once):
            trust_file.grant_claude_json(self.record, "/b")
        self.assertEqual(json.loads(self.record.read_text(encoding="utf-8"))["x"], 2)


class DecisionTests(TrustCase):
    """The decision of the switch."""

    def test_none_flag_and_already_trusted_need_no_write(self):
        self.assertEqual(trust_grant.decide({"trust": {"step": "none"}}, self.dir, self.env)["action"], "none needed")
        flagged = {"trust": {"step": "none"}, "start_args": ["--trust"]}
        self.assertEqual(trust_grant.decide(flagged, self.dir, self.env)["action"], "flag")
        self.write({str(self.dir): {"hasTrustDialogAccepted": True}})
        self.assertEqual(trust_grant.decide(CLAUDE, self.dir, self.env)["action"], "already trusted")

    def test_a_proven_home_is_granted_and_written(self):
        main, tree = self.repo()
        self.write({str(main): {"hasTrustDialogAccepted": True}})
        grant = trust_grant.decide(CLAUDE, tree, self.env)
        self.assertEqual((grant["action"], grant["main_checkout"], grant["home"]), ("write", str(main), str(tree)))
        trust_grant.apply(CLAUDE, grant, self.env)
        projects = json.loads(self.record.read_text(encoding="utf-8"))["projects"]
        self.assertTrue(projects[str(tree)]["hasTrustDialogAccepted"])
        before = self.record.read_text(encoding="utf-8")
        trust_grant.apply(CLAUDE, {**grant, "action": "flag"}, self.env)
        self.assertEqual(self.record.read_text(encoding="utf-8"), before)

    def test_every_unproven_case_is_refused_and_writes_nothing(self):
        main, tree = self.repo()
        self.write({})
        for definition, home in ((CLAUDE, tree), (CLAUDE, self.dir / "nowhere"),
                                 ({"trust": {"step": "prompt_per_folder", "record": "~/c.toml",
                                             "form": "codex_toml"}}, tree)):
            with self.assertRaises(FleetError) as caught:
                trust_grant.decide(definition, home, self.env)
            self.assertEqual(caught.exception.code, "trust_refused")
        self.assertEqual(json.loads(self.record.read_text(encoding="utf-8"))["projects"], {})
        self.assertNotIn(str(tree), self.record.read_text(encoding="utf-8"))
        self.assertTrue(main.is_dir())


if __name__ == "__main__":
    unittest.main()
