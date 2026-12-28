"""Tests of backend capacity: seat placement, counting, spare threads, and full fleets.

Cite docs/specs/backend-capacity.md#counting-use, #seats-with-no-entry, #full-fleets, R-FLEET-052, R-FLEET-145,
R-FLEET-150, R-FLEET-220.
"""

import re

from .backend_support import ALPHA_AGENTS, REGISTRY, BackendCase, backend_capacity, seat

capacity = backend_capacity
FULL_AGENTS = {"Captain": {"tui": "claude", "backend": "example-cloud"}, "a": {"tui": "claude", "backend": "gpu-a"},
               "b": {"tui": "claude", "backend": "gpu-a"}, "c": {"tui": "claude", "backend": "gpu-a"},
               "d": {"tui": "claude", "backend": "example-cloud"}, "e": {"tui": "claude", "backend": "example-cloud"}}


def working(*names):
    """Return a working seat for each name."""
    return [seat(name, status="working") for name in names]


class SeatBackends(BackendCase):
    """The backend a seat counts on (R-FLEET-052)."""

    def test_the_rules_in_order(self):
        registry = self.registry()
        pick = capacity.seat_backend
        self.assertEqual(pick(registry, {"backend": "gpu-a"}, "claude", None), "gpu-a")
        self.assertEqual(pick(registry, {"backend": "gpu-a"}, "claude", "example-cloud"), "example-cloud")
        self.assertEqual(pick(registry, {"backend": "gpu-a"}, "claude", "removed"), "gpu-a")
        self.assertEqual(pick(registry, {"tui": "claude"}, None, None), "example-cloud")
        self.assertEqual(pick(registry, None, "grok", None), "spare-cloud")
        self.assertEqual(pick(registry, {"backend": ["gpu-a", "example-cloud"], "tui": "grok"}, None, None),
                         "spare-cloud")
        self.assertEqual(pick(registry, {"backend": "ghost", "tui": "claude"}, "claude", None), "unassigned")
        self.assertEqual(pick(registry, None, "pi", None), "unassigned")

    def test_two_cloud_entries_listing_one_tui_are_unassigned(self):
        self.registry_path.write_text(REGISTRY.replace("tuis: [grok]", "tuis: [claude]"), encoding="utf-8")
        self.assertEqual(capacity.seat_backend(self.registry(), {"tui": "claude"}, None, None), "unassigned")


class Counting(BackendCase):
    """One working agent is one thread, idle agents use none, and unreadable values stay unknown."""

    def live(self):
        """Return the seats of the example fleet."""
        return [seat("Captain"), seat("worker1", status="working"), seat("worker2", status="working"),
                seat("WORKER3")]

    def test_use_by_backend(self):
        use = capacity.use_of(self.snapshot(self.live()), "alpha")
        self.assertEqual({name: (item.agents, item.working) for name, item in use.items()},
                         {"example-cloud": (2, 1), "gpu-a": (1, 1), "spare-cloud": (1, 0)})

    def test_a_recorded_backend_wins_for_a_multi_backend_agent(self):
        agents = {**ALPHA_AGENTS, "worker2": {"tui": "claude", "backend": ["gpu-a", "example-cloud"]}}
        rows = [{"fleet": "alpha", "agent": "worker2", "backend": "gpu-a", "started_at": "x"}]
        snap = self.snapshot(self.live(), (self.view(agents=agents),), recorded=rows)
        self.assertEqual({name: item.agents for name, item in capacity.use_of(snap, "alpha").items()},
                         {"example-cloud": 1, "gpu-a": 2, "spare-cloud": 1})

    def test_a_seat_held_by_another_fleet_is_not_counted(self):
        live = self.live()
        snap = self.snapshot(live, owners={item.pane: "beta" for item in live})
        self.assertEqual(capacity.use_of(snap, "alpha"), {})

    def test_an_unreadable_herdr_counts_nothing(self):
        self.assertEqual(capacity.use_of(self.snapshot(None), "alpha"), {})

    def test_a_seat_with_no_entry_counts_by_its_tui(self):
        snap = self.snapshot([seat("temp1", tui="grok")])
        self.assertEqual(list(capacity.use_of(snap, "alpha")), ["spare-cloud"])

    def test_the_host_use_adds_every_fleet(self):
        fleets = (self.view(), self.view("beta", {"x": {"tui": "claude", "backend": "gpu-a"}}))
        live = [seat("worker1", status="working"), seat("x", status="working")]
        snap = self.snapshot(live, fleets, {live[0].pane: "alpha", live[1].pane: "beta"})
        total = capacity.host_use(snap)["gpu-a"]
        self.assertEqual((total.agents, total.working), (2, 2))

    def test_spare_is_the_limit_less_working_never_below_zero_and_unknown_when_unreadable(self):
        self.assertEqual([capacity.spare_of(3, 1), capacity.spare_of(1, 3), capacity.spare_of(2, None),
                          capacity.spare_of(None, 1)], [2, 0, "unknown", None])

    def test_the_limit_follows_the_first_holder_that_has_one(self):
        fleets = (self.view(holders=("host-1", "alpha")),)
        self.assertEqual(capacity.limit_of(self.snapshot([], fleets), "alpha", "gpu-a")["lanes"], 3)
        self.assertIsNone(capacity.limit_of(self.snapshot([]), "alpha", "spare-cloud"))
        self.assertIsNone(capacity.limit_of(self.snapshot([]), "alpha", "ghost"))


