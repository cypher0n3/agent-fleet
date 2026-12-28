"""Tests of the setup check's report helpers, host seams, and policy reader.

Cites R-SETUP-001, R-SETUP-003, R-SETUP-004, R-SETUP-010, R-FLEET-193.
"""

import sys
import unittest
from pathlib import Path

from .setup_support import FakeHost, SetupCase
from .support import load

report, probe, policy, context = load("setup_report"), load("setup_probe"), load("setup_policy"), load("setup_context")


class ReportTests(unittest.TestCase):
    """Items, steps, and the error block."""

    def test_an_item_outside_the_closed_lists_is_refused(self):
        with self.assertRaises(ValueError):
            report.item("nowhere", "x", "present", "d")
        with self.assertRaises(ValueError):
            report.item("herdr", "x", "fine", "d")

    def test_only_a_problem_carries_a_step(self):
        step = report.step("why", "q?", ["a", "b"])
        self.assertNotIn("step", report.item("herdr", "x", "present", "d", step))
        self.assertEqual(report.item("herdr", "x", "missing", "d", step)["step"], step)

    def test_letters_continue_with_double_letters_after_z(self):
        self.assertEqual([report.letter(index) for index in (0, 25, 26, 27, 51, 52)],
                         ["A", "Z", "AA", "AB", "AZ", "BA"])
        options = report.step("w", "q", [str(index) for index in range(28)])["options"]
        self.assertEqual(list(options)[-2:], ["AA", "AB"])

    def test_the_recommended_option_is_marked_and_none_marks_nothing(self):
        self.assertEqual(report.step("w", "q", ["a", "b"], 1)["options"], {"A": "a", "B": "b (recommended)"})
        self.assertEqual(report.step("w", "q", ["a"], None)["options"], {"A": "a"})

    def test_items_are_ordered_by_area_and_split_into_problems_and_fine_counts(self):
        items = [report.item("envoy", "e", "info", "d"), report.item("names", "n", "wrong", "d"),
                 report.item("herdr", "h", "present", "d"), report.item("herdr", "h2", "present", "d")]
        ordered = report.ordered(items)
        self.assertEqual([found["id"] for found in ordered], ["h", "h2", "n", "e"])
        shown, fine = report.split(ordered, False)
        self.assertEqual(([found["id"] for found in shown], fine), (["n"], {"present": 2, "info": 1}))
        self.assertEqual(len(report.split(ordered, True)[0]), 4)

    def test_the_error_block_counts_errors_checks_and_lines(self):
        items = [report.item("names", "a", "wrong", "one\ntwo"), report.item("names", "b", "missing", "three"),
                 report.item("envoy", "c", "info", "skipped")]
        self.assertEqual(report.error_block(items), "error: [names] a: one\n  two\nerror: [names] b: three\n"
                         "Summary: 2 errors in 1 checks; 3 error lines above\n")
        self.assertEqual(report.error_block([]), "Summary: 0 errors in 0 checks; 0 error lines above\n")


class ProbeTests(unittest.TestCase):
    """The real host seams, run against harmless commands."""

    def test_a_command_that_runs_returns_its_status_and_output(self):
        done = probe.run([sys.executable, "-c", "print('hi')"], 20, {})
        self.assertEqual((done.status, done.output.strip(), done.ok), (0, "hi", True))
        self.assertFalse(probe.run([sys.executable, "-c", "raise SystemExit(3)"], 20, {}).ok)

    def test_a_command_that_cannot_start_or_runs_too_long_has_no_status(self):
        missing = probe.run(["/nonexistent/command"], 5, {})
        self.assertIsNone(missing.status)
        slow = probe.run([sys.executable, "-c", "import time; time.sleep(30)"], 0.3, {})
        self.assertIsNone(slow.status)
        self.assertIn("did not finish", slow.output)

    def test_find_searches_the_path_of_the_environment(self):
        folder = str(Path(sys.executable).parent)
        self.assertEqual(probe.find(Path(sys.executable).name, {"PATH": folder}),
                         str(Path(folder) / Path(sys.executable).name))
        self.assertIsNone(probe.find("no-such-command-here", {"PATH": folder}))

    def test_the_default_host_names_a_system(self):
        self.assertIsInstance(probe.Host().system(), str)


class PolicyTests(SetupCase):
    """The read-only look at the policy file."""

    def context_for(self, fleet="demo"):
        """Return a context for the scratch work root."""
        config = self.config.__class__(self.dir, None, fleet, {})
        return context.Context(config, self.env, FakeHost().host, False)

    def write(self, text, fleet="demo"):
        """Write the policy of a fleet under the per-user folder."""
        file = self.dir / "xdg" / "agent-fleet" / "fleets" / fleet / "policy.yaml"
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(text, encoding="utf-8")

    def test_no_fleet_or_no_file_is_no_policy_and_no_reason(self):
        self.assertEqual(policy.read(self.context_for(None)), (None, None))
        self.assertEqual(policy.read(self.context_for()), (None, None))

    def test_a_policy_that_cannot_be_read_gives_the_reason(self):
        self.write("a: [unclosed\n")
        body, reason = policy.read(self.context_for())
        self.assertIsNone(body)
        self.assertIn("cannot be read", reason)
        self.write("- a\n- b\n")
        self.assertIn("not a mapping", policy.read(self.context_for())[1])

    def test_captains_and_the_acting_admiral(self):
        self.assertEqual(policy.captains({"captains": "x"}), [])
        self.assertEqual(policy.captains({"captains": [{"name": "a"}, 3]}), [{"name": "a"}])
        acting = {"work_area": "/w", "workspace_id": "w1", "worker_workspace_id": "w2"}
        self.assertEqual(policy.acting_admiral({"admiral": acting}), acting)
        self.assertIsNone(policy.acting_admiral({"admiral": acting, "captains": [{"name": "a"}]}))
        self.assertIsNone(policy.acting_admiral({"admiral": {"work_area": "/w"}}))
        self.assertIsNone(policy.acting_admiral({}))

    def test_worker_workspaces_come_from_captains_whose_work_area_is_the_work_root(self):
        body = {"captains": [{"work_area": str(self.dir), "worker_workspace_id": "w2"},
                             {"work_area": "/elsewhere", "worker_workspace_id": "w9"},
                             {"work_area": str(self.dir)}]}
        self.assertEqual(policy.worker_workspaces(body, self.dir), {"w2"})
        acting = {"admiral": {"work_area": str(self.dir), "workspace_id": "w1", "worker_workspace_id": "w5"}}
        self.assertEqual(policy.worker_workspaces(acting, self.dir), {"w5"})
        self.assertFalse(policy.same_folder(3, self.dir))

    def test_declared_pools(self):
        self.assertTrue(policy.declares_pools({"budget": {"pools": [{"name": "p"}]}}))
        self.assertFalse(policy.declares_pools({"budget": {"pools": []}}))
        self.assertFalse(policy.declares_pools({"budget": 3}))
        self.assertFalse(policy.declares_pools({}))


if __name__ == "__main__":
    unittest.main()
