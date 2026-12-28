"""Tests of the notional gate built from the fleet's files: what `fleet_monitor_policy.py notional-gate` runs.

Cite docs/specs/agent-fleet.md#notional-work-gate and docs/specs/backend-capacity.md#allocation-at-seat-start (rule 1).
"""

import unittest
from pathlib import Path
from unittest import mock

from agent_fleet_lib.errors import FleetError

from .backend_support import BackendCase
from .budget_support import POLICY
from .support import load

live = load("notional_gate_live")
daemon_ports = load("daemon_ports")

METER = "used_percent: 1\nwindow_start: 2026-12-26T12:00:00-05:00\nresets_at: 2027-01-02T12:00:00-05:00\n"
CONFIG = """schema: 1
kind: agent-fleet-config
fleet: alpha
agents:
  Cloud1:
    purpose: Reviews.
    tui: claude
  Local1:
    purpose: Builds.
    tui: claude
    backend: gpu-a
"""


def skills(name):
    """Stand in for `require_skill`: the scripts folder of a skill."""
    return Path("/skills") / name


SEAT = {"seat": "w1", "tui": "claude", "model": "small", "effort": "high", "pool": "main"}


class GateCase(BackendCase):
    """A fleet `alpha` with a budget, a registry, two agents, and seams for the meter, the board, and herdr."""

    def setUp(self):
        super().setUp()
        self.policy("alpha", POLICY + "work:\n  todos: board.yaml\n")
        (self.dir / "agents").mkdir()
        (self.dir / "agents" / "fleet-config.yaml").write_text(CONFIG, encoding="utf-8")
        self.env["AGENT_WORK_ROOT"] = str(self.dir)
        self.tasks = []
        self.listing = []

    def seams(self, **given):
        """Return the seams of one run: the test's clock, a meter that prints, the board, and the herdr listing."""
        found = {"cwd": self.dir, "clock": self.clock, "run": lambda argv, timeout: (0, METER),
                 "tasks": lambda *_given: self.tasks, "live": lambda: self.listing}
        return live.Seams(**{**found, **given})

    def answer(self, seat=None, **given):
        """Ask the gate about a declared seat."""
        return live.answer(self.env, "alpha", {**SEAT, **(seat or {})}, self.seams(**given))


class CloudTests(GateCase):
    """A cloud seat is decided by the pool."""

    def test_a_seat_on_a_pool_with_room_is_allowed_and_the_reading_and_seat_are_stored(self):
        answer = self.answer()
        self.assertEqual((answer["allowed"], answer["reason"]), (True, "within the allowance"))
        state = live.StateAccess(self.state_path.parent.parent / "alpha" / "state.yaml").read()
        self.assertEqual(state["readings"]["main"]["latest"]["used"], 1)
        self.assertIn("w1", state["notional"]["main"]["seats"])

    def test_a_seat_with_no_pool_or_an_unknown_one_is_denied(self):
        self.assertFalse(self.answer({"pool": None})["allowed"])
        self.assertFalse(self.answer({"pool": "nowhere"})["allowed"])

    def test_the_burn_check_counts_the_board_tasks_of_the_pool(self):
        asked = []
        self.tasks = [{"id": "t1", "status": "in_progress", "tags": ["notional", "budget:main"], "assignee": "x"}]
        denied = self.answer(tasks=lambda *given: asked.append(given) or self.tasks)
        self.assertEqual((denied["allowed"], "running notional task" in denied["reason"]), (False, True))
        self.assertEqual({item[2]["work"]["todos"] for item in asked}, {"board.yaml"})

    def test_an_unreadable_registry_leaves_every_seat_a_cloud_seat(self):
        self.registry_path.unlink()
        answer = self.answer({"seat": "Local1", "pool": None})
        self.assertEqual(answer["allowed"], False)
        self.assertNotIn("local", answer["reason"])

    def test_a_missing_policy_is_a_file_error(self):
        self.folder.joinpath("fleets", "alpha", "policy.yaml").unlink()
        with self.assertRaises(FleetError) as caught:
            self.answer()
        self.assertEqual(caught.exception.code, "file_missing")


