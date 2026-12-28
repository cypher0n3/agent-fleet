"""Tests of the backend allocation of a seat start.

Cite docs/specs/backend-capacity.md#allocation-at-seat-start, R-FLEET-194, R-FLEET-195, R-FLEET-052.
"""

from unittest import mock

from agent_fleet_lib import fleet_config
from agent_fleet_lib.errors import FleetError

from .budget_support import START
from .backend_support import REGISTRY, BackendCase, backend_seats, backend_start, read_yaml, seat
from .support import load

budget_seat_start = load("budget_seat_start")
state_paths = load("state_paths")

AGENTS = {"new": {"tui": "claude", "backend": "gpu-a"},
          "pick": {"tui": "claude", "backend": ["gpu-a", "example-cloud"]},
          "kind": {"tui": "grok"}, "plain": {"tui": "pi"}, "ghost": {"tui": "claude", "backend": "ghost"},
          "g1": {"tui": "claude", "backend": "gpu-a"}, "g2": {"tui": "claude", "backend": "gpu-a"},
          "g3": {"tui": "claude", "backend": "gpu-a"}, "c1": {"tui": "claude", "backend": "example-cloud"},
          "unlisted": {"tui": "claude"}}


class StartCase(BackendCase):
    """A host with one policy and a way to start an agent."""

    def setUp(self):
        super().setUp()
        self.policy()
        self.live = []

    def config(self, agents=None):
        """Return the running fleet's configuration."""
        return fleet_config.FleetConfig(self.dir, None, "alpha", {"agents": agents or AGENTS})

    def start(self, key, over=False, env=None, live="self"):
        """Run the allocation check for one agent."""
        return backend_start.check(self.config(), env or self.env, key, {"over_allocation": over},
                                   lambda: self.live if live == "self" else live, self.clock)

    def refused(self, key, **kwargs):
        """Return the refusal of a start."""
        with self.assertRaises(FleetError) as caught:
            self.start(key, **kwargs)
        self.assertEqual((caught.exception.code, caught.exception.exit_code), ("allocation_refused", 14))
        return caught.exception


class Choosing(StartCase):
    """Which backend an agent starts on."""

    def test_an_entry_with_one_backend_starts_there_when_there_is_room(self):
        self.assertEqual(self.start("new").backend, "gpu-a")

    def test_the_backend_with_the_most_room_wins(self):
        self.live = [seat("g1"), seat("g2")]
        self.assertEqual(self.start("pick").backend, "example-cloud")

    def test_a_tie_in_room_goes_to_the_backend_with_more_room_across_all_fleets(self):
        self.assertEqual(self.start("pick").backend, "example-cloud")

    def test_a_tie_in_both_goes_to_the_first_listed(self):
        self.registry_path.write_text(REGISTRY.replace("    lanes: 6\n    status: available\n    notes",
                                                       "    lanes: 4\n    status: available\n    notes"),
                                      encoding="utf-8")
        self.assertEqual(self.start("pick").backend, "gpu-a")

    def test_an_entry_with_no_backend_uses_the_one_cloud_entry_that_lists_its_tui_unchecked_without_a_limit(self):
        start = self.start("kind")
        self.assertEqual((start.backend, start.over_allocation), ("spare-cloud", False))

    def test_an_entry_with_no_backend_and_no_listing_cloud_entry_is_not_checked(self):
        self.assertEqual(self.start("plain"), backend_start.Start(None, ()))

    def test_several_cloud_entries_listing_the_tui_refuse_the_start_with_that_reason(self):
        self.registry_path.write_text(REGISTRY.replace("tuis: [grok]", "tuis: [claude]"), encoding="utf-8")
        error = self.refused("unlisted")
        self.assertIn("several cloud backends", error.message)
        self.assertIn("name the backend", error.message)

    def test_an_unknown_backend_name_is_not_checked_and_is_a_warning(self):
        unknown = ({"code": "backend_unknown", "backend": "ghost"},)
        self.assertEqual(self.start("ghost"), backend_start.Start(None, unknown))

    def test_a_backend_that_is_not_available_is_skipped_and_named_in_the_refusal(self):
        away = REGISTRY.replace("    lanes: 4\n    status: available",
                                "    lanes: 4\n    status: reserved\n    reserved_for: beta")
        self.registry_path.write_text(away, encoding="utf-8")
        error = self.refused("new")
        self.assertEqual(error.details["backends"][0]["status"], "reserved")


