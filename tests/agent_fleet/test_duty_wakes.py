"""The duty wake instance: scheduled wakes to the quartermaster and the admiral, and their ladder."""

import os
from dataclasses import replace

from agent_fleet_lib import time_forms

from .daemon_support import READY, FakeCapacity, daemon_ports, load, sent
from .test_daemon_ladder import LadderCase

noidle, wake_text = load("noidle"), load("wake_text")

DUTY = "hygiene-count"


class DutyCase(LadderCase):
    """A fleet with no captains, a quartermaster, and one hourly duty whose result file is fresh and clean."""

    def setUp(self):
        super().setUp()
        self.result = self.dir / "hygiene.yaml"
        self.write("repositories: []\n")
        self.holders = {"quartermaster": daemon_ports.Holder("qm", "/op", ("push",))}
        self.every = 60
        self.quiet = None
        self.setup_policy()
        self.reader.seen = {"qm": READY}
        self.sender.reports = []

    def setup_policy(self, extra=()):
        """Build the policy from the current schedule, holders and quiet hours."""
        duty = daemon_ports.Duty(DUTY, self.result, 90, every_minutes=self.every)
        self.policy = daemon_ports.Policy(
            tick_seconds=60, captains=(), duties=daemon_ports.Duties(
                100000, None, (duty, *extra), self.quiet, self.holders), no_idle=daemon_ports.NoIdle(10, 4))

    def write(self, text, age_minutes=0):
        """Write the result file with a given age."""
        self.result.write_text(text, encoding="utf-8")
        stamp = self.now.timestamp() - age_minutes * 60
        os.utime(self.result, (stamp, stamp))

    def fresh(self):
        """Touch the result file so it is not stale at the current time."""
        self.write(self.result.read_text(encoding="utf-8"))

    def duty_check(self, key="duty:qm"):
        """Return the stored duty check, or None."""
        return self.stored()["checks"].get(key)

    def last_entry(self):
        """Return the last wake log entry."""
        return self.entries()[-1]


class WakeTests(DutyCase):
    """The due wake."""

    def test_a_due_duty_wakes_the_holder_and_opens_a_check_that_keeps_the_next_wake_an_hour_away(self):
        self.go(sent("w1", "routine_duties"))
        self.assertEqual(self.sender.sent[0][0], "qm")
        self.assertEqual(self.sender.sent[0][1], [{"code": "routine_duties", "subject": DUTY}])
        self.assertEqual(self.names(), ["review_wake"])
        entry = self.last_entry()
        self.assertEqual((entry["captain"], entry["decision"], entry["result"]), ("qm", "wake", "delivered"))
        record = self.stored()["captains"]["qm"]
        self.assertEqual((record["state"], record["duty_wakes"][DUTY]["last_wake_at"]), ("delivered", self.stamp()))
        check = self.duty_check()
        self.assertEqual((check["state"], check["trigger_reason"], check["wake_ids"], check["scope"]),
                         ("window_open", "routine_duties", ["w1"], "duty"))
        self.fresh()
        self.go(sent("v1", "no_idle_violation"), minutes=59)
        self.assertEqual([item["code"] for item in self.sender.sent[1][1]], ["no_idle_violation"])
        self.fresh()
        self.go(sent("w2", "routine_duties"), minutes=1)
        self.assertEqual(self.sender.sent[2][1][0]["code"], "routine_duties")
        self.assertEqual(self.duty_check()["wake_ids"], ["w1", "v1", "w2"])

    def test_an_at_duty_is_due_after_its_time_and_not_before(self):
        self.write("repositories: []\n")
        local = self.now.astimezone()
        later = (local + (time_forms.parse("2026-12-27T00:30:00-05:00") - time_forms.parse(
            "2026-12-27T00:00:00-05:00"))).strftime("%H:%M")
        at = daemon_ports.Duty("note", self.result, 90, at=(later,))
        self.setup_policy((at,))
        self.go(sent("w1"))
        self.assertEqual([item["subject"] for item in self.sender.sent[0][1]], [DUTY])
        self.fresh()
        self.go(sent("v1"), minutes=29)
        self.assertEqual([item["code"] for item in self.sender.sent[1][1]], ["no_idle_violation"])
        self.fresh()
        self.go(sent("w2"), minutes=2)
        self.assertEqual([item["subject"] for item in self.sender.sent[2][1]], ["note"])

    def test_a_flagged_result_adds_the_flag_to_the_wake_and_the_check(self):
        self.write("repositories:\n  - repository: r\n    over_cap: true\n")
        self.go(sent("w1"))
        self.assertEqual([item["code"] for item in self.sender.sent[0][1]], ["routine_duties", "duty_flagged"])
        self.assertEqual(self.duty_check()["trigger_reason"], "duty_flagged")
        self.assertEqual(self.events[0][1]["reason"], "duty_flagged")

    def test_a_stale_result_is_a_missed_duty_warning_and_a_flag(self):
        self.write("repositories: []\n", age_minutes=91)
        self.go(sent("w1"))
        self.assertEqual(self.last_entry()["warnings"], [{"code": "duty_missed", "subject": DUTY,
                                                          "message": f"{DUTY}: missed"}])
        self.assertEqual(self.duty_check()["trigger_reason"], "duty_flagged")

    def test_a_stalled_captain_in_the_same_tick_flags_the_wake(self):
        self.policy = daemon_ports.Policy(
            tick_seconds=60, captains=("captain",), duties=self.policy.duties, no_idle=self.policy.no_idle)
        self.reader.seen = {"qm": READY, "captain": READY}
        self.board.given = {"captain": {"reasons": [{"code": "stall_likely", "subject": "w"}]}}
        self.go(sent("w1", "stall_likely"), sent("w2"))
        self.assertEqual(self.duty_check()["trigger_reason"], "duty_flagged")

    def test_a_flagged_wake_joining_an_open_check_marks_it_flagged(self):
        self.go(sent("w1"))
        self.write("repositories:\n  - repository: r\n    over_cap: true\n")
        self.go(sent("w2"), minutes=60)
        check = self.duty_check()
        self.assertEqual((check["trigger_reason"], check["wake_ids"]), ("duty_flagged", ["w1", "w2"]))


