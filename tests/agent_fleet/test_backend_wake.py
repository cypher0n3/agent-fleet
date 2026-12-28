"""Tests of the `Backends:` wake section.

Cite docs/specs/backend-capacity.md#wake-section and #minimum-working-agents, R-FLEET-145, R-FLEET-148, R-FLEET-149.
"""

from .backend_support import REGISTRY, BackendCase, backend_load, backend_wake, seat

HEADING = backend_wake.HEADING


def live_seats():
    """Return the seats of the example fleet."""
    return [seat("Captain"), seat("worker1", status="working"), seat("worker2", status="working"), seat("worker3")]


class Section(BackendCase):
    """The lines of the section."""

    def section(self, live, loads=None, fleets=None, owners=None, fleet="alpha"):
        """Return the section lines."""
        return backend_wake.section(self.snapshot(live, fleets, owners), fleet, loads or {})

    def test_the_whole_section_for_the_example_fleet(self):
        lines = self.section(live_seats(), {"gpu-a": backend_load.Load(in_flight=1)})
        self.assertEqual(lines, [
            "Working agents: 2, minimum 1 while ready work remains", HEADING,
            "  gpu-a: status available, load 1 of 4, agents 1 (1 working), limit 3, spare 2",
            "  example-cloud: status available, agents 2 (1 working), limit 2, spare 1",
            "  spare-cloud: status available, agents 1 (0 working)"])

    def test_the_reminder_is_the_heading_and_notes_are_omitted(self):
        text = "\n".join(self.section(live_seats()))
        self.assertEqual(text.count("do not dispatch past a limit"), 1)
        self.assertNotIn("Best for long reviews", text)

    def test_over_the_limit_stands_in_place_of_spare(self):
        live = [seat("Captain", status="working"), seat("worker2", status="working"),
                seat("worker3", status="working", tui="claude")]
        agents = {"Captain": {"tui": "claude"}, "worker2": {"tui": "claude"}, "worker3": {"tui": "claude"}}
        lines = self.section(live, fleets=(self.view(agents=agents),))
        self.assertIn("  example-cloud: status available, agents 3 (3 working), limit 2, OVER LIMIT", lines)

    def test_a_backend_that_is_not_available_shows_its_status_and_no_spare(self):
        away = REGISTRY.replace("    lanes: 6\n    status: available",
                                "    lanes: 6\n    status: suspect\n    suspect_since: 2026-12-27T09:00:00-05:00\n"
                                "    consecutive_failures: 1")
        self.registry_path.write_text(away, encoding="utf-8")
        self.assertIn("  example-cloud: status suspect, agents 2 (1 working), limit 2", self.section(live_seats()))

    def test_a_limited_backend_with_no_agents_shows_its_spare(self):
        lines = self.section([])
        self.assertIn("  gpu-a: status available, agents 0 (0 working), limit 3, spare 3", lines)

    def test_unreadable_herdr_is_unknown_and_never_zero(self):
        lines = self.section(None)
        self.assertEqual(lines[0], "Working agents: unknown, minimum 1 while ready work remains")
        self.assertIn("  gpu-a: status available, agents unknown, limit 3, spare unknown", lines)

    def test_a_fleet_with_no_backend_line_keeps_the_working_agents_line_and_drops_the_heading(self):
        fleets = (self.view("solo", {}, minimum_working=2),)
        self.assertEqual(self.section([], fleets=fleets, fleet="solo"),
                         ["Working agents: 0, minimum 2 while ready work remains"])

    def test_unassigned_agents_have_their_own_line(self):
        live = [seat("stray", status="working", tui="pi")]
        fleets = (self.view("solo", {"stray": {"tui": "pi"}}),)
        self.assertEqual(self.section(live, fleets=fleets, owners={"p-stray": "solo"}, fleet="solo")[2:],
                         ["  unassigned: agents 1 (1 working)"])

    def test_unattributed_seats_end_the_section_by_name(self):
        live = [*live_seats(), seat("loose1"), seat("loose2")]
        owners = {item.pane: "alpha" for item in live[:4]} | {"p-loose1": None, "p-loose2": None}
        self.assertEqual(self.section(live, owners=owners)[-1], "unattributed: agents 2 (loose1, loose2)")

    def test_an_unreadable_agents_map_is_unknown(self):
        fleets = (self.view("beta", None),)
        self.assertEqual(self.section([], fleets=fleets, fleet="beta")[0],
                         "Working agents: unknown, minimum 1 while ready work remains")

    def test_the_load_wording(self):
        entry = self.registry().get("gpu-a")
        snap = self.snapshot(live_seats())
        for load, text in ((backend_load.Load(models_loaded=2), "load unknown (2 models loaded)"),
                           (backend_load.Load(), "load unknown")):
            with self.subTest(text):
                self.assertIn(text, backend_wake.backend_line(snap, "alpha", "gpu-a", None, load))
        no_load = {**entry}
        del no_load["load"]
        self.assertNotIn("load", backend_wake.backend_line(snap, "alpha", "example-cloud", None, backend_load.Load()))
