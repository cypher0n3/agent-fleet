"""Tests of the event log file: entries, folding, rotation, and the check after every append.

Cites R-FMT-002, R-FMT-004, R-FMT-030, R-STATE-026, R-FMT-024, R-FMT-027.
"""

import unittest

from agent_fleet_lib import yaml_subset
from agent_fleet_lib.errors import FleetError

from .event_support import EventCase, event_writer

AT = "2026-12-27T10:00:00-05:00"


def entry(event="meter_up", subject="p", at=AT, **data):
    """Return a valid entry of the `meter_up` event."""
    return event_writer.make_entry(at, event, subject, "captain@demo", data or {"pool": "p"}, None)


class SingleLineTests(unittest.TestCase):
    """The detail is one printable line."""

    def test_breaks_fold_with_a_note_and_the_ends_are_dropped(self):
        notes = []
        self.assertEqual(event_writer.single_line("\na\r\n  b \n\n c\n", "text", notes), "a / b / c")
        self.assertEqual(notes[0]["code"], "folded_breaks")

    def test_one_line_is_unchanged_and_noted_nowhere(self):
        notes = []
        self.assertEqual(event_writer.single_line("plain text", "text", notes), "plain text")
        self.assertEqual(notes, [])

    def test_an_empty_text_and_a_control_character_are_refused(self):
        for text in ("", " \n ", "a\x1b[31mb", "a\tb"):
            with self.subTest(text=text), self.assertRaises(FleetError) as caught:
                event_writer.single_line(text, "text", [])
            self.assertEqual(caught.exception.code, "validation_failed")


class EntryTests(unittest.TestCase):
    """One entry."""

    def test_the_fields_come_in_the_published_order_and_detail_is_last(self):
        made = event_writer.make_entry(AT, "ack", "w1", None, {"wake_id": "w1"}, "seen")
        self.assertEqual(list(made), ["at", "event", "subject", "actor", "data", "detail"])
        self.assertNotIn("detail", event_writer.make_entry(AT, "ack", "w1", None, {"wake_id": "w1"}, None))

    def test_a_note_needs_its_detail(self):
        with self.assertRaises(FleetError):
            event_writer.make_entry(AT, "note", "s", None, {}, None)
        self.assertEqual(event_writer.make_entry(AT, "note", "s", None, {}, "hello")["detail"], "hello")

    def test_a_bad_event_a_bad_subject_and_bad_data_are_refused(self):
        for args in (("nothing", "s", {}), ("ack", "a\nb", {"wake_id": "w"}), ("ack", "s", {})):
            with self.subTest(args=args), self.assertRaises(FleetError):
                event_writer.make_entry(AT, args[0], args[1], None, args[2], None)


class LimitTests(EventCase):
    """The limits come from the policy, with defaults."""

    def policy(self, text):
        """Write the fleet's policy file."""
        path = self.dir / "xdg" / "agent-fleet" / "fleets" / "demo" / "policy.yaml"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def limits(self):
        """Return the limits and their notes."""
        notes = []
        return event_writer.limits_from_policy(self.env, "demo", notes), notes

    def test_no_policy_gives_the_defaults_silently(self):
        self.assertEqual(self.limits(), (event_writer.Limits(2000, 10), []))

    def test_the_policy_values_are_used(self):
        self.policy("quartermaster:\n  event_log:\n    max_entries: 5\nbackups:\n  keep: 2\n")
        self.assertEqual(self.limits(), (event_writer.Limits(5, 2), []))

    def test_a_policy_without_the_keys_gives_the_defaults(self):
        self.policy("quartermaster:\n  other: 1\nbackups: 3\n")
        self.assertEqual(self.limits(), (event_writer.Limits(2000, 10), []))

    def test_a_bad_value_is_a_default_with_a_note(self):
        self.policy("quartermaster:\n  event_log:\n    max_entries: 0\nbackups:\n  keep: yes\n")
        limits, notes = self.limits()
        self.assertEqual(limits, event_writer.Limits())
        self.assertEqual([note["switch"] for note in notes], ["quartermaster.event_log.max_entries", "backups.keep"])

    def test_an_unreadable_or_non_mapping_policy_is_a_default_with_a_note(self):
        for text in ("a: [", "- 1\n"):
            with self.subTest(text=text):
                self.policy(text)
                limits, notes = self.limits()
                self.assertEqual((limits, notes[0]["code"]), (event_writer.Limits(), "defaulted"))


