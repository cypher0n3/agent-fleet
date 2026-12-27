"""Tests of the `prompt` command: saving, checking, sending, repeating, handing off, and reporting.

Cites R-SEND-001 (a send passes only after every check), R-SEND-009 (a send that failed after typing is never sent
again), R-SEND-014 and R-SEND-015 (a header-less slash command; a long message through the inbox), R-SEND-016 (an
identical prompt within 60 seconds returns the existing message, `--again` sends a copy, a short message is never a
repeat, the fleet monitor is never a repeat), R-STATE-014 and R-STATE-016 (a message is saved before it is sent; the
outcome is one of the closed list), R-STATE-018 and R-STATE-019 (`outcome`, `reason`, `retryable`, `stop`, and
`exit_code` in the report), R-FLEET-016 (older saved messages go first), R-FLEET-017 (the header), R-OUT-001.
"""

import io
import json
import unittest
from unittest import mock

from agent_fleet_lib.errors import FleetError
from herdr_lib import handoff, long_message, pending, sending

from .support import EPOCH, agent, fixture, prompt_args, write_fleet
from .test_long_message import FakeMail
from .test_pending import StoreCase

TEXT = "Please review the change carefully."
HEADER = "[agent captain@demo@w1:p1, not operator] "


class SendingCase(StoreCase):
    """A prompt to `worker` on `w1:p2`, with a deliverer that really takes its lock when spawned."""

    def setUp(self):
        super().setUp()
        self.lock = None
        self.ctx = self.make_context(spawn=self.spawn)

    def spawn(self, argv, _log):
        """Start a deliverer: record the call and hold the pane's lock, as a real one would."""
        self.spawned.append(argv)
        self.lock = handoff.PaneLock(self.store)
        self.assertTrue(self.lock.acquire())
        self.addCleanup(self.lock.release)

    def prompt(self, **changes):
        """Run a prompt and return its report and exit code."""
        return sending.run_prompt(self.ctx, prompt_args(**changes))

    def busy(self):
        """Make the target's input box hold unsent text."""
        self.set_screen("claude_typed.ansi")


