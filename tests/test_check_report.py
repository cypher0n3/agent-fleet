"""Tests of the error collector and the output shaping helpers.

Cites R-META-013, R-SETUP-004, R-OUT-004, R-OUT-005, R-OUT-009, R-FLEET-178, R-FLEET-179.
"""

import io
import unittest

from agent_fleet_lib import check_report, output


class CollectorTests(unittest.TestCase):
    """The collector prints every error and one summary line, last."""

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
        self.assertEqual(collector.error_lines, 4)

    def test_an_empty_message_still_prints_one_line(self):
        collector = check_report.Collector()
        collector.error("", "x")
        self.assertEqual(collector.lines(), ["error: [x] "])


class OutputTests(unittest.TestCase):
    """cap, triage, and summary."""

    def test_cap_cuts_after_twenty_and_points_at_the_remedy(self):
        self.assertEqual(output.cap(list(range(20)), False), {"items": list(range(20))})
        cut = output.cap(list(range(25)), False, "todos.yaml")
        self.assertEqual((len(cut["items"]), cut["left_out"], cut["source"]), (20, 5, "todos.yaml"))
        self.assertEqual(cut["remedies"][0]["command"], ["--all"])
        self.assertNotIn("source", output.cap(list(range(25)), False))
        self.assertEqual(len(output.cap(list(range(25)), True)["items"]), 25)

    def test_triage_shows_every_problem_and_counts_the_fine_items_in_first_seen_order(self):
        items = [("a", "ok"), ("b", "bad"), ("c", "info"), ("d", "ok")]
        args = (lambda item: item[1] == "bad", lambda item: item[1])
        self.assertEqual(output.triage(items, *args, False), ([("b", "bad")], {"ok": 2, "info": 1}))
        self.assertEqual(len(output.triage(items, *args, True)[0]), 4)

    def test_summary_adds_hidden_only_when_something_is_hidden(self):
        self.assertEqual(output.summary("t", {"a": 1}), {"text": "t", "counts": {"a": 1}})
        self.assertEqual(output.summary("t", {}, 3)["hidden"], 3)


if __name__ == "__main__":
    unittest.main()