class TextTests(DutyCase):
    """The words of a duty wake: the policy's prompt texts, and the reminder of a missed window."""

    def with_prompts(self, prompts):
        """Put the prompt texts into the policy."""
        self.policy = replace(self.policy, pacing=daemon_ports.Pacing(prompts=prompts))

    def test_a_duty_wake_carries_the_policys_header_and_pointers(self):
        self.with_prompts({"header": "HEAD", "verify_pointer": "VERIFY", "duties_pointer": "DUTIES",
                           "review_pointer": "REVIEW"})
        self.go(sent("w1", "routine_duties"))
        body = self.sender.bodies[0]
        self.assertEqual((body.header, body.text.splitlines()), ("HEAD", ["VERIFY", "DUTIES", "REVIEW"]))
        self.assertEqual(self.sender.reminders, [""])

    def test_a_duty_wake_carries_the_backends_section_and_its_pointer(self):
        self.capacity = FakeCapacity(False, lines=["Backends:", "  gpu-a: 2 of 3"])
        self.with_prompts({"backend_pointer": "SEE BACKENDS"})
        self.go(sent("w1", "routine_duties"))
        self.assertEqual(self.sender.bodies[0].text.splitlines()[1:], ["SEE BACKENDS", "Backends:", "  gpu-a: 2 of 3"])

    def test_the_backends_section_rides_only_a_wake_with_a_dispatching_reason(self):
        self.capacity = FakeCapacity(False, lines=["Backends:", "  gpu-a: 2 of 3"])
        self.go(sent("w1", "routine_duties"))
        self.go(sent("v1", "no_idle_violation"), minutes=11)
        self.assertEqual([item["code"] for item in self.sender.sent[1][1]], ["no_idle_violation"])
        self.assertNotIn("Backends:", self.sender.bodies[1].text)

    def test_an_unreadable_backend_registry_is_a_degraded_warning_of_the_duty_wake(self):
        self.capacity = FakeCapacity(False, lines=None)
        self.go(sent("w1", "routine_duties"))
        self.assertIn("degraded subject=fleet-monitor message=backend registry unreadable",
                      self.sender.bodies[0].text)
        self.assertEqual(self.last_entry().get("warnings", [])[-1]["message"], "backend registry unreadable")

    def test_a_duty_wake_without_prompt_texts_points_to_the_standing_instructions(self):
        self.go(sent("w1", "routine_duties"))
        self.assertEqual(self.sender.bodies[0].text, wake_text.POINTER + "\n")

    def test_the_reminder_of_a_missed_window_is_the_built_in_wording_without_a_prompt_text(self):
        self.go(sent("w1", "routine_duties"))
        self.go(sent("v1", "no_idle_violation"), minutes=11)
        self.assertEqual(self.sender.reminders[-1], noidle.REMINDER)

    def test_the_reminder_of_a_missed_window_is_the_policys_wording_when_it_gives_one(self):
        self.with_prompts({"no_idle_violation": "BE BUSY"})
        self.go(sent("w1", "routine_duties"))
        self.go(sent("v1", "no_idle_violation"), minutes=11)
        self.assertEqual(self.sender.reminders[-1], "BE BUSY")