class SentTests(SendingCase):
    """A prompt that is delivered."""

    def test_an_idle_target_gets_the_message_with_its_header(self):
        report, code = self.prompt()
        self.assertEqual(code, 0)
        self.assertEqual(self.herdr.sent, [["agent", "prompt", "w1:p2", HEADER + TEXT]])
        for key, value in {"command": "prompt", "outcome": "sent", "retryable": False, "stop": False, "exit_code": 0,
                           "kept": False, "tier": 1, "attempts": 1, "delivered_first": []}.items():
            self.assertEqual(report[key], value, key)
        self.assertNotIn("reason", report)
        self.assertEqual(report["target"], {"requested": "worker", "pane_id": "w1:p2", "tui": "claude"})
        self.assertEqual(report["status_at_return"]["input"], "submitted")
        self.assertEqual(report["steer"], {"method": "none_verified", "result": "not_applicable"})

    def test_the_saved_message_ends_sent_with_its_time_and_the_sender_and_pane(self):
        report, _ = self.prompt()
        record = self.store.get(report["message_id"])
        self.assertEqual((record["state"], record["from"], record["from_pane"], record["target"]),
                         ("sent", "captain@demo", "w1:p1", "worker@demo"))
        self.assertEqual(record["text"], HEADER + TEXT)

    def test_a_tui_given_in_capitals_is_saved_and_sent_as_the_profile_name(self):
        report, _ = self.prompt(tui="Claude")
        self.assertEqual(self.store.get(report["message_id"])["tui"], "claude")
        self.assertIn("case_fold", [item["step"] for item in self.ctx.notes])

    def test_a_reply_wanted_and_a_role_are_in_the_header(self):
        write_fleet(self, "Captain")
        self.ctx = self.make_context(spawn=self.spawn, cwd=self.root / "agents" / "Captain")
        self.prompt(from_="worker", reply=True)
        self.assertEqual(self.herdr.sent[0][3],
                         f"[agent worker@demo (builder)@w1:p1, not operator, reply wanted] {TEXT}")

    def test_the_default_sender_is_the_agent_of_the_working_folder(self):
        write_fleet(self)
        self.ctx = self.make_context(spawn=self.spawn, cwd=self.root / "agents" / "Worker")
        self.herdr.agents = [agent("w1:p2", "captain")]
        self.prompt(target="captain", from_=None)
        self.assertIn("[agent worker@demo (builder)@w1:p1", self.herdr.sent[0][3])

    def test_an_external_caller_has_ext_in_place_of_a_pane(self):
        for name in ("HERDR_ENV", "HERDR_PANE_ID"):
            self.environ.pop(name)
        report, code = self.prompt(external_caller=True, from_="fleet-monitor@demo")
        self.assertEqual((code, report["outcome"]), (0, "sent"))
        self.assertEqual(self.herdr.sent[0][3], f"[agent fleet-monitor@demo@ext, not operator] {TEXT}")
        self.assertIsNone(self.store.get(report["message_id"])["from_pane"])

    def test_a_slash_command_goes_without_a_header(self):
        self.prompt(text="/name builder", no_header=True, from_=None)
        self.assertEqual(self.herdr.sent[0][3], "/name builder")

    def test_text_comes_from_a_file_or_standard_input_and_backslash_n_is_a_line_break(self):
        (self.root / "m.txt").write_text(f"  {TEXT}  \n", encoding="utf-8")
        self.prompt(text=None, file="m.txt")
        self.assertEqual(self.herdr.sent[-1][3], HEADER + TEXT)
        self.ctx = self.make_context(spawn=self.spawn, stdin=io.StringIO("from stdin, long enough to send\n"))
        self.prompt(text=None, stdin="-")
        self.assertEqual(self.herdr.sent[-1][3], HEADER + "from stdin, long enough to send")
        self.ctx = self.make_context(spawn=self.spawn)
        self.prompt(text=r"first line\nsecond line is here")
        self.assertEqual(self.herdr.sent[-1][3], HEADER + "first line\nsecond line is here")
        self.assertIn("normalized", [item["code"] for item in self.ctx.notes])

    def test_line_breaks_go_as_one_message_to_claude_and_are_folded_for_cursor(self):
        self.prompt(text="first line\nsecond line is here")
        self.assertEqual(self.herdr.sent[-1][3], HEADER + "first line\nsecond line is here")
        self.herdr.agents = [agent(kind="cursor")]
        self.set_screen("cursor_steady_57cols.txt")
        self.ctx = self.make_context(spawn=self.spawn)
        self.prompt(text="first line\nsecond line is here")
        self.assertEqual(self.herdr.sent[-1][3], HEADER + "first line / second line is here")
        self.assertIn("folded_breaks", [item["code"] for item in self.ctx.notes])

    def test_a_qualified_target_is_saved_as_asked(self):
        report, _ = self.prompt(target="worker@demo")
        self.assertEqual(self.store.get(report["message_id"])["target"], "worker@demo")

    def test_a_tui_override_sends_through_pane_run(self):
        report, _ = self.prompt(tui="claude")
        self.assertEqual((report["tier"], self.herdr.sent[0][:3]), (2, ["pane", "run", "w1:p2"]))
        self.assertEqual(self.store.get(report["message_id"])["tui"], "claude")


class RepeatTests(SendingCase):
    """R-SEND-016."""

    def test_the_same_prompt_within_a_minute_returns_the_existing_message(self):
        first, _ = self.prompt()
        second, code = self.prompt()
        self.assertEqual((code, second["message_id"], second["outcome"]), (0, first["message_id"], "sent"))
        self.assertEqual(len(self.herdr.sent), 1)
        self.assertIn("defaulted", [item["code"] for item in self.ctx.notes])

    def test_again_after_a_repeat_a_short_message_or_a_later_time_sends_a_new_copy(self):
        self.prompt()
        self.prompt(again=True)
        self.assertEqual(len(self.herdr.sent), 2)
        self.prompt(text="OK")
        self.prompt(text="OK")
        self.assertEqual(len(self.herdr.sent), 4)
        self.clock.now += 61
        self.prompt()
        self.assertEqual(len(self.herdr.sent), 5)

    def reusable(self, **changes):
        """Save the message this prompt would send, as an earlier call with other options left it waiting."""
        text = HEADER + TEXT
        self.saved("early", text=text, digest=pending.digest_of(text), created=EPOCH, **changes)

    def test_a_reused_message_goes_with_the_options_it_was_saved_with(self):
        self.reusable(tui="claude")
        report, _ = self.prompt()
        self.assertEqual((report["message_id"], self.herdr.sent), ("early", [["pane", "run", "w1:p2", HEADER + TEXT]]))

    def test_a_reused_message_saved_without_raw_fallback_is_never_sent_unverified_by_a_raw_fallback_call(self):
        self.herdr.agents = [agent(kind="mystery")]
        self.herdr.screens["w1:p2"] = ["plain shell output\n"]
        self.reusable()
        report, code = self.prompt(raw_fallback=True)
        self.assertEqual((report["outcome"], code, self.herdr.sent), ("refused_permanent", 10, []))
        self.assertEqual(self.store.get("early")["state"], "waiting")

    def test_the_fleet_monitors_sends_are_never_repeats(self):
        for name in ("HERDR_ENV", "HERDR_PANE_ID"):
            self.environ.pop(name)
        for _ in range(2):
            self.prompt(external_caller=True, from_="fleet-monitor@demo")
        self.assertEqual(len(self.herdr.sent), 2)


