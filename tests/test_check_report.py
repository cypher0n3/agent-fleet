"""Tests of the shared check report.

Cites R-META-013, R-OUT-016, R-SETUP-004.
"""

import io
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from agent_fleet_lib import check_report

TICKS = iter(range(0, 1000))


def ticking():
    """Return a clock that moves one second at each reading."""
    counter = iter(range(1000))
    return lambda: float(next(counter))


class CollectorTests(unittest.TestCase):
    """Errors and warnings are collected, counted, and printed in the tail form."""

    def test_a_clean_run_prints_the_one_form_of_the_summary_and_exits_zero(self):
        out = io.StringIO()
        self.assertEqual(check_report.Collector().finish(out), 0)
        self.assertEqual(out.getvalue(), "Summary: 0 errors in 0 checks; 0 error lines above\n")

    def test_errors_count_by_check_and_by_line_and_exit_one(self):
        collector = check_report.Collector()
        collector.warning("careful")
        collector.error("one\ntwo", "lint")
        collector.error("three", "lint")
        collector.error("four")
        out = io.StringIO()
        self.assertEqual(collector.finish(out), 1)
        self.assertEqual(out.getvalue(), "warning: careful\nerror: [lint] one\n  two\nerror: [lint] three\n"
                         "error: [(unnamed)] four\nSummary: 3 errors in 2 checks; 4 error lines above\n")
        self.assertEqual(len(collector.error_lines()), 4)

    def test_an_empty_message_still_prints_one_line(self):
        collector = check_report.Collector()
        collector.error("", "x")
        self.assertEqual(collector.error_lines(), ["error: [x] "])

    def test_a_clean_report_has_one_summary_line(self):
        found = check_report.Collector()
        self.assertEqual(found.text(), "Summary: 0 errors in 0 checks; 0 error lines above\n")
        self.assertEqual(found.status(), 0)
        self.assertEqual(found.document(), {"checks": [], "warnings": [],
                                            "summary": {"errors": 0, "checks": 0, "error_lines": 0}})

    def test_errors_count_by_check_and_each_line_of_a_long_error_counts(self):
        found = check_report.Collector()
        found.warning("slow")
        found.error("first", "lint")
        found.error("second\nmore\nand more", "lint")
        found.error("third")
        self.assertEqual(found.text().splitlines(), [
            "warning: slow", "error: [lint] first", "error: [lint] second", "  more", "  and more",
            "error: [(unnamed)] third", "Summary: 3 errors in 2 checks; 5 error lines above"])
        self.assertEqual((found.status(), found.document()["warnings"]), (1, [{"message": "slow"}]))
        tail = found.text().splitlines()[-(found.summary()["error_lines"] + 1):]
        self.assertEqual(tail[0], "error: [lint] first")


class RunTests(unittest.TestCase):
    """A command runs without a shell, and a failure is an error with its output."""

    def setUp(self):
        self.collector = check_report.Collector(ticking())
        self.folder = Path(tempfile.gettempdir())

    def run_python(self, code, **kwargs):
        """Run a Python one-liner as a check."""
        return self.collector.run_command("py", [sys.executable, "-c", code], self.folder, **kwargs)

    def test_an_ok_command_is_a_check_with_no_error(self):
        check = self.run_python("print('fine')")
        self.assertEqual((check["status"], check["exit_code"], check["output_tail"], check["duration_seconds"]),
                         ("ok", 0, ["fine"], 1.0))
        self.assertEqual(self.collector.errors, [])

    def test_a_failing_command_keeps_the_last_lines_of_its_output(self):
        check = self.run_python("import sys\nprint('\\n'.join(str(n) for n in range(30)))\nsys.exit(3)")
        self.assertEqual((check["status"], check["exit_code"], len(check["output_tail"])), ("failed", 3, 20))
        self.assertEqual(self.collector.errors[0][0], "py")
        self.assertTrue(self.collector.errors[0][1].startswith("failed (exit 3)\n10\n"))

    def test_a_command_that_runs_too_long_is_a_timeout(self):
        check = self.run_python("import time\nprint('x', flush=True)\ntime.sleep(5)", timeout=0.5)
        self.assertEqual((check["status"], check["exit_code"]), ("timeout", -1))
        self.assertIn("timed out after 0.5 seconds", check["output_tail"][0])

    def test_a_command_that_will_not_start_is_an_error(self):
        check = self.collector.run_command("gone", ["/no/such/program"], self.folder)
        self.assertEqual((check["status"], check["exit_code"]), ("error", -1))
        self.assertIn("cannot run", check["output_tail"][0])

    def test_a_timeout_without_output_is_still_reported(self):
        expired = __import__("subprocess").TimeoutExpired(["x"], 1)
        with mock.patch.object(check_report.subprocess, "run", side_effect=expired):
            check = self.collector.run_command("slow", ["x"], self.folder, timeout=1)
        self.assertEqual(check["output_tail"], ["timed out after 1 seconds"])


if __name__ == "__main__":
    unittest.main()
