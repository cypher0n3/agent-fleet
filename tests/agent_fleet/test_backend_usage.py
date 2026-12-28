"""Tests of the cross-fleet capacity view.

Cite R-FLEET-144, R-FLEET-145, R-FLEET-141 and docs/specs/backend-capacity.md#capacity-view.
"""

from .backend_support import BackendCase, backend_load, backend_usage, seat


class View(BackendCase):
    """The document `usage` prints."""

    def setUp(self):
        super().setUp()
        self.fleets = (self.view(), self.view("beta", {"x": {"tui": "claude", "backend": "example-cloud"},
                                                       "lone": {"tui": "pi"}}, captains=()))
        self.live = [seat("Captain", status="working"), seat("worker1", status="working"), seat("worker2"),
                     seat("x", status="working"), seat("lone", tui="pi"), seat("loose")]
        self.owners = {"p-Captain": "alpha", "p-worker1": "alpha", "p-worker2": "alpha", "p-x": "beta",
                       "p-lone": "beta", "p-loose": None}

    def document(self, only=None, live="self", loads=None, ready=None):
        """Build the document."""
        snap = self.snapshot(self.live if live == "self" else live, self.fleets, self.owners)
        return backend_usage.view(snap, loads or {}, ready if ready is not None else {"alpha": 3, "beta": 0},
                                  [only] if only else None)

    def backend(self, document, name):
        """Return one backend of the document."""
        return next(item for item in document["backends"] if item["name"] == name)

    def test_every_backend_and_every_fleet(self):
        document = self.document()
        cloud = self.backend(document, "example-cloud")
        self.assertEqual({key: cloud[key] for key in ("type", "status", "notes", "lanes", "working", "spare")},
                         {"type": "cloud", "status": "available", "notes": "Best for long reviews.", "lanes": 6,
                          "working": 2, "spare": 4})
        self.assertEqual(cloud["fleets"], [
            {"fleet": "alpha", "limit": 2, "allocation": 3, "live": 2, "working": 1, "spare": 1, "ready_tasks": 3},
            {"fleet": "beta", "limit": 2, "allocation": 2, "live": 1, "working": 1, "spare": 1, "ready_tasks": 0}])

    def test_a_fleet_with_no_limit_has_a_null_limit_and_no_spare(self):
        entry = self.backend(self.document(), "spare-cloud")["fleets"][0]
        self.assertEqual((entry["limit"], entry["spare"], "allocation" in entry), (None, None, False))

    def test_the_fleet_switch_filters_the_fleet_list(self):
        document = self.document(only="beta")
        self.assertEqual([item["fleet"] for item in self.backend(document, "gpu-a")["fleets"]], ["beta"])

    def test_unassigned_and_unattributed_seats_are_listed_apart(self):
        document = self.document()
        self.assertEqual(document["unassigned"], {"agents": 1, "working": 0, "fleets": [
            {"fleet": "beta", "agents": 1, "working": 0}]})
        self.assertEqual(document["unattributed"], ["loose"])
        self.assertNotIn("warnings", document)

    def test_a_local_backend_shows_its_load_and_ollama_shows_unknown_with_models(self):
        document = self.document(loads={"gpu-a": backend_load.Load(models_loaded=2)})
        self.assertEqual(self.backend(document, "gpu-a")["load"], {"in_flight": "unknown", "models_loaded": 2})
        self.assertNotIn("load", self.backend(self.document(), "gpu-a"))
        self.assertNotIn("load", self.backend(self.document(loads={"example-cloud": backend_load.Load()}),
                                              "example-cloud"))

    def test_unreadable_herdr_reports_unknown_and_never_zero(self):
        document = self.document(live=None)
        cloud = self.backend(document, "example-cloud")
        self.assertEqual((cloud["working"], cloud["spare"]), ("unknown", "unknown"))
        self.assertEqual(cloud["fleets"][0]["live"], "unknown")
        self.assertEqual(cloud["fleets"][0]["spare"], "unknown")
        self.assertNotIn("unassigned", document)

    def test_an_unreadable_board_is_unknown(self):
        self.assertEqual(self.backend(self.document(ready={}), "gpu-a")["fleets"][0]["ready_tasks"], "unknown")

    def test_an_unreadable_agents_map_is_unknown_for_that_fleet_and_a_warning_is_carried(self):
        self.fleets = (self.view(), self.view("beta", None))
        snap = self.snapshot(self.live, self.fleets, self.owners)
        snap = type(snap)(snap.registry, snap.fleets, snap.live, snap.now, snap.recorded, snap.owners,
                          ({"code": "agents_unreadable", "fleet": "beta"},))
        document = backend_usage.view(snap, {}, {})
        self.assertEqual(self.backend(document, "gpu-a")["fleets"][1]["live"], "unknown")
        self.assertEqual(document["warnings"], [{"code": "agents_unreadable", "fleet": "beta"}])