class QueueTests(SendingCase):
    """Older saved messages, refusals, and the hand-off."""

    def test_older_saved_messages_go_first_and_are_reported(self):
        self.saved("old", text="An older saved message for this pane.", created=EPOCH - 10)
        report, _ = self.prompt()
        self.assertEqual([call[3] for call in self.herdr.sent],
                         ["An older saved message for this pane.", HEADER + TEXT])
        self.assertEqual(report["delivered_first"], ["old"])
        self.assertEqual(self.store.get("old")["state"], "sent")

    def test_a_refusal_that_outlasts_the_wait_is_handed_to_the_deliverer_and_reports_queued(self):
        self.busy()
        report, code = self.prompt()
        self.assertEqual((code, report["outcome"], report["kept"], report["deliverer"]), (0, "queued", True, "started"))
        self.assertEqual(self.spawned[0][-2:], ["deliver", "w1:p2"])
        self.assertEqual(report["last_refusal"]["reason"], "typed_text")
        self.assertGreaterEqual(report["waited_seconds"], 10)
        self.assertEqual(self.store.get(report["message_id"])["state"], "waiting")
        self.assertEqual(self.store.get(report["message_id"])["attempts"], report["attempts"])
        self.assertEqual(self.store.get(report["message_id"])["last_refusal"]["reason"], "typed_text")
        self.assertNotIn("error", report)
        self.assertTrue(report["deliverer_log"].endswith("deliverer.yaml"))

    def test_a_deliverer_that_already_runs_is_reported_running(self):
        self.busy()
        lock = handoff.PaneLock(self.store)
        lock.acquire()
        self.addCleanup(lock.release)
        report, _ = self.prompt()
        self.assertEqual((report["outcome"], report["deliverer"]), ("queued", "running"))
        self.assertEqual(self.spawned, [])

    def test_a_deliverer_that_never_takes_its_lock_is_start_failed_and_the_refusal_stands(self):
        self.busy()
        self.ctx = self.make_context(spawn=lambda argv, log: None)
        report, code = self.prompt()
        self.assertEqual((code, report["outcome"], report["deliverer"]), (10, "refused_retryable", "start_failed"))
        self.assertIn("start wait", report["handoff_error"])
        self.assertEqual(report["reason"], "typed_text")

    def test_a_deliverer_that_cannot_be_spawned_leaves_the_message_saved(self):
        self.busy()

        def fail(argv, log):
            raise OSError("no fork")
        self.ctx = self.make_context(spawn=fail)
        report, code = self.prompt()
        self.assertEqual((code, report["deliverer"], report["handoff_error"], report["kept"]),
                         (10, "start_failed", "no fork", True))

    def test_an_explicit_wait_or_no_handoff_returns_the_refusal_and_starts_no_deliverer(self):
        self.busy()
        for changes in ({"wait": 0}, {"no_handoff": True, "wait": 3}):
            report, code = self.prompt(again=True, **changes)
            self.assertEqual((code, report["outcome"], report["reason"], report["retryable"], report["kept"]),
                             (10, "refused_retryable", "typed_text", True, True))
            self.assertEqual(report["error"]["code"], "typed_text")
        self.assertEqual(self.spawned, [])
        report, _ = self.prompt(no_handoff=True)
        self.assertEqual((report["outcome"], report["kept"]), ("refused_retryable", True))

    def test_a_blocked_agent_exits_target_not_ready(self):
        self.herdr.agents = [agent(status="blocked")]
        report, code = self.prompt(wait=0)
        self.assertEqual((code, report["outcome"], report["reason"]), (14, "refused_retryable", "blocked"))

    def test_an_older_message_goes_with_the_options_it_was_saved_with(self):
        self.saved("old", text="An older saved message for this pane.", created=EPOCH - 10, tui="claude")
        report, _ = self.prompt()
        self.assertEqual(self.herdr.sent[0], ["pane", "run", "w1:p2", "An older saved message for this pane."])
        self.assertEqual(self.herdr.sent[1][:2], ["agent", "prompt"])
        self.assertEqual((self.store.get("old")["tier"], report["tier"]), (2, 1))

    def test_a_repair_of_a_saved_record_is_a_note_in_the_prompts_notes(self):
        self.saved("old", created=EPOCH - 10)
        path = self.state / "saved-messages.ndjson"
        document = json.loads(path.read_text(encoding="utf-8"))
        del document["ended_at"]
        path.write_text(json.dumps(document) + "\n", encoding="utf-8")
        self.prompt()
        self.assertEqual([n["code"] for n in self.ctx.notes if n["step"] == "default_filled"], ["defaulted"])

    def test_a_new_record_has_an_ended_at_that_is_null_until_a_final_state(self):
        self.busy()
        report, _ = self.prompt(wait=0)
        record = self.store.get(report["message_id"])
        self.assertIn("ended_at", record)
        self.assertIsNone(record["ended_at"])

    def test_a_dead_message_is_reported_once_to_the_next_prompt(self):
        self.saved("old", created=EPOCH - 10)
        self.store.kill("old", EPOCH, "expired")
        first, _ = self.prompt()
        self.assertEqual([item["id"] for item in first["dead_reported"]], ["old"])
        second, _ = self.prompt(again=True)
        self.assertEqual(second["dead_reported"], [])

    def test_a_file_that_breaks_after_the_send_is_a_warning_in_the_report(self):
        marked = pending.Store.mark_sent

        def mark_then_break(store, *args, **fields):
            found = marked(store, *args, **fields)
            (self.state / "saved-messages.ndjson").write_text("junk\n", encoding="utf-8")
            return found
        with mock.patch.object(pending.Store, "mark_sent", mark_then_break):
            report, _ = self.prompt()
        self.assertEqual(report["warnings"][0]["code"], "old_format")

    def test_an_unreadable_saved_file_stops_the_send_and_is_left_as_it_was(self):
        self.saved("old", created=EPOCH - 10)
        path = self.state / "saved-messages.ndjson"
        path.write_text("junk\n", encoding="utf-8")
        with self.assertRaises(FleetError) as caught:
            self.prompt()
        self.assertEqual(caught.exception.code, "old_format")
        self.assertEqual((path.read_text(encoding="utf-8"), self.herdr.sent), ("junk\n", []))


