"""The captain no-idle check and its ladder."""

import unittest
from datetime import datetime, timedelta, timezone

from agent_fleet_lib import time_forms

from .event_support import load

noidle = load("noidle")
Sight = noidle.Sight

NOW = datetime(2026, 12, 27, 10, 0, 0, tzinfo=timezone(timedelta(hours=-5)))
WINDOW = timedelta(minutes=10)


def minutes(count):
    """Return the time `count` minutes after the start."""
    return NOW + timedelta(minutes=count)


class LadderCase(unittest.TestCase):
    """Runs the check of one captain."""

    def setUp(self):
        self.checks = {}

    def open(self, wake_id="w1", at=0, reason="work_pending"):
        """Deliver a wake."""
        noidle.delivered(self.checks, "captain", noidle.Delivery(reason, wake_id, "digest"), minutes(at), WINDOW)

    def settle(self, at, **sight):
        """Settle the check at a time and return the verdict."""
        return noidle.settle(self.checks, "captain", minutes(at), WINDOW, Sight(**sight))

    def record(self):
        """Return the check record."""
        return self.checks["captain:captain"]


class OpenTests(LadderCase):
    """Opening and joining."""

    def test_a_delivered_wake_opens_a_window_that_ends_after_the_window_time(self):
        self.open()
        record = self.record()
        self.assertEqual((record["state"], record["wake_ids"], record["trigger_reason"], record["digest"]),
                         ("window_open", ["w1"], "work_pending", "digest"))
        self.assertEqual(time_forms.parse(record["due_at"]), minutes(10))

    def test_a_second_wake_joins_the_open_window_and_a_repeated_id_is_one_wake(self):
        self.open()
        self.open("w2", 3)
        self.open("w2", 4)
        record = self.record()
        self.assertEqual((record["wake_ids"], time_forms.parse(record["due_at"])), (["w1", "w2"], minutes(10)))

    def test_nothing_is_owed_without_a_check(self):
        self.assertEqual(noidle.reminder(self.checks, "captain"), "")
        self.assertEqual(self.settle(0).events, [])


class MissTests(LadderCase):
    """The rungs."""

    def test_a_window_with_no_outcome_is_miss_one_and_owes_the_reminder(self):
        self.open()
        self.assertEqual(self.settle(9).events, [])
        verdict = self.settle(10)
        self.assertEqual(verdict.events, [("miss", "captain", {"count": 1, "captain": "captain",
                                                               "reason": "work_pending", "rung": "reprompt"})])
        self.assertEqual((self.record()["state"], self.record()["rung"]), ("reprompt_owed", "reprompt"))
        self.assertEqual(noidle.reminder(self.checks, "captain"), noidle.REMINDER)
        self.assertEqual(self.settle(60).events, [])

    def test_the_reminder_wake_starts_the_second_window(self):
        self.open()
        self.settle(10)
        self.open("w2", 20)
        record = self.record()
        self.assertEqual((record["state"], time_forms.parse(record["due_at"]), record["wake_ids"]),
                         ("window_open", minutes(30), ["w1", "w2"]))

    def test_miss_two_reaches_the_admiral_when_there_is_one_and_miss_three_the_operator(self):
        self.open()
        self.settle(10)
        self.open("w2", 20)
        verdict = self.settle(30, with_admiral=True)
        self.assertEqual((self.record()["state"], verdict.admiral, verdict.card), ("admiral_notified", True, None))
        verdict = self.settle(40, with_admiral=True)
        self.assertEqual((self.record()["state"], verdict.card, self.record()["card"], self.record()["card_key"]),
                         ("operator_card_open", "open", "pending", "no-idle:captain"))
        self.assertEqual(verdict.events[0][2]["rung"], "operator")

    def test_miss_two_without_an_admiral_reaches_the_operator(self):
        self.open()
        self.settle(10)
        self.open("w2", 20)
        self.assertEqual(self.settle(30).card, "open")
        self.assertEqual(self.record()["state"], "operator_card_open")

    def test_a_hung_pane_takes_the_operator_rung_at_the_first_miss(self):
        self.open()
        self.assertEqual(self.settle(10, hung=True).card, "open")
        self.assertEqual(self.record()["miss_count"], 1)

    def test_later_windows_count_a_miss_each_without_a_second_card(self):
        self.open()
        self.settle(10, hung=True)
        noidle.card_opened(self.record(), "captain")
        verdict = self.settle(20)
        self.assertEqual((verdict.card, verdict.events[0][2]["count"], self.record()["card"]), (None, 2, "open"))

    def test_a_pending_card_is_asked_for_again_each_tick(self):
        self.open()
        self.settle(10, hung=True)
        self.assertEqual(self.settle(11).card, "open")


