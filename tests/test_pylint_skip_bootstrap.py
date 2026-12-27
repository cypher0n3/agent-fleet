"""Tests of the pylint plugin that keeps the duplicate-code check off the generated bootstrap block.

Cites OQ-LINT-2, R-PKG-004, R-IMPL-007 (no inline disable).
"""

import importlib.util
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from pylint.checkers import symilar

from agent_fleet_lib.bootstrap_blocks import BEGIN, END

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("pylint_skip_bootstrap", ROOT / "tools" / "pylint_skip_bootstrap.py")
plugin = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(plugin)

DUPLICATE = '''def shared(values):
    """Sum twice."""
    total = 0
    for value in values:
        total += value
        total += value
    return total
'''
BLOCK = f'''{BEGIN}
import sys
FIRST = sys.argv
SECOND = FIRST
THIRD = SECOND
FOURTH = THIRD
{END}
'''


class BlankingTests(unittest.TestCase):
    """The marked block is blanked and nothing else."""

    def test_only_the_marked_block_is_blanked(self):
        lines = ["a = 1", BEGIN, "b = 2", END, "c = 3", END, BEGIN, "d = 4", END]
        self.assertEqual(plugin.blank_generated_block(lines), ["a = 1", "", "", "", "c = 3", END, "", "", ""])

    def test_a_marker_must_match_in_full(self):
        lines = ["# BEGIN agent-fleet entry bootstrap", "b = 2", END, BEGIN + " extra", "c = 3", END]
        self.assertEqual(plugin.blank_generated_block(lines), lines)

    def test_a_begin_with_no_end_blanks_nothing(self):
        lines = ["a = 1", BEGIN, "b = 2", "c = 3"]
        self.assertEqual(plugin.blank_generated_block(lines), lines)

    def test_register_replaces_the_checker_function_once(self):
        saved = symilar.stripped_lines
        self.addCleanup(setattr, symilar, "stripped_lines", saved)
        plugin.register(None)
        result = symilar.stripped_lines(["x = 1", BEGIN, "y = 2", END], False, False, False, False)
        self.assertEqual([line.text for line in result], ["x = 1"])


class PylintRunTests(unittest.TestCase):
    """Pylint with the plugin: a repeated block passes, a repeated function fails."""

    def run_pylint(self, bodies):
        """Run only the duplicate-code check over one temporary module for each body."""
        with tempfile.TemporaryDirectory() as folder:
            files = []
            for index, body in enumerate(bodies):
                path = Path(folder) / f"mod{index}.py"
                path.write_text(f'"""Module {index}."""\n\n{body}')
                files.append(str(path))
            return subprocess.run(
                [sys.executable, "-m", "pylint", "--rcfile", str(ROOT / ".pylintrc"), "--disable=all",
                 "--enable=duplicate-code", *files], capture_output=True, text=True, check=False, cwd=ROOT)

    def test_a_repeated_generated_block_passes_and_a_repeated_function_fails(self):
        if subprocess.run([sys.executable, "-m", "pylint", "--version"], capture_output=True, check=False).returncode:
            self.skipTest("pylint is not installed")
        self.assertEqual(self.run_pylint([BLOCK, BLOCK, BLOCK]).returncode, 0)
        failed = self.run_pylint([DUPLICATE, DUPLICATE])
        self.assertNotEqual(failed.returncode, 0)
        self.assertIn("duplicate-code", failed.stdout)

    def test_an_unmatched_begin_leaves_a_later_duplicate_reported(self):
        if subprocess.run([sys.executable, "-m", "pylint", "--version"], capture_output=True, check=False).returncode:
            self.skipTest("pylint is not installed")
        unmatched = f"{BEGIN}\n{DUPLICATE}"
        self.assertEqual(plugin.blank_generated_block(unmatched.splitlines()), unmatched.splitlines())
        failed = self.run_pylint([unmatched, unmatched])
        self.assertNotEqual(failed.returncode, 0)
        self.assertIn("duplicate-code", failed.stdout)
