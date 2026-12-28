"""Tests of the closed list of event names and their typed data.

Cites R-FMT-002, R-FMT-004, R-FMT-030, R-FMT-031, OQ-11, OQ-17f.
"""

import re
import unittest
from pathlib import Path

from agent_fleet_lib.closed_lists import ALL
from agent_fleet_lib.errors import FleetError

from .event_support import event_names

SPEC = Path(__file__).resolve().parents[2] / "docs" / "specs" / "file-formats-agent-fleet.md"


class ListTests(unittest.TestCase):
    """The list against the specification and against itself."""

    def test_the_names_equal_the_published_list(self):
        text = SPEC.read_text(encoding="utf-8")
        section = text[text.index("The event names are these."):text.index("The list is the initial closed list")]
        self.assertEqual(sorted(re.findall(r"`(\w+)`", section)), sorted(event_names.NAMES))

    def test_every_data_type_is_known_and_every_closed_list_exists(self):
        for name, entry in event_names.EVENTS.items():
            for spec in (*entry.get("required", {}).values(), *entry.get("optional", {}).values()):
                with self.subTest(event=name, spec=spec):
                    bare = spec.removesuffix("?")
                    if bare.startswith("closed:"):
                        self.assertIn(bare[7:], ALL)
                    elif not bare.startswith("enum:"):
                        self.assertIn(bare, event_names.SCALARS)

    def test_a_when_rule_names_keys_of_its_event(self):
        for name, entry in event_names.EVENTS.items():
            keys = {*entry.get("required", {}), *entry.get("optional", {})}
            for key, cases in entry.get("when", {}).items():
                with self.subTest(event=name):
                    self.assertIn(key, entry["required"])
                    self.assertTrue(all(set(needed) <= keys for needed in cases.values()))

    def test_no_key_is_named_kind(self):
        for name, entry in event_names.EVENTS.items():
            self.assertNotIn("kind", {*entry.get("required", {}), *entry.get("optional", {})}, name)

    def test_no_key_is_both_required_and_optional(self):
        for name, entry in event_names.EVENTS.items():
            self.assertFalse(set(entry.get("required", {})) & set(entry.get("optional", {})), name)


class TypeTests(unittest.TestCase):
    """Each data type."""

    def test_types(self):
        holds = event_names.type_holds
        table = [
            ("string", "x", True), ("string", 3, False), ("integer", 3, True), ("integer", True, False),
            ("integer", 1.5, False), ("number", 1.5, True), ("number", "1", False), ("number", False, False),
            ("boolean", False, True), ("boolean", 0, False), ("instant", "2026-12-27T10:00:00-05:00", True),
            ("instant", "2026-12-27T10:00:00", False), ("instant", "soon", False), ("instant", 5, False),
            ("address", "captain@demo", True), ("address", "captain", False), ("address", 4, False),
            ("addresses", ["a@demo", "b@demo"], True), ("addresses", [], True), ("addresses", ["a"], False),
            ("addresses", "a@demo", False), ("scalar", "x", True), ("scalar", 2, True), ("scalar", True, True),
            ("scalar", None, False), ("scalar", [1], False), ("enum:a,b", "b", True), ("enum:a,b", "c", False),
            ("closed:meter_error_codes", "command_failed", True), ("closed:meter_error_codes", "other", False),
            ("number?", None, True), ("number?", 2, True), ("number?", "2", False), ("number", None, False),
        ]
        for spec, value, expected in table:
            with self.subTest(spec=spec, value=value):
                self.assertEqual(holds(spec, value), expected)


class NameTests(unittest.TestCase):
    """The event name."""

    def test_a_listed_name_is_returned(self):
        self.assertEqual(event_names.check_name("ack"), "ack")

    def test_an_unlisted_name_is_refused_with_close_names(self):
        with self.assertRaises(FleetError) as caught:
            event_names.check_name("metre")
        self.assertEqual((caught.exception.code, caught.exception.candidates[0]), ("validation_failed", "meter"))

    def test_a_far_name_or_a_non_string_has_no_candidates(self):
        for value in ("zzzzzz", 7):
            with self.subTest(value=value):
                with self.assertRaises(FleetError) as caught:
                    event_names.check_name(value)
                self.assertIsNone(caught.exception.candidates)


