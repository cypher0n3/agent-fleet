"""Tests of `check`, `run`, `pending list`, and `pending drop`.

Cites R-SEND-001 (`check` runs every check and sends nothing), R-FLEET-016 (`run` sends a command line to a shell pane
and refuses a pane an agent owns), R-SEND-016 (`pending list` and `pending drop` take `--target`, `--from`, and
`--all`; a bulk drop skips a message another caller is sending; the commands never check that the caller is inside
herdr), R-STATE-014 (a dropped message is never sent), R-OUT-004 (a long list is capped, with what was left out in
`truncated`), R-OUT-005 (the summary is a field), R-STATE-018.
"""

from unittest import mock

from herdr_lib import commands

from .support import EPOCH, prompt_args, write_fleet
from .test_pending import StoreCase


class CheckTests(StoreCase):
    """check."""

    def check(self, **changes):
        """Run check."""
        changes.setdefault("wait", None)
        return commands.run_check(self.ctx, prompt_args(**changes))

    def test_a_ready_target_reports_ready_and_nothing_is_sent_or_changed(self):
        report, code = self.check()
        self.assertEqual((code, report["result"], report["command"], report["attempts"]), (0, "ready", "check", 1))
        self.assertEqual(report["status_at_return"]["input"], "empty")
        self.assertEqual((self.herdr.sent, self.store.records()), ([], []))
        self.assertNotIn("outcome", report)

    def test_the_saved_and_dead_messages_for_the_target_are_shown(self):
        self.saved("a")
        self.saved("b", created=EPOCH + 1)
        self.store.kill("b", EPOCH, "expired")
        report, _ = self.check()
        self.assertEqual([item["id"] for item in report["pending_for_target"]], ["a"])
        self.assertEqual([item["id"] for item in report["dead_for_target"]], ["b"])

    def test_a_busy_target_reports_the_refusal_and_waits_when_asked(self):
        self.set_screen("claude_typed.ansi")
        report, code = self.check()
        self.assertEqual((code, report["reason"], report["outcome"], report["attempts"]),
                         (10, "typed_text", "refused_retryable", 1))
        report, code = self.check(wait="5", interval="1")
        self.assertEqual((code, report["reason"]), (10, "typed_text"))
        self.assertGreaterEqual(report["waited_seconds"], 5)

    def test_a_hard_failure_while_waiting_is_the_failure_report(self):
        self.herdr.fail["agent get"] = "down"
        report, code = self.check()
        self.assertEqual((code, report["reason"], report["outcome"]), (1, "herdr_error", "herdr_error"))

    def test_outside_herdr_and_a_missing_target_are_failure_reports(self):
        self.environ.pop("HERDR_ENV")
        self.assertEqual(self.check()[0]["reason"], "not_in_herdr")
        self.environ["HERDR_ENV"] = "1"
        report, code = self.check(target="nobody")
        self.assertEqual((code, report["reason"]), (1, "target_missing"))

    def test_a_failure_that_is_not_a_send_reason_is_raised(self):
        with mock.patch.object(commands.target_mod.Target, "check_ready", side_effect=commands.FleetError(
                "file_missing", "x")), self.assertRaises(commands.FleetError):
            self.check()