class Refusing(StartCase):
    """No room, and what the refusal says."""

    def setUp(self):
        super().setUp()
        self.live = [seat("g1"), seat("g2"), seat("g3")]

    def test_no_room_refuses_with_each_backends_allocation_and_the_quartermaster(self):
        error = self.refused("new")
        self.assertEqual(error.details["backends"], [{"backend": "gpu-a", "status": "available", "allocation": 3,
                                                      "live": 3}])
        self.assertEqual(error.details["quartermaster"], "Bond")
        self.assertEqual(error.remedies[0]["label"], "ask Bond")
        self.assertIn("--over-allocation", error.remedies[1]["label"])

    def test_without_a_role_holder_the_remedy_asks_the_operator(self):
        self.policy("alpha", "schema: 1\nkind: agent-fleet-policy\n")
        self.assertEqual(self.refused("new").remedies[0]["label"], "ask the operator")

    def test_a_relaunch_does_not_count_the_agents_own_seat(self):
        self.assertEqual(self.start("g1").backend, "gpu-a")

    def test_the_operator_may_start_over_the_allocation_and_the_event_is_recorded(self):
        start = self.start("new", over=True)
        self.assertEqual((start.backend, start.over_allocation), ("gpu-a", True))
        log = read_yaml(state_paths.event_log_file(self.env, "alpha"))
        self.assertEqual((log["events"][-1]["event"], log["events"][-1]["data"]),
                         ("over_allocation", {"fleet": "alpha", "agent": "new", "backend": "gpu-a"}))

    def test_a_flag_that_is_not_needed_records_nothing(self):
        self.live = []
        self.assertFalse(self.start("new", over=True).over_allocation)

    def test_a_pane_caller_may_not_pass_over_allocation(self):
        with self.assertRaises(FleetError) as caught:
            self.start("new", over=True, env={**self.env, "HERDR_PANE_ID": "p1"})
        self.assertEqual(caught.exception.code, "allocation_refused")

    def test_over_allocation_does_not_clear_a_refusal_that_names_no_backend(self):
        self.registry_path.write_text(REGISTRY.replace("tuis: [grok]", "tuis: [claude]"), encoding="utf-8")
        with self.assertRaises(FleetError) as caught:
            self.start("unlisted", over=True)
        self.assertIn("several cloud backends", caught.exception.message)

    def test_over_allocation_cannot_use_a_backend_that_is_not_available(self):
        self.registry_path.write_text(REGISTRY.replace("    lanes: 4\n    status: available",
                                                       "    lanes: 4\n    status: reserved\n    reserved_for: beta"),
                                      encoding="utf-8")
        self.refused("new", over=True)


class Unreadable(StartCase):
    """The registry or herdr cannot be read."""

    def test_an_unreadable_registry_refuses_an_entry_that_names_a_backend(self):
        self.registry_path.write_text("nonsense: [\n", encoding="utf-8")
        self.assertIn("registry cannot be read", self.refused("new").message)

    def test_a_broken_registry_warns_and_does_not_stop_an_entry_that_names_none(self):
        self.registry_path.write_text("nonsense: [\n", encoding="utf-8")
        start = self.start("plain")
        self.assertEqual((start.backend, start.warnings[0]["code"]), (None, "registry_unreadable"))

    def test_no_registry_file_is_silent_for_an_entry_that_names_none(self):
        self.registry_path.unlink()
        start = self.start("plain")
        self.assertEqual((start.backend, start.warnings), (None, ()))

    def test_an_unreadable_herdr_listing_refuses_a_start_that_would_be_checked(self):
        self.assertIn("herdr listing", self.refused("new", live=None).message)

    def test_a_bad_policy_is_policy_invalid(self):
        self.policy("alpha", "gates: 3\n")
        with self.assertRaises(FleetError) as caught:
            self.start("new")
        self.assertEqual(caught.exception.code, "policy_invalid")


