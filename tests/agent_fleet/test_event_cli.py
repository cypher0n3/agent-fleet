"""Tests of `event_log.py` through its command line: `append`, `exception`, and `ack`.

Cites R-FMT-002, R-FMT-004, R-FMT-030, R-FMT-031, R-STATE-026, R-STATE-030, R-STATE-027, R-STATE-040, OQ-17f,
R-FLEET-151 to R-FLEET-156, R-STATE-036.
"""

import io
import json
import runpy
import sys
import unittest
from unittest import mock

from .event_support import EventCase, event_cli
from .support import SCRIPTS_TOOL

METER = '{pool: main, read_at: "2026-12-27T10:00:00-05:00", result: ok, used: 41, ' \
        'start: "2026-12-20T10:00:00-05:00", resets: "2026-12-27T10:00:00-05:00"}'


class EntryChangeTests(EventCase):
    """The entry commands' change event."""

    def test_an_entry_change_event_takes_any_old_and_new_value(self):
        self.ok("append", "agent_entry_change", "--fleet", "demo", "--subject", "worker1", "--data",
                "agent: worker1@demo\nkey: roles\nold: [a]\nnew: null")
        self.assertEqual(self.events()[0]["data"], {"agent": "worker1@demo", "key": "roles", "old": ["a"], "new": None})


