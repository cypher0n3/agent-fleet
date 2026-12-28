"""Tests of the fleets of one host and the one snapshot built from them.

Cite docs/specs/backend-capacity.md#backend-registry (every configured fleet resolves its registry; an invalid policy
is named) and #seats-with-no-entry (unreadable sources place no seat).
"""

from agent_fleet_lib import fleet_config

from .budget_support import START
from .backend_support import (ALPHA_AGENTS, POLICY, BackendCase, backend_roster, backend_seats, read_yaml,
                              seat)

OTHER = """schema: 1
kind: agent-fleet-config
fleet: beta
agents:
  y:
    purpose: Builds.
    tui: claude
"""
FLEETS = """schema: 1
kind: agent-fleet-config
fleets:
  beta:
    agents:
      y:
        purpose: Builds.
        tui: claude
"""


class Host(BackendCase):
    """The configured fleets and the registry files they read."""

    def test_every_policy_is_read_and_a_bad_one_is_named(self):
        self.policy("alpha")
        self.policy("beta", "backends:\n  registry: other.yaml\n")
        self.policy("gamma", "backends:\n  timeout_seconds: 0\n")
        host = backend_roster.read_host(self.env)
        self.assertEqual(host.names(), ["alpha", "beta", "gamma"])
        self.assertIn("gamma", host.errors)
        self.assertIn("timeout_seconds", host.errors["gamma"])
        self.assertEqual({path.name: names for path, names in host.paths().items()},
                         {"backends.yaml": ["alpha"], "other.yaml": ["beta"]})

    def test_the_running_fleet_counts_even_with_no_policy_file(self):
        self.assertEqual(backend_roster.read_host(self.env, "alpha").names(), ["alpha"])
        self.assertEqual(backend_roster.read_host(self.env).names(), [])


class Agents(BackendCase):
    """Where another fleet's agents map comes from."""

    def config(self, name="alpha"):
        """Return a loaded configuration of the running fleet."""
        return fleet_config.FleetConfig(self.dir, None, name, {"agents": ALPHA_AGENTS})

    def test_the_running_fleet_uses_its_loaded_configuration(self):
        self.assertEqual(backend_roster.agents_of(self.env, "alpha", self.config()), ALPHA_AGENTS)

    def test_another_fleet_is_read_from_fleets_yaml_or_a_per_user_file(self):
        (self.folder / "fleets.yaml").write_text(FLEETS, encoding="utf-8")
        self.assertEqual(list(backend_roster.agents_of(self.env, "beta", self.config())), ["y"])
        self.assertIsNone(backend_roster.agents_of(self.env, "gamma", self.config()))
        (self.folder / "fleets.yaml").unlink()
        (self.folder / "fleet-config.yaml").write_text(OTHER, encoding="utf-8")
        self.assertEqual(list(backend_roster.agents_of(self.env, "beta", None)), ["y"])
        self.assertIsNone(backend_roster.agents_of(self.env, "gamma", None))

    def test_a_file_with_no_agents_key_is_an_empty_map(self):
        (self.folder / "fleet-config.yaml").write_text(OTHER.replace("agents:\n  y:\n    purpose: Builds.\n"
                                                                     "    tui: claude\n", ""), encoding="utf-8")
        self.assertEqual(backend_roster.agents_of(self.env, "beta", None), {})

    def test_no_file_or_a_broken_file_is_unreadable(self):
        self.assertIsNone(backend_roster.agents_of(self.env, "beta", None))
        (self.folder / "fleet-config.yaml").write_text("schema: 1\nkind: nope\n", encoding="utf-8")
        self.assertIsNone(backend_roster.agents_of(self.env, "beta", None))


class Views(BackendCase):
    """The capacity views of named fleets, with a warning for each fleet that cannot be read."""

    def test_views_carry_the_policy_values_and_the_warnings(self):
        self.policy("alpha", POLICY + "gates:\n  min_other_agents_working: 2\nbackends:\n  holders: [alpha, h1]\n")
        self.policy("bad", "gates: 3\n")
        self.policy("beta")
        (self.folder / "fleet-config.yaml").write_text(OTHER.replace("beta", "other"), encoding="utf-8")
        host = backend_roster.read_host(self.env)
        config = fleet_config.FleetConfig(self.dir, None, "alpha", {"agents": ALPHA_AGENTS})
        views, warnings = backend_roster.views(self.env, host, host.names(), config)
        alpha, bad, beta = views
        self.assertEqual((alpha.holders, alpha.minimum_working, alpha.captains), (("alpha", "h1"), 2, ("Captain",)))
        self.assertEqual((bad.agents, bad.holders), (None, ("bad",)))
        self.assertEqual([(item["code"], item["fleet"]) for item in warnings],
                         [("policy_unreadable", "bad"), ("agents_unreadable", "beta")])
        self.assertIsNone(beta.agents)


