"""Tests of the generated entry bootstrap blocks and their generator.

Cites R-PKG-004 (one source copy, generated copies checked), R-PKG-005, R-IMPL-004.
"""

import io
import runpy
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from agent_fleet_lib import bootstrap_blocks as blocks
from agent_fleet_lib import yaml_subset

SCRIPT = Path(blocks.__file__).resolve().parents[1] / "sync_bootstrap.py"
SOURCE = "def _x():\n    pass\n"


class BlockTests(unittest.TestCase):
    """Rendering and replacing blocks."""

    def test_render_and_sync(self):
        block = blocks.render_block(SOURCE)
        self.assertTrue(block.startswith(blocks.BEGIN + "\n"))
        self.assertTrue(block.endswith(blocks.END + "\n"))
        text = f"import x\n\n{blocks.BEGIN}\nold\n{blocks.END}\n\nrest\n"
        self.assertEqual(blocks.sync_text(text, SOURCE), f"import x\n\n{block}\nrest\n")
        self.assertEqual(blocks.sync_text(blocks.sync_text(text, SOURCE), SOURCE), blocks.sync_text(text, SOURCE))

    def test_markers_without_a_trailing_newline_and_missing_markers(self):
        text = f"{blocks.BEGIN}\nold\n{blocks.END}"
        self.assertEqual(blocks.sync_text(text, SOURCE), blocks.render_block(SOURCE))
        self.assertIsNone(blocks.sync_text("plain\n", SOURCE))
        self.assertIsNone(blocks.sync_text(f"{blocks.END}\n{blocks.BEGIN}\n", SOURCE))

    def test_the_source_is_the_asset_file(self):
        self.assertIn("sys.path.insert(0,", blocks.source_text())


class TreeTests(unittest.TestCase):
    """Checking and rewriting a skills folder."""

    def setUp(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp)
        self.root = Path(tmp)
        for skill in ("agent-fleet-lib", "herdr", "work-log"):
            (self.root / skill / "scripts").mkdir(parents=True)
        (self.root / "notes.txt").write_text("not a skill folder")
        self.good = self.root / "herdr" / "scripts" / "good.py"
        self.stale = self.root / "work-log" / "scripts" / "stale.py"
        self.bare = self.root / "work-log" / "scripts" / "bare.py"
        self.good.write_text(f"{blocks.render_block(blocks.source_text())}\nmain()\n")
        self.stale.write_text(f"{blocks.BEGIN}\nold\n{blocks.END}\nmain()\n")
        self.bare.write_text("main()\n")
        (self.root / "work-log" / "scripts" / "_private.py").write_text("x = 1\n")
        (self.root / "agent-fleet-lib" / "scripts" / "own.py").write_text("x = 1\n")

    def test_tools_exclude_the_library_and_private_files(self):
        self.assertEqual(blocks.tool_files(self.root), [self.good, self.bare, self.stale])

    def test_check_reports_and_changes_nothing(self):
        before = self.stale.read_text()
        report = blocks.run_sync(self.root, check_only=True)
        self.assertEqual(report, {"checked": 3, "stale": [str(self.stale)], "missing_block": [str(self.bare)]})
        self.assertEqual(self.stale.read_text(), before)

    def test_rewrite_fixes_stale_blocks(self):
        blocks.run_sync(self.root, check_only=False)
        self.assertEqual(blocks.run_sync(self.root, check_only=True)["stale"], [])
        self.assertTrue(self.stale.read_text().endswith("main()\n"))
        self.assertEqual(self.bare.read_text(), "main()\n")

    def run_main(self, *argv, **kwargs):
        """Run the command line; return the exit status, standard output, and standard error."""
        out, err = io.StringIO(), io.StringIO()
        return blocks.main(list(argv), out, err, **kwargs), out.getvalue(), err.getvalue()

    def test_main_exit_codes(self):
        status, out, _ = self.run_main("--check", str(self.root))
        self.assertEqual(status, 1)
        self.assertEqual(yaml_subset.loads(out)["stale"], [str(self.stale)])
        self.bare.write_text(blocks.render_block(blocks.source_text()))
        self.assertEqual(self.run_main("--check", str(self.root))[0], 1)
        self.assertEqual(self.run_main(str(self.root))[0], 0)
        self.assertEqual(self.run_main("--check", str(self.root))[0], 0)

    def test_main_default_root(self):
        self.stale.unlink()
        self.bare.unlink()
        self.assertEqual(self.run_main("--check", default_root=self.root)[0], 0)

    def test_the_real_repository_is_in_sync(self):
        self.assertEqual(self.run_main("--check")[0], 0)

    def test_usage_errors(self):
        for argv in (("--bogus",), ("a", "b"), ("--check", "--check")):
            status, out, _ = self.run_main(*argv)
            self.assertEqual(status, 2)
            self.assertEqual(yaml_subset.loads(out)["error"]["code"], "usage")

    def test_the_script_runs_as_main(self):
        with mock.patch.object(sys, "argv", [str(SCRIPT), "--check", str(self.root)]), \
                mock.patch("sys.stdout", io.StringIO()), self.assertRaises(SystemExit) as caught:
            runpy.run_path(str(SCRIPT), run_name="__main__")
        self.assertEqual(caught.exception.code, 1)
        runpy.run_path(str(SCRIPT), run_name="not_main")
