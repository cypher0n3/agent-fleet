"""Tests of the saved messages: one NDJSON file each, the saved message machine, and the sweep.

Cites R-FMT-027 (a saved message is one NDJSON record), R-FMT-016 and R-FMT-017 (one flat list for a pane; the record's
`state` is the only state), R-FMT-024 (a record is checked before it is written and when it is read), R-STATE-014 and
R-STATE-021 (the saved message machine and its dead reasons; a claim is taken under the record's lock), R-SEND-009 (a
claim older than 60 seconds is read as interrupted), R-SEND-016 (a 60 second repeat window, a 20 character minimum),
R-FMT-014 (stored times are ISO 8601 with the local offset), R-COMPAT-002 (an unreadable or old file is reported and
never changed), R-OUT-012 (a stray file is a warning).
"""

import json
import unittest
from unittest import mock

from agent_fleet_lib.errors import FleetError
from herdr_lib import pending
from herdr_lib.stamps import instant

from .support import EPOCH, HerdrCase


class StoreCase(HerdrCase):
    """A store for `w1:p2` in the state folder."""

    def setUp(self):
        super().setUp()
        self.store = pending.Store(self.state, "w1:p2")

    def record(self, message_id="a", created=EPOCH, ttl=1800.0, **changes):
        """Return a new waiting record."""
        base = {"id": message_id, "target": "worker@demo", "pane": "w1:p2", "from": "captain@demo",
                "from_pane": "w1:p1",
                "text": "Please review the change.", "digest": pending.digest_of("Please review the change."),
                "created_at": instant(created), "expires_at": instant(created + ttl), "claimed_at": None,
                "sent_at": None, "attempts": 0, "last_refusal": None, "reported_at": None, "tier": 1}
        base.update(changes)
        return base

    def saved(self, message_id="a", **changes):
        """Save a record and return it."""
        item = self.record(message_id, **changes)
        self.store.save(item)
        return item


class NameTests(unittest.TestCase):
    """The names of folders, ids, and digests."""

    def test_a_pane_id_and_its_folder_name_convert_both_ways(self):
        self.assertEqual(pending.dir_name("w1:p2"), "w1-p2")
        self.assertEqual(pending.pane_of("w1-p2"), "w1:p2")
        self.assertEqual(pending.pane_of("odd"), "odd")

    def test_a_digest_depends_on_the_text_and_the_pointer(self):
        self.assertEqual(len(pending.digest_of("x")), 16)
        self.assertNotEqual(pending.digest_of("x"), pending.digest_of("x", "REPORT: p"))
        self.assertEqual(pending.digest_of("x"), pending.digest_of("x", None))

    def test_a_summary_cuts_the_text_to_a_preview(self):
        base = {"text": "short", "id": "a", "state": "waiting", "from": "a@b", "attempts": 0, "sent_at": None}
        self.assertEqual(pending.summarize(base)["text_preview"], "short")
        self.assertNotIn("sent_at", pending.summarize(base))
        self.assertTrue(pending.summarize({**base, "text": "x" * 100})["text_preview"].endswith("..."))


class SaveTests(StoreCase):
    """Saving and reading."""

    def test_a_saved_message_is_one_ndjson_line_with_its_header_and_private_modes(self):
        self.saved()
        path = self.state / "w1-p2" / "a.ndjson"
        text = path.read_text(encoding="utf-8")
        self.assertEqual(text.count("\n"), 1)
        document = json.loads(text)
        self.assertEqual((document["schema"], document["kind"], document["state"]), (1, "agent-fleet-saved-message",
                                                                                     "waiting"))
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(path.parent.stat().st_mode & 0o777, 0o700)

    def test_a_saved_message_reads_back_without_its_header(self):
        self.saved()
        found = self.store.get("a")
        self.assertEqual((found["state"], found["text"]), ("waiting", "Please review the change."))
        self.assertNotIn("schema", found)

    def test_records_come_back_oldest_first(self):
        self.saved("b", created=EPOCH + 5)
        self.saved("a", created=EPOCH)
        self.assertEqual([r["id"] for r in self.store.waiting()], ["a", "b"])
        self.assertEqual(self.store.in_state("sent"), [])

    def test_a_store_with_no_folder_has_no_records(self):
        self.assertEqual(self.store.records(), [])

    def test_a_file_that_vanishes_between_the_listing_and_the_read_is_skipped(self):
        self.saved()
        with mock.patch.object(pending.envelope, "load_records", side_effect=FleetError("file_missing", "gone")):
            self.assertEqual(self.store.records(), [])
        self.assertEqual(self.store.warnings, [])

    def test_an_id_with_a_folder_part_is_refused(self):
        for bad in ("../x", "a/b", ""):
            with self.assertRaises(FleetError) as caught:
                self.store.path(bad)
            self.assertEqual(caught.exception.code, "message_unknown")

    def test_a_record_that_breaks_the_schema_is_not_written(self):
        with self.assertRaises(FleetError) as caught:
            self.store.save(self.record(tier=9))
        self.assertEqual(caught.exception.code, "validation_failed")
        self.assertEqual(self.store.records(), [])

    def test_a_new_id_gets_a_suffix_after_a_clash_in_the_same_second(self):
        first = self.store.new_id(EPOCH)
        self.saved(first)
        second = self.store.new_id(EPOCH)
        self.assertEqual(second, f"{first}-2")
        self.assertEqual(first[:8], "20270115")

    def test_a_bad_file_is_a_warning_and_is_never_changed_or_dropped(self):
        self.saved()
        bad = self.state / "w1-p2" / "bad.ndjson"
        bad.write_text("not json\n", encoding="utf-8")
        two = self.state / "w1-p2" / "two.ndjson"
        two.write_text((self.state / "w1-p2" / "a.ndjson").read_text() * 2, encoding="utf-8")
        old = self.state / "w1-p2" / "old.ndjson"
        old.write_text('{"message_id": "x"}\n', encoding="utf-8")
        self.assertEqual([r["id"] for r in self.store.records()], ["a"])
        self.assertEqual(len(self.store.warnings), 3)
        self.assertTrue(all({"code", "subject", "message"} <= set(w) for w in self.store.warnings))
        self.store.sweep(EPOCH + 10 ** 9)
        self.assertEqual(bad.read_text(encoding="utf-8"), "not json\n")
        self.assertTrue(two.exists() and old.exists())