class Placement(BackendCase):
    """Which fleet holds a seat that no fleet names (`seat_owner.place`)."""

    def place(self, live, fleets=None, temp=(), scopes=None, recorded=()):
        """Place the live seats."""
        fleets = fleets or (self.view(), self.view("beta", {"y": {"tui": "claude"}}))
        return capacity.place(fleets, live, None if temp is None else list(temp), scopes or {}, list(recorded))

    def test_a_named_seat_belongs_to_the_fleet_that_names_it(self):
        found = self.place([seat("worker1"), seat("Y")])
        self.assertEqual(found.owners, {"p-worker1": "alpha", "p-Y": "beta"})
        self.assertEqual(found.warnings, ())

    def test_a_seat_named_only_by_the_seats_record_belongs_to_its_fleet(self):
        rows = [{"fleet": "beta", "agent": "elsewhere", "backend": "gpu-a", "started_at": "x"}]
        self.assertEqual(self.place([seat("Elsewhere")], recorded=rows).owners["p-Elsewhere"], "beta")

    def test_a_temporary_row_places_by_name_and_pane(self):
        row = {"fleet": "beta", "agent": "temp1", "pane": "p-temp1", "started_at": "x"}
        found = self.place([seat("temp1"), seat("temp1", "p-other")], temp=[row])
        self.assertEqual(found.owners, {"p-temp1": "beta", "p-other": None})

    def test_a_captain_scope_holds_its_seat(self):
        found = self.place([seat("scoped"), seat("by-pane", "p9")], scopes={"beta": {"scoped"}, "alpha": {"pane:p9"}})
        self.assertEqual(found.owners, {"p-scoped": "beta", "p9": "alpha"})

    def test_the_only_fleet_holds_every_other_seat_except_reserved_names(self):
        found = self.place([seat("loose"), seat("operator")], (self.view(),))
        self.assertEqual(found.owners, {"p-loose": "alpha", "p-operator": None})

    def test_the_fleet_of_the_other_agents_in_the_workspace_holds_it(self):
        live = [seat("worker1", workspace="w2"), seat("loose", workspace="w2"), seat("alone", workspace="w9"),
                seat("nospace", workspace=None)]
        owners = self.place(live).owners
        self.assertEqual(owners, {"p-worker1": "alpha", "p-loose": "alpha", "p-alone": None, "p-nospace": None})

    def test_two_fleets_in_one_workspace_leave_it_unattributed(self):
        live = [seat("worker1", workspace="w2"), seat("Y", workspace="w2"), seat("loose", workspace="w2")]
        self.assertIsNone(self.place(live).owners["p-loose"])

    def test_an_unreadable_source_places_no_seat_outside_a_scope_and_warns(self):
        broken = (self.view(), self.view("beta", None))
        live = [seat("worker1"), seat("loose"), seat("scoped")]
        found = self.place(live, broken, scopes={"alpha": {"scoped"}})
        self.assertEqual(found.owners, {"p-worker1": None, "p-loose": None, "p-scoped": "alpha"})
        self.assertEqual(found.warnings[0]["code"], "seats_not_placed")
        self.assertEqual(self.place(live, temp=None).warnings[0]["code"], "seats_not_placed")