class AppendTests(EventCase):
    """Appending an event."""

    def test_an_event_is_written_with_its_fields_in_order_and_printed_as_a_result(self):
        run = self.ok("append", "meter", "--fleet", "demo", "--subject", "main", "--data", METER, "--actor", "captain")
        self.assertEqual(run.doc["result"]["outcome"], "created")
        self.assertEqual(run.doc["result"]["id"], "meter")
        entry = self.events()[0]
        self.assertEqual(list(entry), ["at", "event", "subject", "actor", "data"])
        self.assertEqual((entry["at"], entry["actor"], entry["data"]["used"]),
                         ("2026-12-27T10:00:00-05:00", "captain@demo", 41))

    def test_the_text_is_the_detail_and_folds_to_one_line_with_a_note(self):
        run = self.ok("append", "note", "--fleet", "demo", "--subject", "s", "one\\ntwo\nthree")
        self.assertEqual(self.events()[0]["detail"], "one / two / three")
        self.assertEqual(sorted(note["code"] for note in run.notes if note["code"] != "created"),
                         ["folded_breaks", "normalized"])

    def test_a_note_needs_its_text_and_an_empty_text_is_refused(self):
        self.assertEqual(self.call("append", "note", "--fleet", "demo", "--subject", "s").status, 10)
        self.assertEqual(self.call("append", "note", "--fleet", "demo", "--subject", "s", "--text", " ").status, 10)
        self.assertFalse(self.log.exists())

    def test_the_event_name_is_repaired_by_case_and_a_stray_name_is_refused(self):
        run = self.ok("append", "ACK", "--fleet", "demo", "--subject", "w", "--data", "{wake_id: w}")
        self.assertIn("case_fold", [note.get("step") for note in run.notes])
        self.assertEqual(self.events()[0]["event"], "ack")
        self.assertEqual(self.call("append", "zzzzzz", "--fleet", "demo", "--subject", "w").status, 10)

    def test_data_must_be_yaml_for_a_mapping_that_the_event_allows(self):
        base = ("append", "ack", "--fleet", "demo", "--subject", "w")
        self.assertEqual(self.call(*base, "--data", "{wake_id: [").status, 2)
        self.assertEqual(self.call(*base, "--data", "[1]").status, 2)
        self.assertEqual(self.call(*base, "--data", "3").status, 2)
        self.assertEqual(self.call(*base, "--data", "wake_id: w").status, 0)
        self.assertEqual(self.call(*base, "--data", "{wake_id: w, kind: x}").status, 10)
        self.assertEqual(self.call(*base).status, 10)
        self.assertEqual(self.call(*base, "--data", "{wake_id: w}").status, 0)

    def test_a_document_carries_the_data_as_yaml_and_a_batch_runs_each_operation(self):
        document = json.dumps([
            {"append": {"event": "ack", "subject": "w1", "data": "{wake_id: w1}"}},
            {"append": {"event": "ack", "subject": "w2", "data": "{wake_id: w2}", "fleet": "demo"}}])
        run = self.call("--fleet", "demo", "--input", "-", stdin=io.StringIO(document))
        self.assertEqual(run.status, 0, run.out)
        self.assertEqual([item["subject"] for item in self.events()], ["w1", "w2"])
        self.assertEqual([item["status"] for item in run.doc["operations"]], ["done", "done"])

    def test_the_fleet_comes_from_the_switch_then_the_environment_then_the_configuration(self):
        self.ok("append", "meter_up", "--subject", "p", "--data", "{pool: p}", "--fleet-name", "demo")
        env = {**self.env, "FLEET_MONITOR_FLEET": "demo"}
        run = self.ok("append", "meter_up", "--subject", "p", "--data", "{pool: p}", env=env)
        self.assertIn({"code": "defaulted", "switch": "fleet", "from": None, "to": "demo"}, run.notes)
        run = self.ok("append", "meter_up", "--subject", "p", "--data", "{pool: p}")
        self.assertIn({"code": "defaulted", "switch": "fleet", "from": None, "to": "demo"}, run.notes)
        self.assertEqual(len(self.events()), 3)

    def test_no_fleet_is_a_usage_error(self):
        (self.dir / "agents" / "fleet-config.yaml").write_text("schema: 1\nkind: agent-fleet-config\n",
                                                               encoding="utf-8")
        run = self.call("append", "meter_up", "--subject", "p", "--data", "{pool: p}")
        self.assertEqual((run.status, run.error["code"]), (2, "usage"))

    def test_the_actor_is_the_agent_whose_home_holds_the_working_folder_else_none(self):
        home = self.dir / "agents" / "worker1"
        home.mkdir()
        self.ok("append", "meter_up", "--fleet", "demo", "--subject", "p", "--data", "{pool: p}", cwd=home)
        self.ok("append", "meter_up", "--fleet", "demo", "--subject", "p", "--data", "{pool: p}")
        self.ok("append", "meter_up", "--fleet", "demo", "--subject", "p", "--data", "{pool: p}", "--actor",
                "Worker2@demo")
        self.assertEqual([item["actor"] for item in self.events()], ["worker1@demo", None, "worker2@demo"])

    def test_a_dry_run_checks_and_writes_nothing(self):
        run = self.ok("append", "meter_up", "--fleet", "demo", "--subject", "p", "--data", "{pool: p}", "--dry-run")
        self.assertIn("would_create", [note["code"] for note in run.notes])
        self.assertFalse(self.log.exists())

    def test_a_full_log_rotates_by_the_policy(self):
        policy = self.dir / "xdg" / "agent-fleet" / "fleets" / "demo" / "policy.yaml"
        policy.parent.mkdir(parents=True)
        policy.write_text("quartermaster:\n  event_log:\n    max_entries: 2\n", encoding="utf-8")
        for _ in range(3):
            self.tick(minutes=1)
            self.ok("append", "meter_up", "--fleet", "demo", "--subject", "p", "--data", "{pool: p}")
        self.assertEqual(len(self.events()), 1)
        self.assertEqual(len(list(self.log.parent.glob("event_log-*.yaml"))), 1)

    def test_an_unknown_switch_is_refused_and_help_and_exit_codes_print(self):
        self.assertEqual(self.call("append", "meter_up", "--bogus", "1").status, 2)
        self.assertIn("commands", self.ok("--help").out)
        self.assertIn("codes", self.ok("help", "exit-codes").out)
        self.assertIn("integrity_failure", self.ok("help", "exit-codes", "16").out)