class Snapshots(BackendCase):
    """The reading: the seat records are read and pruned, then every seat is placed."""

    def build(self, live, **kwargs):
        """Build a snapshot of alpha and beta."""
        fleets = (self.view(), self.view("beta", {"y": {"tui": "claude"}}))
        return backend_roster.snapshot(self.env, self.registry(), fleets, live, START, **kwargs)

    def test_unreadable_herdr_gives_no_seats(self):
        snap = self.build(None)
        self.assertEqual((snap.live, snap.owners, snap.warnings), (None, {}, ()))

    def test_seats_are_placed_and_closed_seats_pruned(self):
        backend_seats.record_start(self.env, "alpha", "gone", "gpu-a", START)
        backend_seats.record_start(self.env, "alpha", "worker2", "gpu-a", START)
        snap = self.build([seat("worker1"), seat("worker2"), seat("Y")])
        self.assertEqual(snap.owners, {"p-worker1": "alpha", "p-worker2": "alpha", "p-Y": "beta"})
        self.assertEqual([row["agent"] for row in snap.recorded], ["worker2"])
        self.assertEqual([row["agent"] for row in read_yaml(backend_seats.seats_path(self.env))["seats"]], ["worker2"])

    def test_a_read_only_snapshot_prunes_nothing(self):
        backend_seats.record_start(self.env, "alpha", "gone", "gpu-a", START)
        self.build([seat("worker1")], write=False)
        self.assertEqual(len(read_yaml(backend_seats.seats_path(self.env))["seats"]), 1)

    def test_an_unreadable_seats_file_warns_and_counts_from_the_entries(self):
        path = backend_seats.seats_path(self.env)
        path.parent.mkdir(parents=True)
        path.write_text("nonsense: [\n", encoding="utf-8")
        snap = self.build([seat("worker1")])
        self.assertEqual(snap.recorded, [])
        self.assertEqual(snap.warnings[0]["code"], "seats_record_unreadable")
        self.assertEqual(snap.owners["p-worker1"], "alpha")

    def test_an_unreadable_temporary_agents_file_places_no_unnamed_seat(self):
        path = backend_seats.temp_path(self.env)
        path.parent.mkdir(parents=True)
        path.write_text("nonsense: [\n", encoding="utf-8")
        snap = self.build([seat("worker1"), seat("loose")])
        self.assertEqual(snap.owners, {"p-worker1": None, "p-loose": None})
        self.assertEqual(snap.warnings[0]["code"], "seats_not_placed")


class Watched(BackendCase):
    """A captain's hang watch list holds its seats in scope."""

    def test_the_watched_names_and_panes_of_each_captain_are_its_scope(self):
        self.policy("alpha")
        (self.folder / "fleets" / "alpha" / "hang_watch.yaml").write_text(
            "schema: 1\nkind: agent-fleet-hang-watch\ncaptains:\n  Captain:\n    - name: Scoped\n    - pane: p9\n",
            encoding="utf-8")
        fleets = (self.view(), self.view("beta", {}, captains=()))
        found = backend_roster.watched(self.env, fleets)
        self.assertEqual(found, {"alpha": {"scoped", "pane:p9"}})

    def test_a_snapshot_places_a_seat_in_a_captains_scope(self):
        self.policy("alpha")
        (self.folder / "fleets" / "alpha" / "hang_watch.yaml").write_text(
            "schema: 1\nkind: agent-fleet-hang-watch\ncaptains:\n  Captain:\n    - name: scoped\n", encoding="utf-8")
        fleets = (self.view(), self.view("beta", {"y": {"tui": "claude"}}))
        snap = backend_roster.snapshot(self.env, self.registry(), fleets, [seat("Scoped")], START)
        self.assertEqual(snap.owners, {"p-Scoped": "alpha"})