class Recording(StartCase):
    """The chosen backend is recorded once the start went through."""

    def test_a_start_is_recorded_and_no_check_records_nothing(self):
        backend_start.record(self.env, "alpha", "new", backend_start.Start("gpu-a"), START)
        backend_start.record(self.env, "alpha", "plain", backend_start.Start(None), START)
        rows = read_yaml(backend_seats.seats_path(self.env))["seats"]
        self.assertEqual([(row["agent"], row["backend"]) for row in rows], [("new", "gpu-a")])

    def test_seven_agents_on_a_list_of_backends_fill_three_and_two_and_the_sixth_is_refused(self):
        self.registry_path.write_text(REGISTRY.replace("        agents: 3\n", "        agents: 2\n"), encoding="utf-8")
        names = [f"s{number}" for number in range(1, 8)]
        agents = {name: {"tui": "claude", "backend": ["gpu-a", "example-cloud"]} for name in names}
        chosen, refused = [], []
        for name in names:
            try:
                start = backend_start.check(self.config(agents), self.env, name, {},
                                            lambda: [seat(item) for item in chosen], self.clock)
            except FleetError as error:
                refused.append((name, error.code))
                continue
            backend_start.record(self.env, "alpha", name, start, START)
            chosen.append(name)
        self.assertEqual(refused, [("s6", "allocation_refused"), ("s7", "allocation_refused")])
        rows = read_yaml(backend_seats.seats_path(self.env))["seats"]
        self.assertEqual(sorted(row["backend"] for row in rows), ["example-cloud"] * 2 + ["gpu-a"] * 3)

    def test_a_dry_run_records_no_over_allocation_event(self):
        self.live = [seat("g1"), seat("g2"), seat("g3")]
        start = backend_start.check(self.config(), self.env, "new", {"over_allocation": True, "dry_run": True},
                                    lambda: self.live, self.clock)
        self.assertTrue(start.over_allocation)
        self.assertFalse(state_paths.event_log_file(self.env, "alpha").exists())

    def test_a_recorded_backend_is_what_a_later_count_uses(self):
        backend_start.record(self.env, "alpha", "pick", backend_start.Start("example-cloud"), START)
        self.live = [seat("pick")]
        rows = backend_seats.read_seats(self.env, self.live)
        self.assertEqual(backend_seats.recorded(rows, "alpha", "pick"), "example-cloud")


class SeatStartWiring(StartCase):
    """The seat start of the budget runs the allocation check after the budget check."""

    def seat_start(self, key, live="self", over=False):
        """Run the seat start the way a launch does."""
        listing = None if live is None else (lambda: self.live if live == "self" else live)
        return budget_seat_start.check(self.config(), self.env, key, {"over_allocation": over}, self.clock,
                                       listing).warnings

    def test_a_start_with_room_passes_with_no_warnings(self):
        self.assertEqual(self.seat_start("new"), ())

    def test_a_start_with_no_room_is_refused_by_the_allocation_check(self):
        self.live = [seat(f"g{n}", status="working") for n in (1, 2, 3)]
        with self.assertRaises(FleetError) as caught:
            self.seat_start("new")
        self.assertEqual(caught.exception.code, "allocation_refused")

    def test_the_warnings_of_the_allocation_check_are_returned(self):
        self.registry_path.write_text("nonsense: [\n", encoding="utf-8")
        self.assertEqual(self.seat_start("plain")[0]["code"], "registry_unreadable")

    def test_the_herdr_skill_reads_the_listing_when_none_is_given(self):
        with mock.patch.object(budget_seat_start.backend_live, "seats", return_value=[]) as seats:
            self.assertEqual(self.seat_start("new", live=None), ())
        seats.assert_called_once_with(self.env)