class ExceptionTests(EventCase):
    """Send exceptions."""

    ARGS = ("exception", "--fleet", "demo", "--id", "x1", "--target", "worker1@demo", "--wrapper-error",
            "not_in_herdr", "--result", "sent")

    def test_the_record_is_stored_in_the_state_and_the_event_is_the_audit_copy(self):
        run = self.ok(*self.ARGS)
        self.assertEqual(run.doc["result"]["outcome"], "created")
        self.assertEqual(self.stored()["send_exceptions"]["x1"], {
            "target": "worker1@demo", "wrapper_error": "not_in_herdr", "result": "sent",
            "at": "2026-12-27T10:00:00-05:00"})
        entry = self.events()[0]
        self.assertEqual((entry["event"], entry["subject"], entry["data"]), (
            "send_exception", "worker1@demo", {"id": "x1", "target": "worker1@demo", "wrapper_error": "not_in_herdr",
                                               "result": "sent"}))

    def test_a_repeated_id_replaces_the_record_and_appends_another_event(self):
        self.ok(*self.ARGS)
        self.tick(minutes=1)
        run = self.ok(*self.ARGS[:-1], "failed")
        self.assertEqual(run.doc["result"]["outcome"], "updated")
        self.assertEqual(self.stored()["send_exceptions"]["x1"]["result"], "failed")
        self.assertEqual(len(self.events()), 2)

    def test_each_value_is_one_printable_line_and_all_four_are_needed(self):
        self.assertEqual(self.call(*self.ARGS[:-1], "a\x1bb").status, 10)
        self.assertEqual(self.call(*self.ARGS[:-2]).status, 10)
        run = self.ok(*self.ARGS[:-1], "sent\nthen failed")
        self.assertEqual(self.stored()["send_exceptions"]["x1"]["result"], "sent / then failed")
        self.assertIn("folded_breaks", [note["code"] for note in run.notes])

    def test_a_dry_run_writes_nothing(self):
        self.ok(*self.ARGS, "--dry-run")
        self.assertFalse(self.state.exists() or self.log.exists())


class AckBase(EventCase):
    """Helpers to acknowledge a wake."""

    def ack(self, *more, wake_id="w1"):
        """Run `ack` for a wake id."""
        return self.ok("ack", wake_id, "--fleet", "demo", "--actor", "captain", *more)

    def acks(self):
        """Return the data of the logged ack events."""
        return [item["data"] for item in self.events() if item["event"] == "ack"]


class AckTests(AckBase):
    """Acknowledging a wake."""

    def test_with_no_state_file_the_ack_is_an_event_only_and_no_state_file_is_started(self):
        run = self.ack()
        self.assertEqual(run.doc["matched"], {"wake": None, "checks": {}})
        self.assertEqual(self.acks(), [{"wake_id": "w1"}])
        self.assertFalse(self.state.exists())
        self.assertEqual(self.events()[0]["subject"], "w1")

    def test_a_wake_nobody_stored_is_acked_again_each_time(self):
        self.seed(lambda body: None)
        self.ack("--outcome", "read")
        self.ack("--outcome", "read")
        self.assertEqual(self.acks(), [{"wake_id": "w1", "outcome": "read"}] * 2)

    def test_an_ambiguous_wake_becomes_acknowledged_and_holds_the_outcome(self):
        self.wake()
        run = self.ack("--outcome", "read")
        self.assertEqual(run.doc["matched"]["wake"], "acknowledged")
        self.assertEqual(self.stored()["wakes"]["w1"]["state"], "acknowledged")
        self.assertEqual(self.stored()["wakes"]["w1"]["outcome"], "read")
        self.assertEqual(self.acks(), [{"wake_id": "w1", "outcome": "read"}])

    def test_a_superseded_wake_is_acknowledged_too(self):
        self.wake(state="superseded")
        self.ack()
        self.assertEqual(self.stored()["wakes"]["w1"]["state"], "acknowledged")
        self.assertIsNone(self.stored()["wakes"]["w1"]["outcome"])

    def test_the_outcome_may_come_later_and_the_latest_wins_with_each_one_logged(self):
        self.wake()
        self.ack()
        self.ack("--outcome", "read")
        self.ack("--outcome", "acting")
        self.assertEqual(self.stored()["wakes"]["w1"]["outcome"], "acting")
        self.assertEqual(self.acks(), [{"wake_id": "w1"}, {"wake_id": "w1", "outcome": "read"},
                                       {"wake_id": "w1", "outcome": "acting"}])

    def test_the_same_outcome_again_appends_nothing_and_says_so(self):
        self.wake()
        self.ack("--outcome", "read")
        before = self.state.read_text(encoding="utf-8")
        run = self.ack("--outcome", "read")
        self.assertEqual(run.doc["result"]["outcome"], "unchanged")
        self.assertIn({"code": "ignored", "switch": "outcome", "from": "read", "to": "read"}, run.notes)
        self.assertEqual(len(self.acks()), 1)
        self.assertEqual(self.state.read_text(encoding="utf-8"), before)

    def test_an_abandoned_wake_keeps_its_state_and_holds_the_outcome(self):
        self.wake(state="abandoned")
        run = self.ack("--outcome", "read")
        self.assertEqual(run.doc["matched"]["wake"], "abandoned")
        self.assertEqual(self.stored()["wakes"]["w1"]["outcome"], "read")
        self.ack("--outcome", "read")
        self.assertEqual(len(self.acks()), 1)

    def test_a_duty_outcome_is_stored_on_the_wake_record_and_repeats_are_ignored(self):
        self.wake(code="routine_duties")
        self.ack("--outcome", "acted")
        self.assertEqual((self.stored()["wakes"]["w1"]["state"], self.stored()["wakes"]["w1"]["outcome"]),
                         ("acknowledged", "acted"))
        self.assertEqual(self.acks(), [{"wake_id": "w1", "outcome": "acted"}])
        run = self.ack("--outcome", "acted")
        self.assertEqual(run.doc["result"]["outcome"], "unchanged")
        self.assertEqual(len(self.acks()), 1)


