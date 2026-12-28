"""Tests of the saved messages: one flat NDJSON record each in one file, the saved message machine, and the sweep.

Cites R-FMT-027 (a saved message is one NDJSON record), R-FMT-016 and R-FMT-017 and OQ-17d (one flat record per
message appended to one file under its lock, no folders; the record's `state` is the only state), R-FMT-024 (a record
is checked before it is written and when it is read), R-STATE-014 and
R-STATE-021 (the saved message machine and its dead reasons; a claim is taken under the file's lock), R-SEND-009 (a
claim older than 60 seconds is read as interrupted), R-SEND-016 (a 60 second repeat window, a 20 character minimum),
R-FMT-014 (stored times are ISO 8601 with the local offset), R-COMPAT-002 (an unreadable or old file is reported and
never changed), R-OUT-012 (an unreadable file is a warning).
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
                "sent_at": None, "attempts": 0, "last_refusal": None, "reported_at": None, "tier": 1,
                "ended_at": None}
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

    def test_saved_messages_are_flat_ndjson_lines_in_one_file_with_private_modes(self):
        self.saved()
        self.saved("b", created=EPOCH + 1)
        other = pending.Store(self.state, "w3:p1")
        other.save(self.record("c", pane="w3:p1"))
        path = self.state / "saved-messages.ndjson"
        lines = path.read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(lines), 3)
        document = json.loads(lines[0])
        self.assertEqual((document["schema"], document["kind"], document["state"]),
                         (1, "agent-fleet-saved-message", "waiting"))
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(path.parent.stat().st_mode & 0o777, 0o700)
        self.assertEqual([item.name for item in self.state.iterdir() if item.is_dir()], [])
        self.assertEqual([r["id"] for r in self.store.records()], ["a", "b"])
        self.assertEqual([r["id"] for r in other.records()], ["c"])

    def test_a_change_rewrites_the_record_in_place_and_keeps_the_others(self):
        self.saved()
        self.saved("b", created=EPOCH + 1)
        self.store.claim("a", EPOCH + 2)
        ids = [json.loads(line)["id"] for line in (self.state / "saved-messages.ndjson").read_text().splitlines()]
        self.assertEqual(ids, ["a", "b"])
        self.assertEqual(self.store.get("b")["state"], "waiting")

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

    def test_a_store_with_no_file_has_no_records(self):
        self.assertEqual(self.store.records(), [])

    def test_a_file_that_vanishes_before_the_read_has_no_records_and_no_warning(self):
        self.saved()
        with mock.patch.object(pending.envelope, "load_records", side_effect=FleetError("file_missing", "gone")):
            self.assertEqual(self.store.records(), [])
        self.assertEqual(self.store.warnings, [])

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

    def test_an_unreadable_file_is_a_warning_and_is_never_changed(self):
        self.saved()
        path = self.state / "saved-messages.ndjson"
        good = path.read_text(encoding="utf-8")
        path.write_text(good + "not json\n", encoding="utf-8")
        broken = path.read_text(encoding="utf-8")
        self.assertEqual(self.store.records(), [])
        self.assertEqual(self.store.panes(), [])
        self.assertEqual(len(self.store.warnings), 2)
        self.assertTrue(all({"code", "subject", "message"} <= set(w) for w in self.store.warnings))
        self.store.sweep(EPOCH + 10 ** 9)
        self.assertEqual(path.read_text(encoding="utf-8"), broken)

    def test_an_unreadable_file_refuses_a_save_or_a_change_and_stays_as_it_was(self):
        self.saved()
        path = self.state / "saved-messages.ndjson"
        path.write_text("not json\n", encoding="utf-8")
        with self.assertRaises(FleetError):
            self.store.save(self.record("b"))
        with self.assertRaises(FleetError):
            self.store.claim("a", EPOCH)
        self.assertEqual(path.read_text(encoding="utf-8"), "not json\n")

    def test_a_record_of_a_file_of_another_kind_is_refused(self):
        path = self.state / "saved-messages.ndjson"
        path.parent.mkdir(parents=True)
        path.write_text('{"message_id": "x"}\n', encoding="utf-8")
        self.assertEqual(self.store.records(), [])
        self.assertEqual(len(self.store.warnings), 1)


class LockedSaveTests(StoreCase):
    """Saving checks the whole file and allocates the id while it holds the lock."""

    def test_two_saves_with_the_same_chosen_id_get_two_ids(self):
        other = pending.Store(self.state, "w1:p2")
        first, second = self.record("same"), self.record("same")
        self.store.save(first)
        other.save(second)
        self.assertEqual(first["id"], "same")
        self.assertEqual(second["id"], "20270115T030000-0500")
        self.assertEqual(len({r["id"] for r in self.store.records()}), 2)

    def test_a_clash_among_many_saves_numbers_the_later_ones(self):
        ids = []
        for _ in range(3):
            item = self.record("20270115T030000-0500")
            self.store.save(item)
            ids.append(item["id"])
        self.assertEqual(ids, ["20270115T030000-0500", "20270115T030000-0500-2", "20270115T030000-0500-3"])

    def test_a_corrupt_later_line_stops_a_save_and_the_file_is_not_changed(self):
        self.saved()
        path = self.state / "saved-messages.ndjson"
        broken = path.read_text(encoding="utf-8") + "junk\n"
        path.write_text(broken, encoding="utf-8")
        with self.assertRaises(FleetError):
            self.store.save(self.record("b"))
        self.assertEqual(path.read_text(encoding="utf-8"), broken)

    def test_strict_reads_raise_where_plain_reads_report_a_warning(self):
        self.saved()
        (self.state / "saved-messages.ndjson").write_text("junk\n", encoding="utf-8")
        self.assertEqual(self.store.waiting(), [])
        with self.assertRaises(FleetError):
            self.store.waiting(strict=True)


class SchemaStateTests(StoreCase):
    """The dead reason belongs to the state (R-STATE-021)."""

    def written(self, **changes):
        """Try to save a record with changes and return the error code, or None."""
        item = self.record(**changes)
        try:
            self.store.save(item)
        except FleetError as error:
            return error.code
        return None

    def test_a_dead_reason_outside_its_state_is_refused(self):
        bad = [("waiting", "expired"), ("claimed", "expired"), ("sent", "expired"), ("dropped", "send_failed"),
               ("dead_unsent", "send_failed"), ("dead_possibly_delivered", "expired")]
        for state, reason in bad:
            with self.subTest(state=state, reason=reason):
                self.assertEqual(self._check(state, reason), "validation_failed")

    def _check(self, state, reason, **more):
        item = self.record("x", **more)
        if reason:
            item["dead_reason"] = reason
        item["state"] = state
        if state not in ("waiting", "claimed") and "ended_at" not in more:
            item["ended_at"] = "2027-01-15T03:00:00-05:00"
        document = {"schema": 1, "kind": pending.KIND, **item}
        try:
            pending.schema_lite.check(pending.schema(), document, "x")
        except FleetError as error:
            return error.code
        return None

    def test_each_dead_state_needs_a_reason_of_its_own_list(self):
        self.assertIsNone(self._check("dead_unsent", "expired"))
        self.assertIsNone(self._check("dead_unsent", "failed", refusal_reason="working"))
        self.assertIsNone(self._check("dead_possibly_delivered", "send_failed"))
        for state in ("dead_unsent", "dead_possibly_delivered"):
            item = self.record("x")
            item["state"] = state
            with self.assertRaises(FleetError):
                pending.schema_lite.check(pending.schema(), {"schema": 1, "kind": pending.KIND, **item}, "x")

    def test_a_refusal_reason_goes_with_failed_and_nothing_else(self):
        self.assertEqual(self._check("dead_unsent", "failed"), "validation_failed")
        for reason in ("expired", "target_gone", "sender_name_cutover"):
            with self.subTest(reason=reason):
                self.assertEqual(self._check("dead_unsent", reason, refusal_reason="working"), "validation_failed")
                self.assertIsNone(self._check("dead_unsent", reason))
        self.assertEqual(self._check("dead_possibly_delivered", "send_failed", refusal_reason="x"), "validation_failed")

    def test_ended_at_is_null_while_live_and_a_time_after(self):
        self.assertEqual(self._check("waiting", None, ended_at="2027-01-15T03:00:00-05:00"), "validation_failed")
        self.assertEqual(self._check("sent", None, ended_at=None), "validation_failed")
        self.assertIsNone(self._check("sent", None))
        self.assertIsNone(self._check("claimed", None, ended_at=None))

    def test_a_live_record_with_no_dead_reason_is_accepted_and_a_new_one_must_carry_ended_at(self):
        self.assertIsNone(self.written())
        item = self.record("y")
        del item["ended_at"]
        with self.assertRaises(FleetError):
            self.store.save(item)


class RepairTests(StoreCase):
    """A stored record is repaired before it is refused (OQ-05)."""

    def test_a_record_with_no_ended_at_reads_as_null_with_one_defaulted_note(self):
        self.saved("a")
        self.saved("b", created=EPOCH + 1)
        path = self.state / "saved-messages.ndjson"
        lines = []
        for line in path.read_text(encoding="utf-8").splitlines():
            document = json.loads(line)
            del document["ended_at"]
            lines.append(json.dumps(document))
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        self.assertEqual([r["ended_at"] for r in self.store.records()], [None, None])
        self.assertEqual([(n["code"], n["step"]) for n in self.store.notes], [("defaulted", "default_filled")])
        self.assertEqual(self.store.warnings, [])

    def test_what_the_store_writes_reads_back_with_no_note_of_key_order(self):
        self.saved("a")
        self.store.claim("a", EPOCH + 1)
        self.store.kill("a", EPOCH + 2, "send_failed")
        self.assertEqual(len(self.store.records()), 1)
        self.assertEqual(self.store.notes, [])

    def _without_ended_at(self):
        path = self.state / "saved-messages.ndjson"
        document = json.loads(path.read_text(encoding="utf-8"))
        del document["ended_at"]
        path.write_text(json.dumps(document) + "\n", encoding="utf-8")

    def test_a_sent_record_with_no_ended_at_ends_when_it_was_sent_with_a_repaired_note(self):
        self.saved("a")
        self.store.claim("a", EPOCH + 1)
        self.store.mark_sent("a", EPOCH + 2, tier=1)
        self._without_ended_at()
        self.assertEqual(self.store.records()[0]["ended_at"], instant(EPOCH + 2))
        self.assertEqual([(n["code"], n["step"]) for n in self.store.notes], [("repaired", "derived")])

    def test_a_dropped_or_dead_record_with_no_ended_at_is_refused_with_the_remedy(self):
        for ending in ("drop", "kill"):
            with self.subTest(ending=ending):
                self.state.joinpath("saved-messages.ndjson").unlink(missing_ok=True)
                self.saved("a")
                if ending == "drop":
                    self.store.drop("a", EPOCH + 1)
                else:
                    self.store.kill("a", EPOCH + 1, "expired")
                self._without_ended_at()
                with self.assertRaises(FleetError) as caught:
                    self.store.records(strict=True)
                self.assertEqual((caught.exception.code, caught.exception.retryable), ("input_unrecognized", True))
                self.assertEqual(caught.exception.subject, "a")
                self.assertIn("ended_at", caught.exception.remedies[0]["label"])

    def test_a_repaired_record_is_written_whole_by_the_next_change(self):
        self.saved("a")
        path = self.state / "saved-messages.ndjson"
        document = json.loads(path.read_text(encoding="utf-8"))
        del document["ended_at"]
        path.write_text(json.dumps(document) + "\n", encoding="utf-8")
        self.assertIsNotNone(self.store.claim("a", EPOCH + 1))
        self.assertIn("ended_at", json.loads(path.read_text(encoding="utf-8")))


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

    def test_a_dead_message_is_reported_once(self):
        self.saved()
        self.store.kill("a", EPOCH, "expired")
        first = self.store.unreported_dead(EPOCH + 5)
        self.assertEqual([item["id"] for item in first], ["a"])
        self.assertEqual(self.store.unreported_dead(EPOCH + 6), [])
        self.assertEqual(self.store.get("a")["reported_at"], instant(EPOCH + 5))

    def test_every_pane_with_a_message_is_a_store_and_a_missing_or_broken_file_is_none_or_a_warning(self):
        self.saved()
        other = pending.Store(self.state, "w2:p3")
        other.save(self.record("z", pane="w2:p3"))
        stores, warnings = pending.all_stores(self.state)
        self.assertEqual(([s.pane for s in stores], warnings), (["w1:p2", "w2:p3"], []))
        self.assertEqual(pending.all_stores(self.root / "missing"), ([], []))
        (self.state / "saved-messages.ndjson").write_text("junk\n", encoding="utf-8")
        stores, warnings = pending.all_stores(self.state)
        self.assertEqual((stores, len(warnings)), ([], 1))


if __name__ == "__main__":
    unittest.main()
