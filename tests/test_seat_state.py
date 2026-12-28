"""Tests of the seat state read from a herdr agent row.

Cites R-STATE-032, R-STATE-033, R-STATE-034, R-STATE-035, R-STATE-012.
"""

import re
import unittest
from types import SimpleNamespace

from agent_fleet_lib import seat_state


class NormalizeTests(unittest.TestCase):
    """The mapping of the herdr status, steps 1 to 6 of docs/specs/state-machines.md#seat-state."""

    def test_each_herdr_status_maps_to_one_state_and_cause(self):
        table = {
            "working": ("working", None, None), "idle": ("ready", None, None), "done": ("ready", None, None),
            "blocked": ("blocked", "dialog", None), "unknown": ("unknown", None, "unclassified"),
            "surprise": ("unknown", None, "unclassified"),
        }
        for status, expected in table.items():
            with self.subTest(status=status):
                self.assertEqual(seat_state.normalize({"agent_status": status}), expected)

    def test_a_row_without_a_status_is_missing_a_field(self):
        for row in ({}, {"agent_status": None}, {"agent_status": 3}):
            with self.subTest(row=row):
                self.assertEqual(seat_state.normalize(row), ("unknown", None, "missing_field"))

    def test_the_raw_status_is_kept_only_when_it_is_a_string(self):
        self.assertEqual(seat_state.raw_status({"agent_status": "idle"}), "idle")
        self.assertIsNone(seat_state.raw_status({"agent_status": 3}))
        self.assertIsNone(seat_state.raw_status({}))
        self.assertIn("unknown", seat_state.KNOWN_STATUSES)


class OverrideTests(unittest.TestCase):
    """Steps 7 to 9, from what the caller supplies; a key left out skips its step."""

    ready = {"agent_status": "idle", "agent": "claude"}
    kind = SimpleNamespace(blocked=re.compile("Allow\\?"))

    def test_a_pane_with_no_agent_and_another_process_is_unknown_whatever_its_status(self):
        for row in ({"agent_status": "unknown"}, {}):
            with self.subTest(row=row):
                self.assertEqual(seat_state.normalize(row, None, {"pane_process": "other"}),
                                 ("unknown", None, "pane_without_agent"))
        self.assertEqual(seat_state.normalize({"agent_status": "unknown"}, None, {"pane_process": "shell"}),
                         ("unknown", None, "unclassified"))
        self.assertEqual(seat_state.normalize(self.ready, None, {"pane_process": "other"})[0], "ready")

    def test_a_ready_seat_whose_screen_matches_the_kinds_pattern_is_blocked(self):
        self.assertEqual(seat_state.normalize(self.ready, self.kind, {"screen": "Allow?"}),
                         ("blocked", "screen_pattern", None))
        none = SimpleNamespace(blocked=None)
        for kind, screen in ((self.kind, "fine"), (self.kind, None), (none, "Allow?"), (None, "x")):
            with self.subTest(screen=screen):
                self.assertEqual(seat_state.normalize(self.ready, kind, {"screen": screen})[0], "ready")

    def test_a_ready_seat_with_a_task_in_progress_is_blocked_idle_with_work(self):
        self.assertEqual(seat_state.normalize(self.ready, None, {"in_progress_tasks": 2}),
                         ("blocked", "idle_with_work", None))
        self.assertEqual(seat_state.normalize(self.ready, None, {"in_progress_tasks": 0})[0], "ready")
        self.assertEqual(seat_state.normalize({"agent_status": "working"}, self.kind,
                                              {"screen": "Allow?", "in_progress_tasks": 2})[0], "working")