class OutcomeTests(LadderCase):
    """Resets."""

    def test_a_visible_outcome_resets_the_check_and_it_goes_after_its_reset_is_mirrored(self):
        self.open()
        verdict = self.settle(3, outcome="board")
        checked = {"captain": "captain", "reason": "work_pending", "outcome": "board"}
        self.assertEqual(verdict.events, [("checked", "captain", checked)])
        self.assertEqual((self.record()["state"], self.record()["reset_outcome"]), ("reset", "board"))
        self.settle(4)
        self.assertEqual(self.checks, {})

    def test_reaching_the_minimum_or_a_full_fleet_clears_the_check_without_a_miss(self):
        for level, event, reset in (("minimum", True, "minimum_working"), ("full", False, "fleet_full")):
            with self.subTest(level=level):
                self.checks.clear()
                self.open()
                verdict = self.settle(99, level=level)
                self.assertEqual((bool(verdict.events), self.record()["reset_outcome"]), (event, reset))

    def test_a_reset_with_a_card_asks_for_it_to_be_closed_until_it_is(self):
        self.open()
        self.settle(10, hung=True)
        noidle.card_opened(self.record(), "captain")
        self.assertEqual(self.settle(11, outcome="motion").card, "close")
        self.assertEqual(self.settle(12).card, "close")
        self.record()["card"] = "none"
        self.settle(13)
        self.assertEqual(self.checks, {})


class HungTests(LadderCase):
    """A pane hung before any wake."""

    def test_the_check_is_opened_with_its_miss_and_moves_on_when_the_card_opens(self):
        verdict = noidle.open_hung(self.checks, "captain", WINDOW, NOW)
        self.assertEqual((verdict.card, verdict.events[0][2]), ("open", {"count": 1, "captain": "captain",
                                                                         "reason": "hung_unwoken", "rung": "operator"}))
        self.assertEqual(self.record()["state"], "hung_before_wake")
        self.assertEqual(self.settle(30).events, [])
        self.assertIn("before any delivered wake", noidle.card_question("captain", self.record()))
        noidle.card_opened(self.record(), "captain")
        self.assertEqual((self.record()["state"], self.record()["card"]), ("operator_card_open", "open"))

    def test_the_question_names_the_captain_the_reason_and_the_count(self):
        self.open()
        self.settle(10)
        question = noidle.card_question("captain", self.record())
        self.assertTrue("captain" in question and "work_pending" in question and "miss 1" in question)


class DutyScopeTests(LadderCase):
    """A duty check keeps its own key, alert key and hung reason."""

    def test_the_keys_name_the_scope_and_a_duty_alert_ends_in_the_episode_start(self):
        stamp = time_forms.compact_local(NOW)
        self.assertEqual(noidle.card_key("captain", "c", NOW), "no-idle:c")
        self.assertEqual(noidle.card_key("duty", "q", NOW), f"quartermaster-alert:q:{stamp}")
        self.assertEqual(noidle.card_key("admiral_duty", "a", NOW), f"admiral-alert:a:{stamp}")

    def test_a_duty_check_skips_the_admiral_rung_and_reaches_the_operator_at_miss_two(self):
        noidle.delivered(self.checks, "q", noidle.Delivery("routine_duties", "w1"), NOW, WINDOW, "duty")
        self.assertEqual(self.checks["duty:q"]["scope"], "duty")
        verdict = noidle.settle(self.checks, "q", minutes(10), WINDOW, Sight(), "duty")
        self.assertEqual(self.checks["duty:q"]["state"], "reprompt_owed")
        noidle.delivered(self.checks, "q", noidle.Delivery("no_idle_violation", "w2"), minutes(11), WINDOW, "duty")
        verdict = noidle.settle(self.checks, "q", minutes(21), WINDOW, Sight(), "duty")
        record = self.checks["duty:q"]
        self.assertEqual((verdict.card, record["state"], record["card"], record["wake_ids"]),
                         ("open", "operator_card_open", "pending", ["w1", "w2"]))
        self.assertTrue(record["card_key"].startswith("quartermaster-alert:q:"))

    def test_a_duty_holder_hung_before_any_wake_misses_with_the_scope_as_the_reason(self):
        verdict = noidle.open_hung(self.checks, "a", WINDOW, NOW, "admiral_duty")
        self.assertEqual(verdict.events[0][2]["reason"], "admiral_duty")
        self.assertEqual(self.checks["admiral_duty:a"]["state"], "hung_before_wake")
        noidle.card_opened(self.checks["admiral_duty:a"], "a")
        self.assertEqual(self.checks["admiral_duty:a"]["state"], "operator_card_open")