class RunTests(StoreCase):
    """run."""

    def run_cmd(self, text="ls -la", **changes):
        """Run `run` against a shell pane."""
        return commands.run_run(self.ctx, prompt_args(pane="w1:p5", text=text, **changes))

    def test_a_command_line_goes_to_a_shell_pane(self):
        report, code = self.run_cmd()
        self.assertEqual((code, report["result"], report["pane"]), (0, "sent", "w1:p5"))
        self.assertEqual(self.herdr.sent, [["pane", "run", "w1:p5", "ls -la"]])

    def test_line_breaks_are_folded_and_noted(self):
        self.run_cmd(text="ls\r\npwd")
        self.assertEqual(self.herdr.sent[0][3], "ls / pwd")
        self.assertEqual({item["code"] for item in self.ctx.notes}, {"normalized", "folded_breaks"})

    def test_a_dry_run_says_what_it_would_do(self):
        report, _ = self.run_cmd(dry_run=True)
        self.assertEqual((report["result"], report["argv"]), ("dry_run", ["herdr", "pane", "run", "w1:p5", "ls -la"]))
        self.assertEqual(self.herdr.sent, [])

    def test_text_typed_at_the_shell_prompt_is_read_first_and_refuses_the_send(self):
        self.herdr.screens["w1:p5"] = ["build done\nshell$ typed command\n"]
        report, code = self.run_cmd(text="echo sent")
        self.assertEqual((code, report["reason"], self.herdr.sent), (10, "typed_text", []))
        self.assertEqual(self.herdr.reads, [["pane", "read", "w1:p5", "--source", "visible"]])

    def test_a_dry_run_reads_the_pane_too_and_an_empty_prompt_passes(self):
        self.herdr.screens["w1:p5"] = ["shell$ typed command\n"]
        self.assertEqual(self.run_cmd(dry_run=True)[0]["reason"], "typed_text")
        for screen in ("user@host:~$\n\n", "output only\n", ""):
            self.herdr.screens["w1:p5"] = [screen]
            self.assertEqual(self.run_cmd()[0]["result"], "sent", screen)

    def test_a_pane_an_agent_owns_is_refused_and_so_is_a_caller_outside_herdr(self):
        report, code = commands.run_run(self.ctx, prompt_args(pane="w1:p2", text="ls"))
        self.assertEqual((code, report["reason"], report["outcome"]), (1, "agent_owned_run_target", "target_invalid"))
        self.environ.pop("HERDR_ENV")
        self.assertEqual(self.run_cmd()[0]["reason"], "not_in_herdr")


class PendingListTests(StoreCase):
    """pending list."""

    def list(self, **changes):
        """Run pending list."""
        changes.setdefault("from_", None)
        changes.setdefault("target", None)
        return commands.run_pending_list(self.ctx, prompt_args(**changes))

    def test_every_pane_is_listed_with_its_waiting_dead_and_sent_messages(self):
        self.saved("a")
        self.saved("b", created=EPOCH + 1)
        self.store.kill("b", EPOCH, "expired")
        self.saved("c", created=EPOCH + 2)
        self.store.claim("c", EPOCH)
        self.store.mark_sent("c", EPOCH)
        other = type(self.store)(self.state, "w3:p1")
        self.saved("d", created=EPOCH + 3)
        other.save(self.record("e", pane="w3:p1"))
        report, code = self.list()
        self.assertEqual((code, report["result"], report["summary"]), (0, "listed", "3 waiting, 1 dead, 1 sent"))
        first = report["panes"][0]
        self.assertEqual((first["pane"], [i["id"] for i in first["waiting"]], [i["id"] for i in first["dead"]],
                          [i["id"] for i in first["sent"]]), ("w1:p2", ["a", "d"], ["b"], ["c"]))
        self.assertEqual([p["pane"] for p in report["panes"]], ["w1:p2", "w3:p1"])

    def test_a_target_by_name_or_pane_id_limits_the_list_and_expires_old_messages(self):
        self.saved("a", ttl=10)
        self.clock.now = EPOCH + 100
        for target in ("worker", "w1:p2"):
            report, _ = self.list(target=target)
            self.assertEqual([p["pane"] for p in report["panes"]], ["w1:p2"])
        self.assertEqual(report["panes"][0]["dead"][0]["dead_reason"], "expired")

    def test_a_long_list_is_capped_with_what_was_left_out_and_all_lists_everything(self):
        for number in range(commands.LIST_LIMIT + 5):
            self.saved(f"m{number:03d}", created=EPOCH + number, ttl=10 ** 6)
        report, _ = self.list()
        pane = report["panes"][0]
        self.assertEqual((len(pane["waiting"]), pane["waiting_truncated"]["total"]),
                         (commands.LIST_LIMIT, commands.LIST_LIMIT + 5))
        self.assertEqual(pane["waiting_truncated"]["rerun"], ["pending", "list", "--all"])
        self.assertNotIn("dead_truncated", pane)
        report, _ = self.list(all=True)
        self.assertEqual(len(report["panes"][0]["waiting"]), commands.LIST_LIMIT + 5)
        self.assertNotIn("waiting_truncated", report["panes"][0])

    def test_from_limits_the_list_to_one_sender_by_name_or_address(self):
        self.saved("a", **{"from": "captain@demo"})
        self.saved("b", created=EPOCH + 1, **{"from": "worker@demo"})
        for sender in ("captain", "Captain@demo", "captain@demo"):
            report, _ = self.list(from_=sender)
            self.assertEqual([i["id"] for i in report["panes"][0]["waiting"]], ["a"], sender)
        report, _ = self.list(from_="nobody@demo")
        self.assertEqual(report["panes"][0]["waiting"], [])

    def test_a_bare_name_is_read_in_the_fleet_of_the_records_target_not_the_callers(self):
        self.saved("a", **{"from": "captain@demo"})
        report, _ = self.list(from_="captain")
        self.assertEqual(len(report["panes"][0]["waiting"]), 1)
        record = {"from": "captain@demo", "target": "worker@demo"}
        self.assertTrue(commands.sent_by(record, "captain"))
        self.assertFalse(commands.sent_by({"from": "captain@other", "target": "worker@demo"}, "captain"))
        self.assertTrue(commands.sent_by({"from": "captain@other", "target": "worker"}, "captain"))
        self.assertFalse(commands.sent_by({"from": "captain@demo", "target": "worker@demo"}, "captain@other"))

    def test_a_drop_by_bare_sender_never_cancels_another_fleets_message(self):
        write_fleet(self)
        self.ctx.fleet_flag = "other"
        self.saved("a", **{"from": "captain@demo"})
        self.saved("b", created=EPOCH + 1, **{"from": "captain@other"})
        report, _ = commands.run_pending_drop(self.ctx, prompt_args(target="w1:p2", from_="captain", ids=None))
        self.assertEqual(report["dropped"], ["a"])
        self.assertEqual(self.store.get("b")["state"], "waiting")

    def test_the_command_does_not_need_herdr_and_warnings_are_shown(self):
        self.environ.pop("HERDR_ENV")
        self.saved("a")
        (self.state / "saved-messages.ndjson").write_text("junk\n", encoding="utf-8")
        report, _ = self.list()
        self.assertEqual((report["panes"], report["warnings"][0]["code"]), ([], "old_format"))

    def test_an_unknown_target_name_is_a_failure_report(self):
        report, code = self.list(target="nobody")
        self.assertEqual((code, report["reason"]), (1, "target_missing"))


