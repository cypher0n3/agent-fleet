"""Tests of the live herdr listing and the ready-task count that the capacity view reads.

Cite R-FLEET-144 and R-FLEET-145: a listing or a board that cannot be read is `unknown`, never zero.
"""

import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from agent_fleet_lib.errors import FleetError

from .support import load

backend_board = load("backend_board")
backend_live = load("backend_live")


def kit(rows):
    """Return a herdr kit whose listing is `rows`, or fails when it is an error."""
    def list_agents(_runner):
        if isinstance(rows, FleetError):
            raise rows
        return rows

    return SimpleNamespace(runner=SimpleNamespace(HerdrRunner=lambda environ: environ, list_agents=list_agents))


class Live(unittest.TestCase):
    """The herdr listing."""

    def test_named_agents_become_seats_and_unnamed_rows_are_dropped(self):
        rows = [{"name": "Ada", "pane_id": "p1", "agent_status": "working", "agent": "claude", "workspace_id": "w"},
                {"pane_id": "p2"}, {"name": "Bo", "pane_id": "p3"}]
        found = backend_live.seats({}, kit(rows))
        self.assertEqual([(item.name, item.pane, item.status, item.tui, item.workspace) for item in found],
                         [("Ada", "p1", "working", "claude", "w"), ("Bo", "p3", "unknown", None, None)])

    def test_a_listing_that_fails_is_none(self):
        self.assertIsNone(backend_live.seats({}, kit(FleetError("internal_error", "no herdr"))))

    def test_the_herdr_skill_is_loaded_when_no_kit_is_given(self):
        loaded_kit = (kit([]), None)
        original = backend_live.load_kit
        backend_live.load_kit = lambda: loaded_kit
        try:
            self.assertEqual(backend_live.seats({}), [])
        finally:
            backend_live.load_kit = original


class Board(unittest.TestCase):
    """The ready-task count."""

    def setUp(self):
        self.calls = []

    def run_tool(self, out="items:\n  - id: a\n  - id: b\n", status=0):
        """Return a fake runner."""
        def run(argv, _stdin, _environ):
            self.calls.append(argv)
            return status, out

        return run

    def policy(self, tmp, work):
        """Write a fleet policy whose `work.todos` is `work`; return the environment."""
        folder = Path(tmp) / "cfg" / "agent-fleet" / "fleets" / "alpha"
        folder.mkdir(parents=True)
        (folder / "policy.yaml").write_text(f"work:\n  todos: {work}\n" if work else "x: 1\n", encoding="utf-8")
        return {"XDG_CONFIG_HOME": str(Path(tmp) / "cfg"), "HOME": tmp}

    def test_pending_items_are_counted_for_an_absolute_board(self):
        with tempfile.TemporaryDirectory() as tmp:
            environ = self.policy(tmp, "/boards/a.yaml")
            skill = Path(tmp)
            (skill / "todos.py").write_text("", encoding="utf-8")
            original = backend_board.require_skill
            backend_board.require_skill = lambda name, tool_file=None: skill
            try:
                self.assertEqual(backend_board.ready_tasks(environ, "alpha", None, self.run_tool()), 2)
                self.assertIn("/boards/a.yaml", self.calls[0])
                self.assertIn("--ready", self.calls[0])
                self.assertNotIn("pending", self.calls[0])
                self.assertEqual(backend_board.ready_tasks(environ, "alpha", None, self.run_tool(status=1)), "unknown")
                self.assertEqual(backend_board.ready_tasks(environ, "alpha", None, self.run_tool("{")), "unknown")
            finally:
                backend_board.require_skill = original

    def test_a_missing_skill_is_unknown(self):
        with tempfile.TemporaryDirectory() as tmp:
            environ = self.policy(tmp, "/boards/a.yaml")

            def refuse(name, tool_file=None):
                raise FleetError("skill_missing", f"{name} is missing")

            original = backend_board.require_skill
            backend_board.require_skill = refuse
            try:
                self.assertEqual(backend_board.ready_tasks(environ, "alpha", None, self.run_tool()), "unknown")
            finally:
                backend_board.require_skill = original

    def test_a_relative_board_is_placed_only_for_the_running_fleet(self):
        with tempfile.TemporaryDirectory() as tmp:
            environ = self.policy(tmp, "todos.yaml")
            current = SimpleNamespace(fleet="alpha", work_root=Path("/work"))
            self.assertEqual(backend_board.board_file(environ, "alpha", current), Path("/work/todos.yaml"))
            self.assertIsNone(backend_board.board_file(environ, "alpha", None))
            self.assertIsNone(backend_board.board_file(environ, "alpha", SimpleNamespace(fleet="beta",
                                                                                         work_root=Path("/w"))))
            self.assertEqual(backend_board.ready_tasks(environ, "alpha", None, self.run_tool()), "unknown")

    def test_a_policy_without_a_board_or_missing_is_none(self):
        with tempfile.TemporaryDirectory() as tmp:
            environ = self.policy(tmp, "")
            self.assertIsNone(backend_board.board_file(environ, "alpha", None))
            self.assertIsNone(backend_board.board_file(environ, "gone", None))