class FailureTests(SendingCase):
    """Hard stops, uncertain sends, and a message settled elsewhere."""

    def test_a_dry_run_of_a_pane_herdr_no_longer_lists_leaves_the_saved_messages_alone(self):
        self.saved("old")
        self.herdr.agents = [agent("w1:p9")]
        report, code = self.prompt(target="w1:p2", dry_run=True)
        self.assertEqual((code, report["outcome"]), (1, "target_missing"))
        self.assertEqual(self.store.get("old")["state"], "waiting")

    def test_a_target_that_does_not_exist_is_a_failure_report_with_the_error_record(self):
        report, code = self.prompt(target="nobody")
        self.assertEqual((code, report["outcome"], report["reason"], report["stop"]),
                         (1, "target_missing", "target_missing", False))
        self.assertEqual(report["error"]["code"], "target_missing")
        self.assertEqual(self.herdr.sent, [])

    def test_a_kind_without_a_profile_stops_at_once_and_nothing_is_saved(self):
        self.herdr.agents = [agent(kind="mystery")]
        report, code = self.prompt()
        self.assertEqual((code, report["outcome"], report["stop"]), (10, "refused_permanent", True))
        self.assertEqual(self.store.records(), [])

    def test_raw_fallback_sends_through_pane_run_at_tier_three(self):
        self.herdr.agents = [agent(kind="mystery")]
        self.herdr.screens["w1:p2"] = ["plain shell output\n"]
        report, code = self.prompt(raw_fallback=True)
        self.assertEqual((code, report["tier"], report["raw_fallback_reason"], self.herdr.sent[0][:3]),
                         (0, 3, "no_profile", ["pane", "run", "w1:p2"]))
        self.assertEqual(report["status_at_return"]["input"], "submitted")

    def test_a_pane_herdr_stopped_listing_kills_its_saved_messages_as_target_gone(self):
        self.saved("old")
        self.herdr.agents = [agent("w1:p9")]
        report, code = self.prompt(target="w1:p2")
        self.assertEqual((code, report["outcome"]), (1, "target_missing"))
        self.assertEqual(self.store.get("old")["dead_reason"], "target_gone")

    def test_a_herdr_failure_stops_the_wait_and_drops_the_message_that_never_went(self):
        self.herdr.fail["agent get"] = "server down"
        report, code = self.prompt()
        self.assertEqual((code, report["outcome"], report["reason"], report["kept"]),
                         (1, "herdr_error", "herdr_error", False))
        self.assertEqual([r["state"] for r in self.store.records()], ["dropped"])

    def test_a_send_that_fails_after_typing_is_uncertain_dead_and_never_sent_again(self):
        self.herdr.fail["agent prompt"] = "socket closed"
        report, code = self.prompt()
        self.assertEqual((code, report["outcome"], report["reason"], report["retryable"], report["kept"]),
                         (1, "uncertain", "send_failed_after_typing", True, False))
        self.assertEqual(self.store.records()[0]["dead_reason"], "send_failed")
        self.assertEqual(self.store.records()[0]["state"], "dead_possibly_delivered")
        self.herdr.fail.clear()
        self.prompt(again=True, text="A different message to this pane.")
        self.assertEqual(len(self.herdr.sent), 1)

    def test_a_message_that_died_while_waiting_is_message_dead(self):
        self.busy()

        def kill(seconds):
            for record in self.store.waiting():
                self.store.kill(record["id"], self.clock.now, "expired")
            self.clock.now += seconds
        self.ctx = self.make_context(spawn=self.spawn, sleep=kill)
        report, code = self.prompt()
        self.assertEqual((code, report["outcome"], report["dead_reason"], report["retryable"]),
                         (1, "message_dead", "expired", True))
        self.assertEqual(report["error"]["code"], "message_dead")

    def test_a_message_another_caller_dropped_is_reported_dropped_not_dead(self):
        self.busy()

        def drop(seconds):
            for record in self.store.waiting():
                self.store.drop(record["id"], self.clock.now)
            self.clock.now += seconds
        self.ctx = self.make_context(spawn=self.spawn, sleep=drop)
        report, code = self.prompt()
        self.assertEqual((code, report["outcome"], report["dropped"], report["kept"]), (1, "message_dead", True, False))
        self.assertNotIn("dead_reason", report)
        self.assertIn("dropped", report["error"]["message"])

    def test_a_message_another_sender_delivered_is_sent(self):
        self.busy()

        def deliver(seconds):
            for record in self.store.waiting():
                self.store.claim(record["id"], self.clock.now)
                self.store.mark_sent(record["id"], self.clock.now)
            self.clock.now += seconds
        self.ctx = self.make_context(spawn=self.spawn, sleep=deliver)
        report, code = self.prompt()
        self.assertEqual((code, report["outcome"]), (0, "sent"))
        self.assertEqual(self.herdr.sent, [])

    def test_a_message_claimed_by_another_caller_is_refused_with_claimed_elsewhere(self):
        self.herdr.agent_get_hook = lambda row: [self.store.claim(r["id"], self.clock.now)
                                                 for r in self.store.waiting()]
        report, code = self.prompt(wait=0)
        self.assertEqual((code, report["reason"], report["kept"]), (10, "claimed_elsewhere", False))
        self.assertEqual(self.store.get(report["message_id"])["state"], "claimed")

    def test_losing_a_claim_to_another_caller_means_checking_again_without_a_wait(self):
        original = pending.Store.claim
        calls = []

        def lose(store, message_id, now):
            calls.append(message_id)
            if len(calls) == 1:
                original(store, message_id, now)
                return None
            return original(store, message_id, now)
        with mock.patch.object(pending.Store, "claim", lose):
            report, _ = self.prompt(wait=0)
        self.assertIn(report["outcome"], ("sent", "refused_retryable"))
        self.assertGreaterEqual(report["attempts"], 2)


