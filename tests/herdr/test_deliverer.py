"""Tests of the background deliverer.

Cites R-STATE-014 (the saved message and deliverer machines), R-STATE-021 (a message still refused at its expiry
dies as `expired`; a pane herdr no longer lists kills its messages as `target_gone`; any other hard refusal kills the
message as `failed` with the refusal's reason), R-SEND-009 (a stale claim is retired before every attempt), R-SEND-010
(the steer method runs here as in `prompt`), R-OUT-018 (every event is a record of the log), R-IMPL-003 (a herdr
failure is retried after a pause).
"""

import unittest
from unittest import mock

from agent_fleet_lib import envelope, schema_lite
from agent_fleet_lib.errors import FleetError
from herdr_lib import deliverer, handoff
from herdr_lib.outcomes import refuse
from herdr_lib.waiting import WaitTimeout

from .support import EPOCH, agent, prompt_args
from .test_pending import StoreCase


class DeliverCase(StoreCase):
    """A saved message for `w1:p2` and a deliverer run."""

    def run_deliver(self):
        """Run the deliverer for the pane."""
        return deliverer.run_deliver(self.ctx, prompt_args(pane="w1:p2"))

    def events(self):
        """Return the event names in the log."""
        schema = schema_lite.load_schema(handoff.SCHEMA_PATH)
        return [item["event"] for item in envelope.load(handoff.log_path(self.store), schema)["records"]]

    def busy(self):
        """Make the input box hold unsent text."""
        self.set_screen("claude_typed.ansi")