class PendingDropTests(StoreCase):
    """pending drop."""

    def drop(self, **changes):
        """Run pending drop."""
        changes.setdefault("from_", None)
        changes.setdefault("target", None)
        return commands.run_pending_drop(self.ctx, prompt_args(**changes))

    def test_messages_are_dropped_by_id_and_never_sent(self):
        self.saved("a")
        self.saved("b", created=EPOCH + 1)
        report, code = self.drop(ids=["a"])
        self.assertEqual((code, report["dropped"], report["not_found"]), (0, ["a"], []))
        self.assertEqual((self.store.get("a")["state"], self.store.get("b")["state"]), ("dropped", "waiting"))

    def test_an_id_that_is_not_waiting_is_reported_and_exits_retryable(self):
        self.saved("a")
        self.store.claim("a", EPOCH)
        report, code = self.drop(ids=["a", "zzz"])
        self.assertEqual((code, report["dropped"], report["not_found"]), (10, [], ["a", "zzz"]))
        self.assertEqual((report["error"]["code"], report["retryable"]), ("message_unknown", True))
        self.assertEqual(self.store.get("a")["state"], "claimed")

    def test_all_drops_every_waiting_message_of_one_target_except_a_claimed_one(self):
        self.saved("a")
        self.saved("b", created=EPOCH + 1)
        self.store.claim("b", EPOCH)
        report, _ = self.drop(target="worker", all=True)
        self.assertEqual(report["dropped"], ["a"])

    def test_from_drops_only_that_senders_messages(self):
        self.saved("a", **{"from": "captain@demo"})
        self.saved("b", created=EPOCH + 1, **{"from": "worker@demo"})
        report, _ = self.drop(target="w1:p2", from_="worker")
        self.assertEqual(report["dropped"], ["b"])

    def test_a_drop_with_no_ids_or_a_bulk_drop_with_no_target_is_invalid_input(self):
        for changes in ({}, {"all": True}, {"from_": "x"}):
            report, code = self.drop(**changes)
            self.assertEqual((code, report["reason"]), (1, "invalid_input"), changes)


if __name__ == "__main__":
    import unittest
    unittest.main()