class AppendTests(EventCase):
    """Appending, rotating, and refusing."""

    def add(self, count=1, limits=None, subject="p", at=AT):
        """Append entries."""
        for _ in range(count):
            event_writer.append(self.log, entry(subject=subject, at=at), limits or event_writer.Limits(), [])

    def test_the_first_append_creates_the_file_with_its_header(self):
        self.add()
        body = yaml_subset.loads(self.log.read_text(encoding="utf-8"))
        self.assertEqual((body["schema"], body["kind"], len(body["events"])), (1, "agent-fleet-event-log", 1))
        self.assertEqual(list(body["events"][0]), ["at", "event", "subject", "actor", "data"])

    def test_entries_are_added_in_order(self):
        for number in range(3):
            self.add(subject=f"p{number}")
        self.assertEqual([item["subject"] for item in self.events()], ["p0", "p1", "p2"])

    def test_a_full_log_is_renamed_and_the_new_one_starts_with_the_new_entry_only(self):
        limits = event_writer.Limits(max_entries=2, keep=5)
        self.add(2, limits, at="2026-12-27T10:00:00-05:00")
        self.add(1, limits, subject="new", at="2026-12-27T10:05:00-05:00")
        rotated = sorted(self.log.parent.glob("event_log-*.yaml"))
        self.assertEqual([item.name for item in rotated], ["event_log-20261227T100500-0500.yaml"])
        self.assertEqual([item["subject"] for item in self.events()], ["new"])
        self.assertEqual(len(yaml_subset.loads(rotated[0].read_text(encoding="utf-8"))["events"]), 2)

    def test_rotations_beyond_keep_are_deleted_oldest_first_and_a_same_second_name_gets_a_number(self):
        limits = event_writer.Limits(max_entries=1, keep=2)
        for minute in (1, 2, 3, 3, 4):
            self.add(1, limits, at=f"2026-12-27T10:0{minute}:00-05:00")
            self.add(1, limits, at=f"2026-12-27T10:0{minute}:00-05:00")
        names = sorted(item.name for item in self.log.parent.glob("event_log-*.yaml"))
        self.assertEqual(len(names), 2)
        self.assertTrue(all("T1004" in name for name in names), names)
        self.assertIn("event_log-20261227T100400-0500-2.yaml", names)

    def test_a_stored_entry_that_breaks_the_list_is_a_file_invalid_error_and_nothing_changes(self):
        self.add()
        self.log.write_text(self.log.read_text(encoding="utf-8").replace("meter_up", "meter_upp"), encoding="utf-8")
        before = self.log.read_text(encoding="utf-8")
        with self.assertRaises(FleetError) as caught:
            self.add()
        self.assertEqual((caught.exception.code, caught.exception.details["entry"]), ("file_invalid", 1))
        self.assertEqual(self.log.read_text(encoding="utf-8"), before)

    def test_an_entry_that_fails_the_schema_leaves_the_content(self):
        self.add()
        before = self.log.read_text(encoding="utf-8")
        bad = {**entry(), "actor": "nobody"}
        with self.assertRaises(FleetError):
            event_writer.append(self.log, bad, event_writer.Limits(), [])
        self.assertEqual(self.log.read_text(encoding="utf-8"), before)

    def test_a_file_of_another_kind_is_refused(self):
        self.log.parent.mkdir(parents=True)
        self.log.write_text("schema: 1\nkind: agent-fleet-todo\nevents: []\n", encoding="utf-8")
        with self.assertRaises(FleetError):
            self.add()


if __name__ == "__main__":
    unittest.main()