class DeliverTests(DeliverCase):
    """Delivery."""

    def test_a_waiting_message_is_sent_and_the_events_are_logged(self):
        self.saved(created=self.clock.now, text="Hello from a saved message.")
        report, code = self.run_deliver()
        self.assertEqual((code, report["result"], report["events"]), (0, "done", ["sent"]))
        self.assertEqual(self.herdr.sent, [["agent", "prompt", "w1:p2", "Hello from a saved message."]])
        self.assertEqual(self.store.get("a")["state"], "sent")
        self.assertEqual(self.events(), ["claimed", "sent"])

    def test_messages_go_oldest_first_with_their_saved_options(self):
        self.saved("b", created=EPOCH + 1, text="Second saved message here.", tui="claude")
        self.saved("a", created=EPOCH, text="First saved message right here.")
        report, _ = self.run_deliver()
        self.assertEqual(report["events"], ["sent", "sent"])
        self.assertEqual([call[3] for call in self.herdr.sent],
                         ["First saved message right here.", "Second saved message here."])
        self.assertEqual(self.herdr.sent[1][:2], ["pane", "run"])

    def test_nothing_waiting_does_nothing_and_a_held_lock_ends_the_run_at_once(self):
        self.assertEqual(self.run_deliver()[0]["events"], [])
        self.saved()
        lock = handoff.PaneLock(self.store)
        lock.acquire()
        self.addCleanup(lock.release)
        self.assertEqual(self.run_deliver()[0]["events"], [])
        self.assertEqual(self.store.get("a")["state"], "waiting")

    def test_a_message_still_refused_at_its_expiry_dies_as_expired(self):
        self.busy()
        self.saved(created=self.clock.now, ttl=30)
        report, _ = self.run_deliver()
        self.assertEqual(report["events"], ["expired"])
        self.assertEqual(self.store.get("a")["dead_reason"], "expired")
        self.assertEqual(self.herdr.sent, [])
        self.assertEqual(self.store.get("a")["last_refusal"]["reason"], "typed_text")
        self.assertEqual(self.events(), ["expired"])

    def test_a_pane_herdr_no_longer_lists_kills_its_messages_as_target_gone(self):
        self.saved("a")
        self.saved("b", created=EPOCH + 1)
        self.herdr.agents = []
        self.assertEqual(self.run_deliver()[0]["events"], ["target_gone"])
        self.assertEqual({r["dead_reason"] for r in self.store.records()}, {"target_gone"})

    def test_a_hard_refusal_kills_the_message_as_failed_with_the_reason(self):
        self.herdr.agents = [agent(kind="mystery")]
        self.saved()
        self.assertEqual(self.run_deliver()[0]["events"], ["killed"])
        record = self.store.get("a")
        self.assertEqual((record["dead_reason"], record["refusal_reason"]), ("failed", "no_profile"))

    def test_a_herdr_failure_is_retried_after_a_pause(self):
        self.saved(created=self.clock.now)
        self.herdr.fail["agent get"] = "server down"

        def heal(seconds):
            self.herdr.fail.clear()
            self.clock.now += seconds
        self.ctx = self.make_context(sleep=heal)
        report, _ = self.run_deliver()
        self.assertEqual(report["events"], ["error", "sent"])
        self.assertEqual(self.events()[:1], ["error"])

    def test_a_bad_saved_file_is_reported_not_read_as_nothing_waiting(self):
        self.saved()
        (self.state / "saved-messages.ndjson").write_text("junk\n", encoding="utf-8")
        with self.assertRaises(FleetError) as caught:
            self.run_deliver()
        self.assertEqual(caught.exception.code, "old_format")
        self.assertEqual(self.herdr.sent, [])

    def test_a_failure_that_is_not_a_send_reason_ends_the_run_with_the_error(self):
        self.saved()
        with mock.patch.object(deliverer, "deliver_one", side_effect=FleetError("file_missing", "x")):
            with self.assertRaises(FleetError):
                self.run_deliver()

    def test_a_stale_claim_is_retired_before_the_next_attempt(self):
        self.saved("stale", created=EPOCH - 200, ttl=10000)
        self.store.claim("stale", EPOCH - 100)
        self.saved("next", created=EPOCH, text="The message after the stale one.", ttl=10000)
        report, _ = self.run_deliver()
        self.assertEqual(report["events"], ["sent"])
        self.assertEqual(self.store.get("stale")["dead_reason"], "interrupted_during_send")
        self.assertEqual(len(self.herdr.sent), 1)

    def test_a_message_that_expired_while_it_waited_is_logged_expired(self):
        self.busy()
        self.saved(created=self.clock.now, ttl=100)

        def kill(seconds):
            self.store.kill("a", self.clock.now, "expired")
            self.clock.now += seconds
        self.ctx = self.make_context(sleep=kill)
        self.assertEqual(self.run_deliver()[0]["events"], ["expired"])

    def test_a_message_that_died_for_another_reason_is_logged_killed(self):
        self.busy()
        self.saved(created=self.clock.now, ttl=100)

        def kill(seconds):
            self.store.kill("a", self.clock.now, "target_gone")
            self.clock.now += seconds
        self.ctx = self.make_context(sleep=kill)
        self.assertEqual(self.run_deliver()[0]["events"], ["killed"])

    def test_a_message_that_was_dropped_is_skipped_and_never_logged_killed(self):
        self.busy()
        self.saved(created=self.clock.now, ttl=100)

        def drop(seconds):
            self.store.drop("a", self.clock.now)
            self.clock.now += seconds
        self.ctx = self.make_context(sleep=drop)
        self.assertEqual(self.run_deliver()[0]["events"], ["skipped_other_sender"])
        self.assertEqual(self.store.get("a")["state"], "dropped")

    def test_a_message_another_sender_took_is_skipped(self):
        self.busy()
        self.saved(created=self.clock.now, ttl=100)

        def other(seconds):
            self.store.claim("a", self.clock.now)
            self.store.mark_sent("a", self.clock.now)
            self.clock.now += seconds
        self.ctx = self.make_context(sleep=other)
        self.assertEqual(self.run_deliver()[0]["events"], ["skipped_other_sender"])

    def test_a_wait_that_runs_out_kills_the_message_as_expired_with_the_last_refusal(self):
        self.saved(created=self.clock.now, ttl=30)

        class Out:
            """A waiter whose time runs out."""

            def __init__(self, *_):
                pass

            def until_ready(self, _):
                """Time out at once."""
                raise WaitTimeout(refuse("typed_text", "the box holds text"))
        with mock.patch.object(deliverer, "Waiter", Out):
            self.assertEqual(self.run_deliver()[0]["events"], ["expired"])
        self.assertEqual(self.store.get("a")["dead_reason"], "expired")

    def test_a_message_another_caller_claimed_in_the_instant_of_expiry_is_skipped_not_killed(self):
        self.busy()
        self.saved(created=self.clock.now, ttl=30)

        class Late:
            """A waiter whose time runs out just after another caller claims the message."""

            def __init__(self, *_):
                pass

            def until_ready(self, _):
                """Claim the message, then time out."""
                test.store.claim("a", test.clock.now)
                raise WaitTimeout(refuse("typed_text", "the box holds text"))
        test = self
        with mock.patch.object(deliverer, "Waiter", Late):
            self.assertEqual(self.run_deliver()[0]["events"], ["skipped_other_sender"])
        self.assertEqual(self.store.get("a")["state"], "claimed")


if __name__ == "__main__":
    unittest.main()