class DataTests(unittest.TestCase):
    """The data of an event."""

    def refused(self, event, data):
        """Return the error code and message of a refused check."""
        with self.assertRaises(FleetError) as caught:
            event_names.check_data(event, data)
        return caught.exception

    def test_the_spec_data_of_the_events_with_named_keys(self):
        good = {
            "meter": {"pool": "p", "read_at": "2026-12-27T10:00:00-05:00", "result": "ok", "used": 41.5,
                      "start": "2026-12-20T10:00:00-05:00", "resets": "2026-12-27T10:00:00-05:00",
                      "free_resets": 1, "applicable": True, "free_expires": "2027-01-01T00:00:00-05:00"},
            "miss": {"count": 2, "captain": "captain", "reason": "work_pending", "rung": "admiral", "agent": "a@demo"},
            "checked": {"captain": "captain", "reason": "r", "outcome": "quartermaster_line"},
            "review_wake": {"captain": "c", "reason": "r", "wake_id": "w1", "agent": "a@demo"},
            "review_retry": {"captain": "c", "wake_id": "w1"},
            "stop": {"pool": "p", "used": 90, "day_target": 80, "cap": None, "prompted": [], "relays": "q@demo"},
            "notional_start": {"pool": "p", "seat": "s", "tui": "claude", "model": "m", "effort": "high",
                               "read_at": "2026-12-27T10:00:00-05:00", "used": 3},
            "ack": {"wake_id": "w1", "outcome": "acting"},
            "degraded": {"component": "seat-watch", "condition": "stream"},
            "wake_delayed": {"wake": "routine_duties", "reason": "captain_working",
                             "due_at": "2026-12-27T10:00:00-05:00"},
            "backend_check": {"backend": "b", "result": "skipped", "cause": "no_slot"},
            "send_exception": {"id": "x", "target": "t", "wrapper_error": "e", "result": "sent"},
            "agent_trust": {"agent": "a", "home": "/h", "record": "r"}, "note": {},
            "agent_relaunch": {"outcome": "ok", "pane": "w1:p2", "session_kind": "clean", "old_session": "a",
                               "new_session": None, "step": "checked"},
            "meter_up": {"pool": "p"}, "seat_gone": {"reason": "closed"},
            "watch_miss": {"agent": "a@demo", "misses": 1},
            "wake_read": {"wake_id": "w1", "reason": "superseded"},
        }
        for event, data in good.items():
            with self.subTest(event=event):
                event_names.check_data(event, data)

    def test_an_unreadable_meter_event_holds_an_error_code_from_the_meter_list(self):
        base = {"pool": "p", "read_at": "2026-12-27T10:00:00-05:00", "result": "unreadable"}
        event_names.check_data("meter", {**base, "error": "invalid_output"})
        self.assertEqual(self.refused("meter", base).details["key"], "error")
        self.assertEqual(self.refused("meter", {**base, "error": "boom"}).details["key"], "error")

    def test_an_ok_meter_event_needs_its_reading(self):
        base = {"pool": "p", "read_at": "2026-12-27T10:00:00-05:00", "result": "ok", "used": 1}
        self.assertEqual(self.refused("meter", base).details["key"], "start")

    def test_a_missing_key_a_stray_key_and_a_wrong_type_are_each_refused(self):
        missing = self.refused("miss", {"count": 1, "captain": "c", "reason": "r"})
        self.assertIn("data.rung is required", missing.message)
        stray = self.refused("ack", {"wake_id": "w", "kind": "x"})
        self.assertIn("not a key of this event", stray.message)
        self.assertEqual(stray.candidates, ["outcome", "wake_id"])
        self.assertIn("must be integer", self.refused("miss", {"count": "1", "captain": "c", "reason": "r",
                                                               "rung": "operator"}).message)
        self.assertIn("must be closed:ack_outcomes", self.refused("ack", {"wake_id": "w", "outcome": "maybe"}).message)

    def test_an_event_with_no_keys_refuses_a_stray_key_without_candidates(self):
        error = self.refused("note", {"bogus": 1})
        self.assertEqual(error.code, "validation_failed")
        self.assertIsNone(error.candidates)

    def test_the_data_must_be_a_mapping(self):
        self.assertIn("must be a mapping", self.refused("ack", ["w"]).message)

    def test_an_unlisted_event_is_refused(self):
        self.assertEqual(self.refused("nothing", {}).code, "validation_failed")


if __name__ == "__main__":
    unittest.main()
