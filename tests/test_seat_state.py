"""Tests of the seat state read from a herdr agent row.

Cites R-STATE-032, R-STATE-033, R-STATE-034, R-STATE-035, R-STATE-012.
"""

import unittest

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