class SkipTests(DutyCase):
    """Wakes that cannot go."""

    def test_the_holders_pane_decides_whether_the_wake_goes(self):
        cases = ((None, "captain_missing"), (daemon_ports.Observation("blocked"), "captain_not_wakeable"),
                 (daemon_ports.Observation("ready", "draft"), "input_not_empty"),
                 (daemon_ports.Observation("ready", "unverified", "no_frame"), "input_unverified"),
                 (daemon_ports.Observation("ready", compacting=True), "compacting"))
        for number, (observation, code) in enumerate(cases):
            with self.subTest(code=code):
                self.reader.seen = {"qm": observation}
                self.go(minutes=number and 1)
                entry = self.last_entry()
                self.assertEqual((entry["decision"], entry["reason"]["code"], entry["reason"]["subject"]),
                                 ("skip", code, "qm"))
        self.assertEqual(self.sender.sent, [])
        self.assertIsNone(self.stored()["captains"].get("qm", {}).get("duty_wakes"))

    def test_a_send_that_is_not_delivered_is_logged_and_tried_again(self):
        report = daemon_ports.SendReport("target_missing", sent().composed, exit_code=3)
        self.go(report)
        entry = self.last_entry()
        self.assertEqual((entry["result"], entry["reason"]["code"], entry["reason"]["detail"]["send_outcome"]),
                         ("not_delivered", "send_refused", "target_missing"))
        self.assertIsNone(self.duty_check())
        self.go(daemon_ports.SendReport("herdr_error", None), minutes=1)
        self.assertNotIn("wake_id", self.last_entry()["send"])
        self.go(sent("w1"), minutes=1)
        self.assertEqual(self.duty_check()["wake_ids"], ["w1"])

    def test_a_duty_with_no_holder_is_a_logged_skip_and_the_other_role_does_not_take_it(self):
        self.holders = {"quartermaster": self.holders["quartermaster"]}
        note = daemon_ports.Duty("status-note", self.result, 90, every_minutes=60)
        self.setup_policy((note,))
        self.go(sent("w1"))
        skipped = [item for item in self.entries() if item.get("reason", {}).get("code") == "role_missing"]
        self.assertEqual(skipped[0]["captain"], "status-note")
        self.assertEqual([item["subject"] for item in self.sender.sent[0][1]], [DUTY])

    def test_the_admiral_holds_the_resource_duties_when_there_is_no_quartermaster_and_the_status_note(self):
        self.holders = {"admiral": daemon_ports.Holder("adm", "/op")}
        note = daemon_ports.Duty("status-note", self.result, 90, every_minutes=60)
        self.setup_policy((note,))
        self.reader.seen = {"adm": READY}
        self.go(sent("w1"), sent("w2"))
        self.assertEqual(sorted(self.stored()["checks"]), ["admiral_duty:adm", "duty:adm"])
        self.assertEqual(len(self.sender.sent), 2)

    def test_the_status_note_is_held_in_quiet_hours_unless_a_flag_makes_it_a_problem(self):
        self.holders = {"admiral": daemon_ports.Holder("adm", "/op")}
        self.quiet = ("00:00", "23:59")
        note = daemon_ports.Duty("status-note", self.result, 90, every_minutes=60)
        self.setup_policy((note,))
        self.reader.seen = {"adm": READY}
        self.now = self.now.replace(hour=12, minute=0)
        self.write("repositories: []\n")
        self.go(sent("w1"))
        self.assertEqual([item["subject"] for item in self.sender.sent[0][1]], [DUTY])
        self.assertEqual(len(self.sender.sent), 1)
        self.write("repositories:\n  - repository: r\n    over_cap: true\n")
        self.go(sent("w2"), sent("w3"), minutes=61)
        self.assertEqual(len(self.sender.sent), 3)


