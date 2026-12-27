"""Tests of the saved-output folder.

Cites R-KEEP-004 (private per-user folder, 30-day pruning on each save), R-OUT-006, R-FMT-035.
"""

import os
import shutil
import tempfile
import time
import unittest
from unittest import mock
from datetime import datetime, timezone
from pathlib import Path

from agent_fleet_lib import long_output
from agent_fleet_lib.errors import FleetError

MOMENT = datetime(2026, 12, 27, 20, 4, 5, tzinfo=timezone.utc)


class LongOutputTests(unittest.TestCase):
    """Saving and pruning."""

    def setUp(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp)
        self.base = Path(tmp)

    def test_folder_is_private_and_per_user(self):
        folder = long_output.private_folder(self.base)
        self.assertEqual(folder.name, f"agent-fleet-output-{os.getuid()}")
        self.assertEqual(folder.stat().st_mode & 0o777, 0o700)
        self.assertEqual(long_output.private_folder(self.base), folder)

    def test_default_base_is_the_system_temporary_folder(self):
        folder = long_output.private_folder()
        self.assertEqual(folder.parent, Path(tempfile.gettempdir()))

    def test_unsafe_folders_are_refused(self):
        folder = self.base / f"agent-fleet-output-{os.getuid()}"
        folder.mkdir(mode=0o755)
        folder.chmod(0o755)
        self.assertEqual(long_output.private_folder(self.base), folder)  # ours, so set back to private
        self.assertEqual(folder.stat().st_mode & 0o777, 0o700)
        folder.rmdir()
        elsewhere = self.base / "elsewhere"
        elsewhere.mkdir(mode=0o700)
        folder.symlink_to(elsewhere)
        with self.assertRaises(FleetError):
            long_output.private_folder(self.base)

    def test_save_returns_path_and_line_count(self):
        saved = long_output.save("a: 1\nb: 2\n", base=self.base, moment=MOMENT, name="list")
        self.assertTrue(saved["path"].endswith("-list.yaml"))
        self.assertEqual(saved["lines"], 2)
        self.assertEqual(Path(saved["path"]).read_text(encoding="utf-8"), "a: 1\nb: 2\n")

    def test_two_saves_in_one_second_do_not_collide(self):
        first = long_output.save("x\n", base=self.base, moment=MOMENT)["path"]
        second = long_output.save("y\n", base=self.base, moment=MOMENT)["path"]
        self.assertNotEqual(first, second)
        self.assertEqual(Path(first).read_text(encoding="utf-8"), "x\n")
        self.assertTrue(second.endswith("-2-output.yaml"))

    def test_default_moment_and_name(self):
        saved = long_output.save("x\n", base=self.base)
        self.assertTrue(saved["path"].endswith("-output.yaml"))

    def test_files_older_than_thirty_days_are_deleted_on_save(self):
        folder = long_output.private_folder(self.base)
        old, recent = folder / "old.yaml", folder / "recent.yaml"
        old.write_text("x")
        recent.write_text("y")
        now = time.time()
        os.utime(old, (now - 31 * 86400, now - 31 * 86400))
        os.utime(recent, (now - 29 * 86400, now - 29 * 86400))
        (folder / "sub").mkdir()
        link = folder / "link.yaml"
        link.symlink_to(recent)
        long_output.save("z\n", base=self.base, moment=MOMENT)
        self.assertFalse(old.exists())
        self.assertTrue(recent.exists())
        self.assertTrue((folder / "sub").exists())

    def test_days_come_from_the_environment(self):
        for env, days in (({}, 30), ({"AGENT_TOOL_OUTPUT_DAYS": "7"}, 7), ({"AGENT_TOOL_OUTPUT_DAYS": " 3 "}, 3),
                          ({"AGENT_TOOL_OUTPUT_DAYS": "0"}, 30), ({"AGENT_TOOL_OUTPUT_DAYS": "x"}, 30)):
            self.assertEqual(long_output.days_to_keep(env), days, env)
        with mock.patch.dict(os.environ, {"AGENT_TOOL_OUTPUT_DAYS": "5"}):
            self.assertEqual(long_output.days_to_keep(), 5)
        notes = []
        self.assertEqual(long_output.days_to_keep({"AGENT_TOOL_OUTPUT_DAYS": "soon"}, notes), 30)
        self.assertEqual(notes, [{"code": "source_ignored", "switch": "AGENT_TOOL_OUTPUT_DAYS", "from": "soon",
                                  "to": 30}])
        notes.clear()
        long_output.days_to_keep({"AGENT_TOOL_OUTPUT_DAYS": "3"}, notes)
        long_output.days_to_keep({}, notes)
        self.assertEqual(notes, [])
        with mock.patch.dict(os.environ, {"AGENT_TOOL_OUTPUT_DAYS": "5"}):
            folder = long_output.private_folder(self.base)
            old = folder / "old.yaml"
            old.write_text("x")
            os.utime(old, (time.time() - 6 * 86400,) * 2)
            long_output.save("y\n", base=self.base, moment=MOMENT)
            self.assertFalse(old.exists())

    def test_an_invalid_keep_days_adds_a_note_to_the_saved_record(self):
        with mock.patch.dict(os.environ, {"AGENT_TOOL_OUTPUT_DAYS": "soon"}):
            saved = long_output.save("y\n", base=self.base, moment=MOMENT)
        self.assertEqual(saved["notes"][0]["code"], "source_ignored")

    def test_prune_counts(self):
        folder = long_output.private_folder(self.base)
        (folder / "a").write_text("x")
        self.assertEqual(long_output.prune(folder, time.time() + 40 * 86400), 1)
        self.assertEqual(long_output.prune(folder, time.time() + 40 * 86400), 0)
