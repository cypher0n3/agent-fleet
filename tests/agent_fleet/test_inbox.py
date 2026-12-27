"""Tests of the inbox paths and the message file format.

Cites R-MAIL-003, R-MAIL-004, R-MAIL-002, R-MAIL-005, R-FMT-010, R-FMT-013, OQ-11, OQ-17e, R-STATE-031.
"""

import os
import unittest
from unittest import mock

from agent_fleet_lib import yaml_subset
from agent_fleet_lib.errors import FleetError

from .support import START, FleetCase, inbox


class SlugTests(unittest.TestCase):
    """The id and its slug (OQ-17e)."""

    def test_slug_rules(self):
        self.assertEqual(inbox.slug("Review needed!"), "review-needed")
        self.assertEqual(inbox.slug(None), "message")
        self.assertEqual(inbox.slug("***"), "message")
        long = inbox.slug("a" * 39 + " bbbbbb")
        self.assertEqual(long, "a" * 39)
        self.assertEqual(len(inbox.slug("x" * 80)), 40)

    def test_id_is_time_sender_slug_with_no_recipient(self):
        self.assertEqual(inbox.message_id(START, "captain", "Review needed"),
                         "20261227T100000-0500-captain-review-needed")


class LayoutTests(FleetCase):
    """Creating the inbox layout and naming agents."""

    def test_ensure_creates_in_order_with_a_note_each_and_is_idempotent(self):
        notes = []
        paths = inbox.ensure(self.config, "worker1", False, notes)
        self.assertEqual([item["file"] for item in notes], [str(paths.home), str(paths.inbox), str(paths.read),
                                                            str(paths.inbox / ".gitignore")])
        self.assertEqual({item["code"] for item in notes}, {"created"})
        self.assertEqual((paths.inbox / ".gitignore").read_text(encoding="utf-8"), "*\n")
        again = []
        inbox.ensure(self.config, "worker1", False, again)
        self.assertEqual(again, [])

    def test_a_lane_agent_is_placed_in_its_lane_folder(self):
        paths = inbox.locate(self.config, "worker2")
        self.assertEqual(paths.home, self.dir / "agents" / "+crew" / "worker2")

    def test_an_existing_gitignore_is_unchanged_and_a_missing_one_added(self):
        paths = inbox.locate(self.config, "worker1")
        paths.read.mkdir(parents=True)
        (paths.inbox / ".gitignore").write_text("custom\n", encoding="utf-8")
        notes = []
        inbox.ensure(self.config, "worker1", False, notes)
        self.assertEqual(notes, [])
        self.assertEqual((paths.inbox / ".gitignore").read_text(encoding="utf-8"), "custom\n")
        (paths.inbox / ".gitignore").unlink()
        inbox.ensure(self.config, "worker1", False, notes)
        self.assertEqual(len(notes), 1)

    def test_a_dry_run_creates_nothing_and_notes_would_create(self):
        notes = []
        paths = inbox.ensure(self.config, "worker1", True, notes)
        self.assertEqual({item["code"] for item in notes}, {"would_create"})
        self.assertFalse(paths.home.exists())

    def test_a_file_where_a_folder_belongs_is_refused(self):
        paths = inbox.locate(self.config, "worker1")
        paths.home.mkdir(parents=True)
        paths.inbox.write_text("x", encoding="utf-8")
        with self.assertRaises(FleetError) as caught:
            inbox.ensure(self.config, "worker1", False, [])
        self.assertEqual(caught.exception.code, "config_invalid")

    def test_a_symlink_out_of_the_work_root_is_refused(self):
        outside = self.dir.parent / (self.dir.name + "-outside")
        outside.mkdir()
        self.addCleanup(outside.rmdir)
        home = self.dir / "agents" / "worker1"
        home.mkdir()
        (home / "_inbox").symlink_to(outside)
        self.addCleanup((home / "_inbox").unlink)
        with self.assertRaises(FleetError) as caught:
            inbox.locate(self.config, "worker1")
        self.assertEqual(caught.exception.code, "config_invalid")

    def test_a_read_folder_that_leaves_the_work_root_is_refused(self):
        outside = self.dir.parent / (self.dir.name + "-read")
        outside.mkdir()
        self.addCleanup(outside.rmdir)
        paths = inbox.locate(self.config, "worker1")
        paths.inbox.mkdir(parents=True)
        paths.read.symlink_to(outside)
        with self.assertRaises(FleetError) as caught:
            inbox.locate(self.config, "worker1")
        self.assertEqual(caught.exception.code, "config_invalid")

    def test_agent_names_match_in_any_case_and_note_a_changed_spelling(self):
        notes = []
        self.assertEqual(inbox.agent_key(self.config, "captain", notes), "Captain")
        self.assertEqual(notes[0]["code"], "normalized")
        self.assertEqual(inbox.agent_key(self.config, "Captain", notes), "Captain")
        self.assertEqual(len(notes), 1)

    def test_a_lane_is_not_an_address_and_an_unknown_name_is_refused(self):
        with self.assertRaises(FleetError) as lane:
            inbox.agent_key(self.config, "CREW", [])
        self.assertEqual((lane.exception.code, lane.exception.candidates), ("lane_not_address", ["worker2", "worker3"]))
        with self.assertRaises(FleetError) as unknown:
            inbox.agent_key(self.config, "nobody", [])
        self.assertEqual(unknown.exception.code, "agent_not_found")
        self.assertFalse((self.dir / "agents" / "nobody").exists())