class InputTests(SendingCase):
    """Bad input, refused with a reason and a remedy."""

    def reason(self, **changes):
        """Return the reason and exit code of a refused prompt."""
        report, code = self.prompt(**changes)
        self.assertEqual(self.herdr.sent, [])
        return report["reason"], code

    def test_outside_herdr_is_refused_unless_external(self):
        self.environ.pop("HERDR_ENV")
        self.assertEqual(self.reason(), ("not_in_herdr", 1))

    def test_flag_misuse_is_a_usage_error(self):
        self.assertEqual(self.reason(external_caller=True), ("external_caller_misuse", 2))
        self.assertEqual(self.reason(from_="operator@demo"), ("reserved_sender", 2))

    def test_missing_empty_or_unreadable_text_is_invalid_input(self):
        self.assertEqual(self.reason(text=None), ("invalid_input", 1))
        self.assertEqual(self.reason(text="   "), ("invalid_input", 1))
        self.assertEqual(self.reason(text=None, file="missing.txt"), ("unreadable_file", 1))

    def test_a_header_less_send_must_be_a_slash_command(self):
        self.assertEqual(self.reason(no_header=True, from_=None), ("no_header_not_slash_command", 2))

    def test_a_later_line_that_looks_like_a_header_is_a_usage_error(self):
        self.assertEqual(self.reason(text="first line\n[agent x@y@w1:p1, not operator] hi"), ("header_lookalike", 2))

    def test_no_sender_is_a_missing_header_part(self):
        self.assertEqual(self.reason(from_=None), ("missing_header_part", 1))

    def test_the_own_pane_and_a_wrong_kind_are_refused(self):
        self.herdr.agents = [agent("w1:p1", "me")]
        self.assertEqual(self.reason(target="me"), ("own_pane", 1))
        self.herdr.agents = [agent()]
        self.assertEqual(self.reason(expect_tui="codex"), ("wrong_kind", 1))

    def test_a_number_switch_that_is_not_a_number_of_seconds_is_a_usage_error(self):
        for bad in ("x", "-1", float("nan"), "inf", float("inf"), "-inf"):
            with self.assertRaises(FleetError) as caught:
                sending.number(prompt_args(wait=bad), "wait", 1.0)
            self.assertEqual((caught.exception.code, caught.exception.exit_code), ("usage", 2))
        self.assertEqual(sending.number(prompt_args(wait="2.5"), "wait", 1.0), 2.5)
        self.assertEqual(sending.number(prompt_args(), "wait", 1.0), 1.0)

    def test_a_failure_in_a_check_that_is_not_a_send_reason_is_raised(self):
        with mock.patch.object(sending.target_mod.Target, "check_ready", side_effect=FleetError("file_missing", "x")):
            with self.assertRaises(FleetError) as caught:
                self.prompt()
        self.assertEqual(caught.exception.code, "file_missing")

    def test_a_failure_that_is_not_a_send_reason_is_raised_not_reported(self):
        with mock.patch.object(sending, "_prompt", side_effect=FleetError("file_missing", "x")):
            with self.assertRaises(FleetError):
                self.prompt()


