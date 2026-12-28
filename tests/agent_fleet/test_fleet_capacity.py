"""Tests of the fleet's capacity as the daemon asks for it: full, and the level against the minimum working agents.

Cite docs/specs/backend-capacity.md#full-fleets, #minimum-working-agents, R-FLEET-149, R-FLEET-150.
"""

from unittest import mock

from agent_fleet_lib import fleet_config

from .backend_support import BackendCase, seat
from .support import load

fleet_capacity = load("fleet_capacity")
escalation_ports = load("escalation_ports")

AGENTS = {"Captain": {"tui": "claude", "backend": "example-cloud"}, "a": {"tui": "claude", "backend": "gpu-a"},
          "b": {"tui": "claude", "backend": "gpu-a"}, "c": {"tui": "claude", "backend": "gpu-a"},
          "d": {"tui": "claude", "backend": "example-cloud"}, "e": {"tui": "claude", "backend": "example-cloud"}}


def working(*names):
    """Return a working seat for each name."""
    return [seat(name, status="working") for name in names]


class CapacityCase(BackendCase):
    """Fleet `alpha` with a captain, five workers, a registry, and a herdr listing the test sets."""

    def setUp(self):
        super().setUp()
        self.policy()
        self.live = []
        self.config = fleet_config.FleetConfig(self.dir, None, "alpha", {"agents": AGENTS})
        self.capacity = fleet_capacity.LiveCapacity(self.env, self.config, self.clock, lambda: self.live)


class FullTests(CapacityCase):
    """A fleet is full when every backend it uses has no spare thread."""

    def test_every_thread_taken_is_full_and_the_level_says_so(self):
        self.live = working("Captain", "a", "b", "c", "d", "e")
        self.assertEqual((self.capacity.full(), self.capacity.level("Captain")), (True, "full"))

    def test_a_spare_thread_is_not_full(self):
        self.live = working("Captain", "b", "c", "d", "e")
        self.assertFalse(self.capacity.full())

    def test_a_listing_or_a_registry_that_cannot_be_read_is_never_full(self):
        self.live = None
        self.assertEqual((self.capacity.full(), self.capacity.level("Captain")), (False, "below"))
        self.live = working("Captain", "a", "b", "c", "d", "e")
        self.registry_path.unlink()
        self.assertEqual((self.capacity.full(), self.capacity.level("Captain")), (False, "below"))

    def test_the_herdr_listing_is_read_through_the_herdr_skill_unless_a_listing_is_given(self):
        capacity = fleet_capacity.LiveCapacity(self.env, self.config, self.clock)
        with mock.patch.object(fleet_capacity.backend_live, "seats", return_value=[]) as seats:
            self.assertFalse(capacity.full())
        seats.assert_called_once_with(self.env)


class LevelTests(CapacityCase):
    """Where the fleet stands on `gates.min_other_agents_working`."""

    def test_working_workers_at_the_minimum_is_minimum_and_under_it_is_below(self):
        self.live = [*working("a"), seat("b")]
        self.assertEqual(self.capacity.level("Captain"), "minimum")
        self.live = [seat("a"), seat("b")]
        self.assertEqual(self.capacity.level("Captain"), "below")

    def test_the_captain_alone_working_does_not_count_as_a_worker(self):
        self.live = working("Captain")
        self.assertEqual(self.capacity.level("Captain"), "below")

    def test_the_policys_minimum_is_the_floor(self):
        self.policy(text=policy_with_minimum(2))
        self.live = working("a")
        self.assertEqual(self.capacity.level("Captain"), "below")
        self.live = working("a", "b")
        self.assertEqual(self.capacity.level("Captain"), "minimum")

    def test_a_listing_that_cannot_be_read_leaves_the_working_count_unknown_and_the_level_below(self):
        self.live = None
        self.assertEqual(self.capacity.level("Captain"), "below")


class SectionTests(CapacityCase):
    """The wake's `Backends:` section, from one reading."""

    def test_the_section_lists_the_working_line_and_a_line_for_each_backend_with_a_limit(self):
        self.live = working("a", "d")
        lines = self.capacity.section()
        self.assertTrue(lines[0].startswith("Working agents"))
        self.assertTrue(any(line.lstrip().startswith("gpu-a:") for line in lines))
        self.assertTrue(any(line.lstrip().startswith("example-cloud:") for line in lines))

    def test_the_load_of_a_local_backend_is_read_with_the_policys_timeout(self):
        self.live = []
        with mock.patch.object(fleet_capacity.backend_load, "read", return_value=fleet_capacity.backend_load.Load(
                in_flight=2)) as read:
            lines = self.capacity.section()
        self.assertEqual(read.call_args.args[0]["name"], "gpu-a")
        self.assertTrue(any("load 2 of" in line for line in lines))

    def test_a_registry_that_cannot_be_read_gives_no_section_and_a_listing_that_cannot_gives_unknowns(self):
        self.live = None
        self.assertIn("agents unknown", self.capacity.section()[2])
        self.registry_path.unlink()
        self.assertIsNone(self.capacity.section())


class EvidenceLevelTests(CapacityCase):
    """The no-idle check reads the level through the daemon's evidence port."""

    def test_the_evidence_level_is_the_capacitys_and_below_without_one(self):
        self.live = working("Captain", "a", "b", "c", "d", "e")
        evidence = escalation_ports.TodosEvidence(None, None, {}, capacity=self.capacity)
        self.assertEqual(evidence.level("Captain"), "full")
        self.assertEqual(escalation_ports.TodosEvidence(None, None, {}).level("Captain"), "below")


def policy_with_minimum(count):
    """Return the alpha policy text with `gates.min_other_agents_working` set."""
    return ("schema: 1\nkind: agent-fleet-policy\ncaptains:\n  - name: Captain\nquartermaster:\n  name: Bond\n"
            f"gates:\n  min_other_agents_working: {count}\n")
