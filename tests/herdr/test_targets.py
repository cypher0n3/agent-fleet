"""Tests of finding the agent a message is for.

Cites R-FLEET-005 (liveness is read from `herdr agent list` each time), R-PEER-012 (names match without regard to
case), R-ROLE-019 (across fleets the target is `name@fleet`), R-STATE-018 (the reasons `target_missing`,
`no_agents_found`, `own_pane`, `wrong_kind`, `ambiguous_target`, and `target_error`).
"""

from agent_fleet_lib.errors import FleetError
from herdr_lib import targets

from .support import HerdrCase, agent, write_fleet


class ResolveTests(HerdrCase):
    """targets.resolve."""

    def code(self, requested, expect_kind=None, external=False):
        """Return the code resolve raises, or the Found it returns."""
        try:
            return targets.resolve(self.ctx, requested, expect_kind, external)
        except FleetError as error:
            return error.code

    def test_a_name_and_a_pane_id_find_the_agent_without_regard_to_case(self):
        for requested in ("worker", "WORKER", "w1:p2"):
            self.assertEqual(self.code(requested), targets.Found("w1:p2", "worker", "claude"), requested)

    def test_no_agents_is_its_own_reason_and_an_unknown_name_is_target_missing(self):
        self.herdr.agents = []
        self.assertEqual(self.code("worker"), "no_agents_found")
        self.herdr.agents = [agent()]
        self.assertEqual(self.code("nobody"), "target_missing")

    def test_two_agents_with_one_name_are_ambiguous_and_the_error_lists_the_panes(self):
        self.herdr.agents = [agent("w1:p2"), agent("w2:p3")]
        with self.assertRaises(FleetError) as caught:
            targets.resolve(self.ctx, "worker", None)
        self.assertEqual(caught.exception.code, "ambiguous_target")
        self.assertEqual(caught.exception.record()["candidates"], ["w1:p2", "w2:p3"])
        self.assertEqual(self.code("w2:p3"), targets.Found("w2:p3", "worker", "claude"))

    def test_the_callers_own_pane_is_refused_unless_it_is_an_external_caller(self):
        self.herdr.agents = [agent("w1:p1", "me")]
        self.assertEqual(self.code("me"), "own_pane")
        self.assertEqual(self.code("me", external=True).pane, "w1:p1")

    def test_an_expected_kind_must_match(self):
        self.assertEqual(self.code("worker", "claude").kind, "claude")
        self.assertEqual(self.code("worker", "codex"), "wrong_kind")

    def test_the_kind_falls_back_to_the_agent_session(self):
        row = agent()
        del row["agent"]
        row["agent_session"] = {"agent": "pi"}
        self.herdr.agents = [row]
        self.assertEqual(self.code("worker").kind, "pi")
        self.herdr.agents = [{"pane_id": "w1:p2"}]
        self.assertEqual(self.code("w1:p2"), targets.Found("w1:p2", "", ""))

    def test_a_row_without_a_pane_id_is_never_matched(self):
        self.herdr.agents = [{"name": "worker"}]
        self.assertEqual(self.code("worker"), "target_missing")

    def test_a_malformed_qualified_name_is_a_target_error(self):
        for requested in ("worker@", "@demo", "a@b@c"):
            self.assertEqual(self.code(requested), "target_error", requested)

    def test_a_qualified_name_finds_the_agent_in_the_workspace_labelled_with_the_fleet(self):
        self.assertEqual(self.code("worker@demo").pane, "w1:p2")
        self.assertEqual(self.code("worker@other"), "target_missing")
        self.herdr.workspaces = [{"id": "w1", "name": "Demo"}]
        self.assertEqual(self.code("worker@demo").pane, "w1:p2")

    def test_a_qualified_name_in_the_configured_fleet_finds_the_agent_in_its_home_first(self):
        write_fleet(self)
        home = str(self.root / "agents" / "Worker")
        self.herdr.agents = [agent("w1:p2", "worker", cwd="/elsewhere"), agent("w2:p3", "worker", cwd=home)]
        self.assertEqual(self.code("worker@demo").pane, "w2:p3")
        self.herdr.agents = [agent("w1:p2", "worker", cwd="/elsewhere"), agent("w2:p3", "worker")]
        self.assertEqual(self.code("worker@demo").pane, "w1:p2")
        self.assertEqual(self.code("nobody@demo"), "target_missing")

    def test_an_agent_with_no_working_folder_is_not_in_a_home_so_the_workspace_label_decides(self):
        write_fleet(self)
        self.herdr.agents = [agent("w1:p2", "worker"), agent("w2:p3", "worker")]
        self.assertEqual(self.code("worker@demo").pane, "w1:p2")


if __name__ == "__main__":
    import unittest
    unittest.main()