class DryRunTests(SendingCase):
    """--dry-run."""

    def test_a_dry_run_checks_and_says_what_it_would_send_and_changes_nothing(self):
        report, code = self.prompt(dry_run=True)
        self.assertEqual((code, report["result"], report["argv"]),
                         (0, "dry_run", ["herdr", "agent", "prompt", "w1:p2", HEADER + TEXT]))
        self.assertEqual((report["text"], report["steer_method"]), (HEADER + TEXT, "none_verified"))
        self.assertNotIn("outcome", report)
        self.assertEqual((self.herdr.sent, self.store.records()), ([], []))

    def test_a_dry_run_of_a_busy_target_reports_the_refusal(self):
        self.busy()
        report, code = self.prompt(dry_run=True)
        self.assertEqual((code, report["reason"], report["pending_for_target"]), (10, "typed_text", []))

    def test_a_dry_run_that_fails_hard_reports_the_failure_and_a_wait_is_honoured(self):
        self.herdr.fail["agent get"] = "down"
        report, code = self.prompt(dry_run=True, wait=5)
        self.assertEqual((code, report["reason"]), (1, "herdr_error"))
        self.busy()
        self.herdr.fail.clear()
        report, code = self.prompt(dry_run=True, wait=5, interval=1)
        self.assertEqual((code, report["reason"]), (10, "typed_text"))
        self.assertGreaterEqual(report["waited_seconds"], 5)

    def test_a_dry_run_of_a_profile_less_target_names_no_steer_method(self):
        self.herdr.agents = [agent(kind="mystery")]
        self.herdr.screens["w1:p2"] = ["plain\n"]
        report, _ = self.prompt(dry_run=True, raw_fallback=True)
        self.assertEqual((report["steer_method"], report["tier"]), ("none_verified", 3))