class FileTests(FleetCase):
    """Message files: format, listing, writing, and moving."""

    def setUp(self):
        super().setUp()
        self.paths = inbox.ensure(self.config, "worker1", False, [])
        self.front = {"message_kind": "message", "id": "", "from": "captain@demo", "to": "worker1@demo",
                      "sent": "2026-12-27T10:00:00-05:00"}

    def write(self, title="Hi", front=None, body="text\n"):
        """Write one message at the fixed time."""
        return inbox.write_new(self.paths, START, "captain", title, front or self.front, body)

    def test_the_file_is_front_matter_then_the_body(self):
        path = self.write("Review needed", body="Please look.\n")
        text = path.read_text(encoding="utf-8")
        self.assertTrue(text.startswith("---\nschema: 1\nkind: agent-fleet-message\nmessage_kind: message\nid: "))
        self.assertTrue(text.endswith("---\nPlease look.\n"))
        item = inbox.read_item(path, True)
        self.assertEqual((item.id, item.body), ("20261227T100000-0500-captain-review-needed", "Please look.\n"))
        self.assertNotIn("subject", item.fields())

    def test_a_clash_takes_the_next_number_and_a_read_file_counts(self):
        first, second = self.write(), self.write()
        self.assertEqual(second.stem, first.stem + "-2")
        first.rename(self.paths.read / first.name)
        self.assertEqual(self.write().stem, first.stem + "-3")
        self.assertEqual(inbox.would_write(self.paths, START, "captain", "Hi").stem, first.stem + "-4")

    def test_a_lost_race_for_a_name_retries_with_the_next_one(self):
        real = os.link
        calls = []

        def link(source, target):
            if not calls:
                calls.append(target)
                self.paths.inbox.joinpath(target.name).write_text("x", encoding="utf-8")
            return real(source, target)

        with mock.patch("os.link", link):
            path = self.write()
        self.assertEqual(path.stem, calls[0].stem + "-2")
        self.assertEqual(list(self.paths.inbox.glob(".*.tmp")), [])

    def test_a_message_that_breaks_the_schema_is_not_written(self):
        with self.assertRaises(FleetError) as caught:
            self.write(front={**self.front, "message_kind": "other"})
        self.assertEqual(caught.exception.code, "validation_failed")
        self.assertEqual(list(self.paths.inbox.glob("*.md")), [])

    def test_listing_skips_hidden_files_and_folders_and_orders_oldest_first(self):
        (self.paths.inbox / ".hidden").write_text("x", encoding="utf-8")
        newer = self.write("b", {**self.front, "sent": "2026-12-27T11:00:00-05:00"})
        older = self.write("a")
        self.paths.read.joinpath("old.md").write_text(older.read_text(encoding="utf-8"), encoding="utf-8")
        self.assertEqual([item.path for item in inbox.items(self.paths)], [older, newer])
        shown = inbox.items(self.paths, True)
        self.assertEqual([(item.id[-3:], item.unread) for item in shown],
                         [("n-a", True), ("old", False), ("n-b", True)])

    def test_old_and_broken_files_are_refused(self):
        bad = self.paths.inbox / "old.md"
        bad.write_text("no header\n", encoding="utf-8")
        with self.assertRaises(FleetError) as old:
            inbox.items(self.paths)
        self.assertEqual(old.exception.code, "old_format")
        bad.write_text("---\nschema: 1\nkind: agent-fleet-message\nx: [unclosed\n---\nbody\n", encoding="utf-8")
        with self.assertRaises(FleetError) as yaml:
            inbox.items(self.paths)
        self.assertEqual(yaml.exception.code, "yaml_invalid")
        bad.write_text("---\nschema: 1\nkind: agent-fleet-message\nmessage_kind: message\n---\nbody\n",
                       encoding="utf-8")
        with self.assertRaises(FleetError) as schema:
            inbox.items(self.paths)
        self.assertEqual(schema.exception.code, "file_invalid")

    def test_the_lock_is_a_no_op_before_the_inbox_exists(self):
        with inbox.lock(inbox.locate(self.config, "worker3")):
            pass
        with inbox.lock(self.paths):
            self.assertTrue((self.paths.inbox / ".mail.lock").exists())

    def test_target_name_numbers_a_taken_name(self):
        (self.paths.read / "a.md").write_text("x", encoding="utf-8")
        self.assertEqual(inbox.target_name(self.paths.read, "a.md").name, "a-2.md")
        self.assertEqual(inbox.target_name(self.paths.read, "b.md").name, "b.md")

    def wake(self, state):
        """Write a wake file with the given state."""
        front = {**self.front, "message_kind": "wake", "state": state, "expires": "2026-12-27T12:00:00-05:00",
                 "reasons": [{"code": "routine_duties", "subject": "captain@demo"}]}
        return inbox.read_item(self.write("duties", front), True)

    def test_a_wake_file_state_moves_with_the_file(self):
        item = self.wake("unread")
        target = self.paths.read / item.path.name
        inbox.mark_read(item, target)
        self.assertFalse(item.path.exists())
        front = target.read_text(encoding="utf-8").split("\n---\n")[0].removeprefix("---\n")
        self.assertEqual(yaml_subset.loads(front)["state"], "read")

    def test_a_superseded_wake_file_and_a_message_move_unchanged(self):
        for item in (self.wake("superseded"), inbox.read_item(self.write("m"), True)):
            before = item.path.read_text(encoding="utf-8")
            target = self.paths.read / item.path.name
            inbox.mark_read(item, target)
            self.assertEqual(target.read_text(encoding="utf-8"), before)


if __name__ == "__main__":
    unittest.main()