class MachineTests(StoreCase):
    """The transitions of the saved message machine."""

    def test_a_claim_then_a_send_ends_in_sent_with_the_time_and_tier(self):
        self.saved()
        claimed = self.store.claim("a", EPOCH + 1)
        self.assertEqual((claimed["state"], claimed["claimed_at"]), ("claimed", instant(EPOCH + 1)))
        sent = self.store.mark_sent("a", EPOCH + 2, tier=2)
        self.assertEqual((sent["state"], sent["sent_at"], sent["tier"]), ("sent", instant(EPOCH + 2), 2))

    def test_only_one_of_two_claims_wins(self):
        self.saved()
        self.assertIsNotNone(self.store.claim("a", EPOCH))
        self.assertIsNone(self.store.claim("a", EPOCH))

    def test_a_missing_message_cannot_be_claimed_or_changed(self):
        self.assertIsNone(self.store.claim("nope", EPOCH))
        self.assertIsNone(self.store.drop("nope", EPOCH))

    def test_an_unreadable_message_cannot_be_claimed(self):
        self.saved()
        (self.state / "w1-p2" / "a.ndjson").write_text("garbage\n", encoding="utf-8")
        self.assertIsNone(self.store.claim("a", EPOCH))

    def test_a_waiting_message_dies_unsent_and_a_claimed_one_possibly_delivered(self):
        self.saved("a")
        self.saved("b")
        dead = self.store.kill("a", EPOCH, "expired")
        self.assertEqual((dead["state"], dead["dead_reason"]), ("dead_unsent", "expired"))
        self.store.claim("b", EPOCH)
        dead = self.store.kill("b", EPOCH, "send_failed")
        self.assertEqual((dead["state"], dead["dead_reason"]), ("dead_possibly_delivered", "send_failed"))

    def test_a_failed_message_keeps_the_refusal_that_killed_it(self):
        self.saved()
        dead = self.store.kill("a", EPOCH, "failed", refusal_reason="no_profile")
        self.assertEqual((dead["dead_reason"], dead["refusal_reason"]), ("failed", "no_profile"))

    def test_a_claimed_message_cannot_die_unsent_nor_a_waiting_one_possibly_delivered(self):
        self.saved()
        self.assertIsNone(self.store.kill("a", EPOCH, "interrupted_during_send"))
        self.store.claim("a", EPOCH)
        self.assertIsNone(self.store.kill("a", EPOCH, "expired"))

    def test_a_dead_reason_that_does_not_belong_to_the_state_breaks_the_schema(self):
        self.saved()
        with self.assertRaises(FleetError):
            self.store.change("a", {"dead_reason": "bogus"}, state="dead_unsent", source=("waiting",))

    def test_a_change_the_machine_does_not_allow_is_refused(self):
        self.saved()
        with self.assertRaises(FleetError) as caught:
            self.store.change("a", {}, state="sent")
        self.assertEqual(caught.exception.code, "transition_refused")

    def test_a_drop_ends_a_waiting_message_and_never_a_claimed_one(self):
        self.saved("a")
        self.saved("b")
        self.assertEqual(self.store.drop("a", EPOCH)["state"], "dropped")
        self.store.claim("b", EPOCH)
        self.assertIsNone(self.store.drop("b", EPOCH))

    def test_a_refusal_is_recorded_on_a_waiting_message_only(self):
        self.saved()
        refusal = {"at": instant(EPOCH), "status": "idle", "reason": "typed_text", "detail": "x"}
        self.store.note_refusal("a", 3, refusal)
        found = self.store.get("a")
        self.assertEqual((found["attempts"], found["last_refusal"]), (3, refusal))
        self.store.claim("a", EPOCH)
        self.store.note_refusal("a", 4, refusal)
        self.assertEqual(self.store.get("a")["attempts"], 3)