NO_LIMITS = re.sub(r"    lane_limits:\n(?:      .*\n)+", "", REGISTRY)
LIMIT = '    lane_limits:\n      - holder: alpha\n        lanes: 1\n        ruling: "q:1"\n'
ONE_EACH = NO_LIMITS
for _lanes in ("4", "6"):
    ONE_EACH = ONE_EACH.replace(f"    lanes: {_lanes}\n    status: available\n",
                                f"    lanes: {_lanes}\n    status: available\n{LIMIT}")


class FullFleets(BackendCase):
    """R-FLEET-150: full only when every limited or named backend has no spare thread or is not available."""

    def full(self, live, agents=None, registry_text=None, recorded=None):
        """Return whether alpha is full."""
        if registry_text:
            self.registry_path.write_text(registry_text, encoding="utf-8")
        view = self.view(agents=FULL_AGENTS if agents is None else agents)
        return capacity.is_full(self.snapshot(live, (view,), recorded=recorded), "alpha")

    def test_every_thread_taken_is_full(self):
        self.assertTrue(self.full(working("Captain", "a", "b", "c", "d", "e")))

    def test_a_spare_thread_on_any_backend_is_not_full(self):
        self.assertFalse(self.full([*working("Captain", "b", "c", "d", "e"), seat("a")]))
        self.assertFalse(self.full([*working("a", "b", "c", "e"), seat("Captain"), seat("d")]))

    def test_an_unavailable_backend_counts_as_full(self):
        away = REGISTRY.replace("    lanes: 4\n    status: available",
                                "    lanes: 4\n    status: away\n    away_until: 2026-12-28T10:00:00-05:00")
        self.assertTrue(self.full(working("Captain", "d", "e"), registry_text=away))

    def test_an_away_entry_past_its_return_is_available_again(self):
        away = REGISTRY.replace("    lanes: 4\n    status: available",
                                "    lanes: 4\n    status: away\n    away_until: 2026-12-26T10:00:00-05:00")
        self.assertFalse(self.full(working("Captain", "d", "e"), registry_text=away))

    def test_it_cannot_be_shown_so_the_fleet_is_not_full(self):
        live = working("Captain", "a", "b", "c", "d", "e")
        self.assertFalse(self.full(None))
        self.assertFalse(self.full(live, agents={**FULL_AGENTS, "f": {"tui": "claude"}}), "a worker names no backend")
        self.assertFalse(self.full(live, agents={**FULL_AGENTS, "f": {"backend": "ghost"}}), "no such backend")
        self.assertFalse(self.full(live, agents={**FULL_AGENTS, "f": {"backend": "spare-cloud"}}),
                         "an available backend with no limit for the fleet")
        self.assertFalse(capacity.is_full(self.snapshot(live, (self.view(agents=None),)), "alpha"))

    def test_a_fleet_with_nothing_to_limit_or_assign_is_not_full(self):
        self.assertFalse(self.full([], agents={"Captain": {"tui": "claude"}}, registry_text=NO_LIMITS))

    def test_the_held_reason_has_its_log_name(self):
        self.assertEqual(capacity.HELD_REASON, "work-pending: fleet full")

    def test_a_worker_naming_a_list_of_backends_counts_every_name(self):
        agents = {"Captain": {"backend": "example-cloud"}, "a": {"backend": ["gpu-a", "example-cloud"]}}
        rows = [{"fleet": "alpha", "agent": "a", "backend": "gpu-a", "started_at": "x"}]
        self.assertTrue(self.full(working("Captain", "a"), agents, ONE_EACH, rows))
        self.assertFalse(self.full([seat("Captain"), *working("a")], agents, ONE_EACH, rows))

    def test_status_of_a_backend_reads_the_registry(self):
        self.assertEqual(capacity.status_of(self.snapshot([]), "gpu-a"), "available")

    def test_warnings_are_added_before_the_snapshots_own(self):
        snap = self.snapshot([]).with_warnings(({"code": "a"},)).with_warnings(({"code": "b"},))
        self.assertEqual([item["code"] for item in snap.warnings], ["b", "a"])
