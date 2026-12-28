"""Reading flags from duty result files."""

import os
import shutil
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .event_support import load

duty_flags = load("duty_flags")
NOW = datetime(2026, 12, 27, 12, 0, 0, tzinfo=timezone.utc)


class FlagTests(unittest.TestCase):
    """Result files, staleness and the hang evidence."""

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir)

    def result(self, text, age_minutes=1, name="r.yaml"):
        """Write a result file of a given age and return its duty."""
        path = self.dir / name
        path.write_text(text, encoding="utf-8")
        stamp = (NOW - timedelta(minutes=age_minutes)).timestamp()
        os.utime(path, (stamp, stamp))
        return duty_flags.Duty("d", path, 90)

    def test_a_pool_with_a_flag_or_flags_is_flagged_and_a_clean_pool_is_not(self):
        for text, expected in (("pools:\n  - name: a\n    flags: []\n", False), ("pools: []\n", False),
                               ("pools:\n  - name: a\n    flags: [over_pace]\n    flag: over_pace\n", True),
                               ("pools:\n  - name: a\n    flag: mystery\n", True),
                               ("pools:\n  - name: a\n    flags: over_pace\n", True), ("pools:\n  - 3\n", True),
                               ("pools: 3\n", True)):
            with self.subTest(text=text):
                self.assertEqual(duty_flags.flagged([self.result(text)], NOW, []), expected)

    def test_an_over_cap_repository_is_flagged_and_a_non_boolean_over_cap_fails_open(self):
        for text, expected in (("repositories:\n  - repository: r\n    over_cap: false\n", False),
                               ("repositories:\n  - repository: r\n    over_cap: true\n", True),
                               ("repositories:\n  - repository: r\n    over_cap: maybe\n", True),
                               ("repositories:\n  - repository: r\n", True), ("repositories:\n  - 5\n", True),
                               ("repositories: 3\n", True), ("repositories: []\nnote: x\n", False)):
            with self.subTest(text=text):
                self.assertEqual(duty_flags.flagged([self.result(text)], NOW, []), expected)

    def test_a_missing_stale_unreadable_or_malformed_result_is_flagged(self):
        stale = self.result("pools: []\n", age_minutes=91)
        self.assertTrue(duty_flags.missed(stale, NOW))
        self.assertTrue(duty_flags.flagged([stale], NOW, []))
        gone = duty_flags.Duty("d", self.dir / "gone.yaml", 90)
        self.assertTrue(duty_flags.missed(gone, NOW))
        self.assertTrue(duty_flags.result_flagged(gone.result_file))
        for text in ("- a\n", "x: [\n"):
            self.assertTrue(duty_flags.result_flagged(self.result(text).result_file))
        binary = self.dir / "b.yaml"
        binary.write_bytes(b"\xff\xfe")
        self.assertTrue(duty_flags.result_flagged(binary))

    def test_a_fresh_clean_result_is_not_flagged(self):
        self.assertFalse(duty_flags.flagged([self.result("pools: []\n")], NOW, [{"reasons": [], "warnings": []}]))

    def test_the_ticks_hang_evidence_flags_the_wake(self):
        clean = [self.result("pools: []\n")]
        for entry in ({"reasons": [{"code": "stall_likely"}]}, {"reasons": [{"code": "blocked"}]},
                      {"warnings": [{"code": "watch_miss"}]}, {"warnings": [{"code": "hang_batched"}]}):
            with self.subTest(entry=entry):
                self.assertTrue(duty_flags.flagged(clean, NOW, [{}, entry]))
        self.assertFalse(duty_flags.flagged(clean, NOW, [{"reasons": [{"code": "work_pending"}],
                                                          "warnings": [{"code": "pool_low"}]}]))