class LocalTests(GateCase):
    """A seat whose entry names a local backend is decided by the allocation."""

    def test_a_local_seat_with_room_in_the_allocation_is_allowed(self):
        answer = self.answer({"seat": "local1", "pool": None})
        self.assertEqual(answer["allowed"], True)
        self.assertIn("gpu-a", answer["reason"])

    def test_a_local_seat_without_room_is_denied_and_the_reason_names_the_allocation(self):
        self.listing = None
        answer = self.answer({"seat": "Local1", "pool": None})
        self.assertEqual(answer["allowed"], False)
        self.assertIn("allocation", answer["reason"])

    def test_the_herdr_listing_is_read_through_the_herdr_skill_unless_a_seam_gives_it(self):
        with mock.patch.object(live.backend_live, "seats", return_value=[]) as seats:
            answer = live.answer(self.env, "alpha", {**SEAT, "seat": "Local1", "pool": None},
                                 self.seams(live=None))
        seats.assert_called_once_with(self.env)
        self.assertTrue(answer["allowed"])


class HelperTests(unittest.TestCase):
    """The small parts."""

    def test_the_fleet_override_of_a_pool_is_read_from_the_policy(self):
        body = {"budget": {"pools": [{"name": "a", "fleet_override": {"reserve_percent": 20}}, {"name": "b"},
                                     "junk"]}}
        self.assertEqual(live.overrides_of(body), {"a": {"reserve_percent": 20}})
        self.assertEqual(live.overrides_of({}), {})

    def test_the_board_is_every_task_of_the_policys_work_todos_through_todos_py(self):
        class Board:
            """A board that lists two rows."""

            def __init__(self, script, path, _environ, filters):
                self.args = (script.name, path.name, filters)

            def read(self):
                """Return a task, junk, and that the copy is not stale."""
                return [{"id": "t1"}, "junk"], False

        config = mock.Mock(work_root=Path("/w"))
        with mock.patch.object(live, "TodosBoard", Board), mock.patch.object(live, "require_skill", skills):
            tasks = live.board_tasks({}, config, {"work": {"todos": "board.yaml"}})
        self.assertEqual(tasks, [{"id": "t1"}])

    def test_the_board_is_read_from_the_work_area_of_the_captain_the_seat_runs_in(self):
        paths = []

        class Board:
            """A board that records its path."""

            def __init__(self, _script, path, _environ, filters):
                paths.append(path)
                del filters

            @staticmethod
            def read():
                """Return no tasks."""
                return [], False

        body = {"work": {"todos": "board.yaml"}, "captains": [{"name": "one", "work_area": "/a"},
                                                              {"name": "two", "work_area": "/b"}]}
        config = mock.Mock(work_root=Path("/w"))
        with mock.patch.object(live, "TodosBoard", Board), mock.patch.object(live, "require_skill", skills):
            for cwd in ("/b/agents/two", "/a", "/elsewhere"):
                live.board_tasks({}, config, body, Path(cwd))
        self.assertEqual(paths, [Path("/b/board.yaml"), Path("/a/board.yaml"), Path("/w/board.yaml")])

    def test_an_unreadable_board_is_a_file_error(self):
        class Broken:
            """A board that cannot be read."""

            def __init__(self, *_given, **_named):
                pass

            @staticmethod
            def read():
                """Fail."""
                raise daemon_ports.BoardUnreadable("/w/board.yaml")

        config = mock.Mock(work_root=Path("/w"))
        with (mock.patch.object(live, "TodosBoard", Broken), mock.patch.object(live, "require_skill", skills),
              self.assertRaises(FleetError) as caught):
            live.board_tasks({}, config, {"work": {"todos": "board.yaml"}})
        self.assertEqual(caught.exception.code, "file_unreadable")


if __name__ == "__main__":
    unittest.main()
