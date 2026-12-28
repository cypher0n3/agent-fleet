"""Tests of the output shaping helpers: cap, triage, and summary.

Cites R-OUT-004, R-OUT-005, R-OUT-009, R-FLEET-178, R-FLEET-179.
"""

import unittest

from agent_fleet_lib import output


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