class LongTests(SendingCase):
    """R-SEND-015."""

    LONG = "word " * 500

    def setUp(self):
        super().setUp()
        write_fleet(self)
        self.ctx = self.make_context(spawn=self.spawn, cwd=self.root / "agents" / "Worker")
        self.mail = FakeMail()
        patcher = mock.patch.multiple(long_message, require_skill=mock.DEFAULT,
                                      importlib=mock.Mock(import_module=lambda name: self.mail))
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_a_long_message_is_written_to_the_inbox_and_its_pointer_is_sent(self):
        report, code = self.prompt(text=self.LONG, from_="worker@demo")
        self.assertEqual((code, report["outcome"]), (0, "sent"))
        self.assertEqual(self.herdr.sent[0][3], "[agent worker@demo (builder)@w1:p1, not operator] "
                                                "REPORT: /inbox/Worker@demo/message.md")
        self.assertEqual(self.mail.calls[0][1:3], ("Worker@demo", "worker@demo"))
        self.assertEqual(self.mail.calls[0][3], self.LONG.strip())

    def test_a_repeat_reuses_the_earlier_file_and_message(self):
        first, _ = self.prompt(text=self.LONG, from_="worker@demo")
        second, _ = self.prompt(text=self.LONG, from_="worker@demo")
        self.assertEqual((len(self.mail.calls), second["message_id"]), (1, first["message_id"]))
        self.prompt(text=self.LONG, from_="worker@demo", again=True)
        self.assertEqual(len(self.mail.calls), 2)

    def test_the_length_is_measured_on_the_delivery_path_after_folding(self):
        text = "\n".join(["x" * 19] * 100)
        self.prompt(text=text, from_="worker@demo")
        self.assertEqual(len(self.mail.calls), 0)
        self.herdr.agents = [agent(kind="cursor")]
        self.set_screen("cursor_steady_57cols.txt")
        self.prompt(text="\n".join(["x" * 19] * 120), from_="worker@demo")
        self.assertEqual(len(self.mail.calls), 1)

    def test_a_header_less_long_message_and_an_unplaceable_recipient_write_nothing(self):
        report, code = self.prompt(text=self.LONG, no_header=True, from_=None)
        self.assertEqual((code, report["reason"]), (2, "no_header_not_slash_command"))
        self.herdr.agents = [agent("w1:p2", "stranger")]
        report, code = self.prompt(text=self.LONG, target="stranger", from_="worker@demo")
        self.assertEqual((code, report["reason"]), (1, "invalid_input"))
        self.assertEqual(self.mail.calls, [])

    def test_a_dry_run_writes_no_file_and_skips_the_repeat_check(self):
        self.prompt(text=self.LONG, from_="worker@demo")
        report, _ = self.prompt(text=self.LONG, from_="worker@demo", dry_run=True)
        self.assertEqual(report["result"], "dry_run")
        self.assertTrue(self.mail.calls[-1][5])

    def test_a_missing_agent_fleet_skill_is_the_error_skill_missing_with_exit_13(self):
        with mock.patch.object(long_message.importlib, "import_module", side_effect=ImportError("x")):
            with self.assertRaises(FleetError) as caught:
                self.prompt(text=self.LONG, from_="worker@demo")
        self.assertEqual(caught.exception.exit_code, 13)


class SteerTests(SendingCase):
    """The steer step inside a prompt."""

    def test_a_working_cursor_target_gets_one_second_enter_once_the_message_shows_as_queued(self):
        self.environ["HERDR_PANE_ID"] = "w2:p1"
        self.herdr.agents = [agent(kind="cursor", status="working")]
        queued = fixture("cursor_followups_queued_113cols.txt").replace("tester@w2", "tester@test@w2")
        self.herdr.screens["w1:p2"] = [fixture("cursor_steady_57cols.txt"), queued]
        report, code = self.prompt(text="steer test one: reply ack", from_="tester@test")
        self.assertEqual((code, report["steer"]["result"]), (0, "steered"))
        self.assertEqual(self.herdr.sent[1], ["pane", "send-keys", "w1:p2", "enter"])
        self.assertEqual(len(self.herdr.sent), 2)


if __name__ == "__main__":
    unittest.main()