class RepeatTests(StoreCase):
    """recent, the repeat check."""

    def test_the_same_digest_and_sender_within_the_window_is_a_repeat(self):
        self.saved()
        digest = pending.digest_of("Please review the change.")
        self.assertEqual(self.store.recent(digest, "captain@demo", EPOCH + 59)["id"], "a")
        self.assertIsNone(self.store.recent(digest, "captain@demo", EPOCH + 61))
        self.assertIsNone(self.store.recent(digest, "other@demo", EPOCH + 1))
        self.assertIsNone(self.store.recent("other", "captain@demo", EPOCH + 1))

    def test_a_sent_message_counts_from_when_it_was_sent_and_a_dead_one_never(self):
        self.saved("a")
        self.store.claim("a", EPOCH + 100)
        self.store.mark_sent("a", EPOCH + 100)
        digest = pending.digest_of("Please review the change.")
        self.assertIsNotNone(self.store.recent(digest, "captain@demo", EPOCH + 150))
        self.saved("b", digest="d2")
        self.store.kill("b", EPOCH, "expired")
        self.assertIsNone(self.store.recent("d2", "captain@demo", EPOCH + 1))

    def test_no_sender_matches_an_empty_sender(self):
        self.saved(**{"from": ""})
        self.assertIsNotNone(self.store.recent(pending.digest_of("Please review the change."), None, EPOCH))


class SweepTests(StoreCase):
    """sweep, unreported_dead, and all_stores."""

    def test_a_message_past_its_expiry_dies_as_expired(self):
        self.saved(ttl=100)
        self.store.sweep(EPOCH + 99)
        self.assertEqual(self.store.get("a")["state"], "waiting")
        self.store.sweep(EPOCH + 101)
        self.assertEqual((self.store.get("a")["state"], self.store.get("a")["dead_reason"]), ("dead_unsent", "expired"))

    def test_a_claim_older_than_a_minute_is_read_as_interrupted_and_never_sent_again(self):
        self.saved()
        self.store.claim("a", EPOCH)
        self.store.sweep(EPOCH + 59)
        self.assertEqual(self.store.get("a")["state"], "claimed")
        self.store.sweep(EPOCH + 61)
        found = self.store.get("a")
        self.assertEqual((found["state"], found["dead_reason"]), ("dead_possibly_delivered", "interrupted_during_send"))

    def test_finished_records_are_removed_after_their_retention(self):
        for name in ("sent", "dropped", "dead"):
            self.saved(name)
        self.store.claim("sent", EPOCH)
        self.store.mark_sent("sent", EPOCH)
        self.store.drop("dropped", EPOCH)
        self.store.kill("dead", EPOCH, "expired")
        self.store.sweep(EPOCH + 3599)
        self.assertEqual(len(self.store.records()), 3)
        self.store.sweep(EPOCH + 3601)
        self.assertEqual([r["id"] for r in self.store.records()], ["dead"])
        self.store.sweep(EPOCH + 7 * 86400 + 1)
        self.assertEqual(self.store.records(), [])
        self.assertEqual(list((self.state / "w1-p2").glob("*.lock")), [])

    def test_a_dead_message_is_reported_once(self):
        self.saved()
        self.store.kill("a", EPOCH, "expired")
        first = self.store.unreported_dead(EPOCH + 5)
        self.assertEqual([item["id"] for item in first], ["a"])
        self.assertEqual(self.store.unreported_dead(EPOCH + 6), [])
        self.assertEqual(self.store.get("a")["reported_at"], instant(EPOCH + 5))

    def test_every_pane_folder_is_a_store_and_other_folders_are_not(self):
        self.saved()
        (self.state / "w2-p3").mkdir()
        (self.state / "default").mkdir()
        (self.state / "note.txt").write_text("x", encoding="utf-8")
        self.assertEqual([s.pane for s in pending.all_stores(self.state)], ["w1:p2", "w2:p3"])
        self.assertEqual(pending.all_stores(self.root / "missing"), [])


if __name__ == "__main__":
    unittest.main()