class LadderTests(DutyCase):
    """The duty check's ladder."""

    def miss(self, minutes=11):
        """Pass a window with the result file kept fresh."""
        self.fresh()
        self.board.given = {}
        self.tick(minutes=0)
        self.go(minutes=minutes)

    def test_miss_one_delivers_a_no_idle_violation_wake_that_starts_the_second_window(self):
        self.go(sent("w1"))
        self.fresh()
        self.go(sent("w2", "no_idle_violation"), minutes=10)
        self.assertEqual(self.names()[-2:], ["miss", "review_wake"])
        self.assertEqual([item["code"] for item in self.sender.sent[1][1]], ["no_idle_violation"])
        self.assertEqual((self.duty_check()["state"], self.duty_check()["miss_count"], self.duty_check()["wake_ids"]),
                         ("window_open", 1, ["w1", "w2"]))

    def test_miss_two_writes_one_alert_file_and_opens_no_card(self):
        self.go(sent("w1"))
        self.fresh()
        self.go(sent("w2"), minutes=10)
        self.fresh()
        self.go(minutes=10)
        record = self.duty_check()
        self.assertEqual((record["state"], record["card"], record["rung"]), ("operator_card_open", "open", "operator"))
        name, key, text, kind = self.alerts.opened[0]
        self.assertTrue(key.startswith("quartermaster-alert:qm:"))
        self.assertIn("w2", text)
        self.assertIn("miss 2", text)
        self.assertEqual((name, kind, self.cards.opened), ("qm", "duty_no_outcome", []))
        self.assertEqual(self.names()[-2:], ["miss", "notify"])
        self.assertEqual(self.events[-1][1], {"key": key, "result": "sent"})
        self.fresh()
        self.go(minutes=10)
        self.assertEqual(len(self.alerts.opened), 1)
        self.assertEqual(self.duty_check()["miss_count"], 3)

    def test_a_failed_alert_is_logged_and_retried_without_a_new_miss(self):
        self.alerts.open_error = "no inbox"
        self.go(sent("w1"))
        self.fresh()
        self.go(sent("w2"), minutes=10)
        self.fresh()
        self.go(minutes=10)
        self.assertEqual(self.duty_check()["card"], "pending")
        errors = [item for item in self.entries() if item["decision"] == "error"]
        self.assertEqual(errors[-1]["warnings"][0]["message"], "no inbox")
        misses = self.names().count("miss")
        self.alerts.open_error = None
        self.go(minutes=1)
        self.assertEqual((self.duty_check()["card"], self.duty_check()["state"], self.names().count("miss")),
                         ("open", "operator_card_open", misses))

    def test_an_outcome_closes_the_alert_and_the_check_goes(self):
        self.go(sent("w1"))
        self.fresh()
        self.go(sent("w2"), minutes=10)
        self.fresh()
        self.go(minutes=10)
        key = self.duty_check()["card_key"]
        self.seed(lambda body: body["checks"]["duty:qm"].update(state="reset", reset_outcome="duty_acted"))
        self.alerts.close_error = "busy"
        self.fresh()
        self.go(minutes=1)
        self.assertEqual(self.duty_check()["card"], "open")
        self.alerts.close_error = None
        self.fresh()
        self.go(minutes=1)
        self.assertEqual(self.alerts.closed[-1][1], key)
        self.assertEqual(self.duty_check()["card"], "none")
        self.fresh()
        self.go(minutes=1)
        self.assertIsNone(self.duty_check())

    def test_a_holder_pane_hung_for_a_window_before_any_wake_opens_a_check_and_an_alert(self):
        self.reader.seen = {"qm": daemon_ports.Observation("blocked")}
        self.go()
        self.assertIsNone(self.duty_check())
        self.go(minutes=10)
        record = self.duty_check()
        self.assertEqual((record["state"], record["card"], record["trigger_reason"]),
                         ("operator_card_open", "open", "duty"))
        self.assertEqual(self.alerts.opened[0][3], "duty_pane_hung")
        self.assertIn("before any delivered duty wake", self.alerts.opened[0][2])
        self.assertEqual(self.names().count("miss"), 1)

    def test_the_admirals_checks_are_their_own_scope_and_a_recovered_pane_forgets_its_hang(self):
        self.holders = {"admiral": daemon_ports.Holder("adm", "/op")}
        note = daemon_ports.Duty("status-note", self.result, 90, every_minutes=60)
        self.setup_policy((note,))
        self.reader.seen = {"adm": daemon_ports.Observation("blocked")}
        self.go()
        self.reader.seen = {"adm": READY}
        self.go(sent("w1"), sent("w2"), minutes=9)
        self.reader.seen = {"adm": daemon_ports.Observation("blocked")}
        self.fresh()
        self.go(minutes=2)
        self.assertEqual(self.alerts.opened, [])
        self.assertEqual(sorted(self.stored()["checks"]), ["admiral_duty:adm", "duty:adm"])

    def test_without_alert_files_the_card_stays_pending(self):
        self.escalation = daemon_ports.Escalation(self.evidence, self.cards)
        self.reader.seen = {"qm": daemon_ports.Observation("blocked")}
        self.go()
        self.go(minutes=10)
        self.assertEqual(self.duty_check()["card"], "pending")

    def test_a_policy_without_escalation_still_wakes_the_holder(self):
        self.escalation = None
        self.go(sent("w1"))
        self.assertEqual(self.duty_check()["wake_ids"], ["w1"])
        self.go(sent("v1", "no_idle_violation"), minutes=11)
        self.assertEqual((self.duty_check()["state"], self.duty_check()["wake_ids"]), ("window_open", ["w1", "v1"]))