class AckCheckTests(AckBase):
    """Acknowledging a wake that a no-idle check covers."""

    def test_a_duty_outcome_ends_the_duty_check(self):
        self.check()
        self.tick(minutes=1)
        run = self.ack("--outcome", "acted")
        check = self.stored()["checks"]["duty:quartermaster"]
        self.assertEqual((check["state"], check["outcome"], check["reset_outcome"]), ("reset", "acted", "duty_acted"))
        self.assertEqual(run.doc["matched"]["checks"], {"duty:quartermaster": "reset"})

    def test_a_check_and_a_wake_record_are_both_set_by_one_ack(self):
        self.wake(code="routine_duties")
        self.check()
        self.ack("--outcome", "escalated")
        self.assertEqual(self.stored()["wakes"]["w1"]["state"], "acknowledged")
        self.assertEqual(self.stored()["checks"]["duty:quartermaster"]["reset_outcome"], "duty_escalated")

    def test_none_needed_ends_an_unflagged_duty_check_but_not_a_flagged_one(self):
        self.check(key="duty:a", wake_ids=["w1"])
        self.check(key="duty:b", wake_ids=["w1"], flagged=True)
        self.ack("--outcome", "none_needed")
        checks = self.stored()["checks"]
        self.assertEqual((checks["duty:a"]["state"], checks["duty:b"]["state"]), ("reset", "window_open"))
        self.assertEqual(checks["duty:b"]["outcome"], "none_needed")
        self.ack("--outcome", "acted")
        self.assertEqual(self.stored()["checks"]["duty:b"]["reset_outcome"], "duty_acted")

    def test_a_check_the_daemon_marked_duty_flagged_is_flagged_by_the_ack(self):
        self.check(key="duty:a", wake_ids=["w1"], trigger_reason="duty_flagged")
        self.check(key="duty:b", wake_ids=["w1"], trigger_reason="routine_duties")
        self.ack("--outcome", "none_needed")
        checks = self.stored()["checks"]
        self.assertEqual((checks["duty:a"]["state"], checks["duty:a"]["flagged"]), ("window_open", True))
        self.assertEqual(checks["duty:b"]["state"], "reset")

    def test_an_outcome_of_the_other_kind_of_wake_is_a_usage_error_that_lists_the_valid_ones(self):
        self.wake(code="routine_duties")
        run = self.call("ack", "w1", "--fleet", "demo", "--actor", "captain", "--outcome", "read")
        self.assertEqual(run.status, 2, run.out)
        self.assertIn("use one of acted, escalated, none_needed", run.doc["error"]["message"])
        self.wake("w2")
        run = self.call("ack", "w2", "--fleet", "demo", "--actor", "captain", "--outcome", "acted")
        self.assertEqual(run.status, 2, run.out)
        self.assertIn("use one of read, acting, deferred, declined", run.doc["error"]["message"])
        self.assertEqual(self.acks(), [])

    def test_a_wake_that_carried_a_hang_reason_flags_its_checks(self):
        for code in ("stall_likely", "blocked"):
            with self.subTest(code=code):
                self.wake(code=code)
                self.check(key="captain:captain", scope="captain", subject="captain")
                self.ack("--outcome", "read")
                self.assertTrue(self.stored()["checks"]["captain:captain"]["flagged"])
        self.wake("w2")
        self.check(key="captain:other", scope="captain", subject="other", wake_ids=["w2"])
        self.ack("--outcome", "read", wake_id="w2")
        self.assertNotIn("flagged", self.stored()["checks"]["captain:other"])

    def test_a_check_alone_decides_the_kind_of_wake(self):
        self.check(key="captain:captain", scope="captain", subject="captain")
        run = self.call("ack", "w1", "--fleet", "demo", "--actor", "captain", "--outcome", "acted")
        self.assertEqual(run.status, 2)

    def test_a_receipt_with_no_outcome_leaves_a_check_as_it_was(self):
        self.check()
        run = self.ack()
        self.assertEqual(run.doc["matched"]["checks"], {"duty:quartermaster": "window_open"})
        self.assertNotIn("outcome", self.stored()["checks"]["duty:quartermaster"])

    def test_a_repeated_outcome_on_a_check_alone_is_ignored(self):
        self.check(flagged=True)
        self.ack("--outcome", "none_needed")
        run = self.ack("--outcome", "none_needed")
        self.assertEqual(run.doc["result"]["outcome"], "unchanged")
        self.assertEqual(len(self.acks()), 1)

    def test_a_captain_ack_is_never_an_outcome_of_its_own(self):
        self.check(key="captain:captain", scope="captain", subject="captain")
        self.ack("--outcome", "acting")
        check = self.stored()["checks"]["captain:captain"]
        self.assertEqual((check["state"], check["outcome"]), ("window_open", "acting"))
        self.assertNotIn("reset_outcome", check)

    def test_an_outcome_recorded_before_the_wake_does_not_count(self):
        self.check(wake_at="2026-12-27T10:30:00-05:00")
        self.ack("--outcome", "acted")
        self.assertEqual(self.stored()["checks"]["duty:quartermaster"]["state"], "window_open")

    def test_an_outcome_naming_another_wake_does_not_touch_the_check(self):
        self.check(wake_ids=["w9"])
        run = self.ack("--outcome", "acted")
        self.assertEqual(run.doc["matched"]["checks"], {})
        self.assertEqual(self.stored()["checks"]["duty:quartermaster"]["state"], "window_open")

    def test_a_check_that_cannot_reset_keeps_its_state(self):
        self.check(state="no_check")
        self.ack("--outcome", "acted")
        self.assertEqual(self.stored()["checks"]["duty:quartermaster"]["state"], "no_check")

    def test_a_dry_run_reports_the_match_and_changes_nothing(self):
        self.wake()
        before = self.state.read_text(encoding="utf-8")
        run = self.ack("--outcome", "read", "--dry-run")
        self.assertEqual(run.doc["matched"]["wake"], "acknowledged")
        self.assertEqual(self.state.read_text(encoding="utf-8"), before)
        self.assertFalse(self.log.exists())

    def test_the_outcome_is_repaired_by_case_and_a_stray_one_is_refused(self):
        self.wake()
        run = self.ack("--outcome", "READ")
        self.assertIn("case_fold", [note.get("step") for note in run.notes])
        self.assertEqual(self.call("ack", "w1", "--fleet", "demo", "--outcome", "maybe").status, 10)

    def test_the_text_is_the_detail_of_the_event(self):
        self.ack("--text", "on it")
        self.assertEqual(self.events()[0]["detail"], "on it")

    def test_a_wake_id_is_needed(self):
        self.assertEqual(self.call("ack", "--fleet", "demo").status, 10)


class ToolTests(unittest.TestCase):
    """The tool script."""

    def test_the_tool_runs(self):
        out = io.StringIO()
        with mock.patch.object(sys, "argv", ["event_log.py", "--help"]), mock.patch.object(sys, "stdout", out):
            with self.assertRaises(SystemExit) as caught:
                runpy.run_path(str(SCRIPTS_TOOL / "event_log.py"), run_name="__main__")
        self.assertEqual(caught.exception.code, 0)
        self.assertIn("ack", out.getvalue())
        self.assertIn("main", runpy.run_path(str(SCRIPTS_TOOL / "event_log.py")))

    def test_the_default_process_reads_the_real_environment(self):
        process = event_cli.Process()
        self.assertIn("HOME", process.environ)
        self.assertRegex(process.at(), r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d[+-]\d\d:\d\d$")


if __name__ == "__main__":
    unittest.main()
