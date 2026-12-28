"""Tests of the git runner: output, status, lines, and a git that cannot run.

Cites R-META-001, R-META-007.
"""

import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from agent_fleet_lib.errors import FleetError

from . import git_support
from .support import load

git_run = load("git_run")


class GitRunTests(unittest.TestCase):
    """The three ways to read git, and the error of a git that fails."""

    def setUp(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp)
        self.repo = git_support.init(Path(tmp) / "repo")

    def test_output_result_and_lines(self):
        self.assertEqual(git_run.output(self.repo, "rev-parse", "--abbrev-ref", "HEAD"), "main")
        self.assertEqual(git_run.result(self.repo, "rev-parse", "--verify", "nothing")[0], 128)
        self.assertEqual(git_run.lines(self.repo, "status", "--porcelain"), [])
        (self.repo / "a.txt").write_text("x", encoding="utf-8")
        self.assertEqual(git_run.lines(self.repo, "status", "--porcelain"), ["?? a.txt"])

    def test_a_failing_command_is_git_failed_with_gits_words(self):
        with self.assertRaises(FleetError) as caught:
            git_run.output(self.repo, "rev-parse", "--verify", "nothing")
        self.assertEqual(caught.exception.code, "git_failed")
        self.assertEqual(caught.exception.details["command"], ["git", "rev-parse", "--verify", "nothing"])

    def test_a_git_that_cannot_run_is_git_failed(self):
        with mock.patch.object(git_run.subprocess, "run", side_effect=FileNotFoundError("no git")):
            with self.assertRaises(FleetError) as caught:
                git_run.result(self.repo, "status")
        self.assertEqual(caught.exception.code, "git_failed")


if __name__ == "__main__":
    unittest.main()
