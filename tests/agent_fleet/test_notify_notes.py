"""Tests of agent notes: rate limits, quiet hours, the held line, the stored counters, and the release of held notes.

Cites R-FLEET-165, R-FLEET-166, R-FLEET-168, R-FLEET-171, R-STATE-026, R-STATE-001 to R-STATE-004.
"""

import unittest
from datetime import timedelta

from agent_fleet_lib.errors import FleetError

from .budget_support import START, BudgetCase, instant, notify_notes as notes_mod, owned_state

HOUR = timedelta(hours=1)
CONFIG = notes_mod.Config()


def facts(key="k1", level="fyi", sender="w1", created=START):
    """Return the facts of a note."""
    return notes_mod.Facts(key, level, sender, created)


class ConfigTests(unittest.TestCase):
    """The limits of the policy."""

    def test_defaults_and_values(self):
        self.assertEqual(notes_mod.parse_config(None), CONFIG)
        found = notes_mod.parse_config({"title_max": 40, "body_max": 200, "urgent": {
            "per_sender_seconds": 0, "quiet_hours": "hold"}, "fyi": {"per_fleet_seconds": 60, "quiet_hours": "drop"}})
        self.assertEqual((found.title_max, found.body_max, found.interval("urgent"), found.quiet("urgent"),
                          found.interval("fyi"), found.quiet("fyi")), (40, 200, 0, "hold", 60, "drop"))
        self.assertEqual((CONFIG.interval("urgent"), CONFIG.quiet("urgent"), CONFIG.interval("fyi"),
                          CONFIG.quiet("fyi")), (900, "send", 3600, "hold"))

    def test_out_of_range_values_are_refused(self):
        for node in ({"title_max": 0}, {"body_max": 401}, {"urgent": {"quiet_hours": "drop"}},
                     {"fyi": {"per_fleet_seconds": -1}}, {"extra": 1}):
            with self.subTest(node=node), self.assertRaises(FleetError) as caught:
                notes_mod.parse_config(node)
            self.assertEqual(caught.exception.code, "policy_invalid")


class DecideTests(unittest.TestCase):
    """One note against the stored lists."""

    @staticmethod
    def stored(**fields):
        """Return a notes key."""
        return {"last_shown": {}, "held": [], "recent": [], **fields}

    def test_an_empty_state_shows_the_note(self):
        found = notes_mod.decide(self.stored(), CONFIG, facts(), START, False)
        self.assertEqual((found.action, found.line, found.counted), ("show", None, ()))

    def test_fyi_is_limited_per_fleet(self):
        shown = self.stored(last_shown={"fyi": instant(START - timedelta(minutes=30))})
        found = notes_mod.decide(shown, CONFIG, facts(sender="other"), START, False)
        self.assertEqual((found.action, found.cause), ("hold", "rate_limit"))
        old = self.stored(last_shown={"fyi": instant(START - 2 * HOUR)})
        self.assertEqual(notes_mod.decide(old, CONFIG, facts(), START, False).action, "show")

    def test_urgent_is_limited_per_sender(self):
        recent = [{"at": instant(START - timedelta(minutes=5)), "level": "urgent", "sender": "w1",
                   "result": "sent"}]
        shown = self.stored(recent=recent)
        self.assertEqual(notes_mod.decide(shown, CONFIG, facts(level="urgent"), START, False).cause, "rate_limit")
        self.assertEqual(notes_mod.decide(shown, CONFIG, facts(level="urgent", sender="w2"), START, False).action,
                         "show")
        failed = self.stored(recent=[{**recent[0], "result": "failed"}])
        self.assertEqual(notes_mod.decide(failed, CONFIG, facts(level="urgent"), START, False).action, "show")
        fyi = self.stored(recent=[{**recent[0], "level": "fyi"}])
        self.assertEqual(notes_mod.decide(fyi, CONFIG, facts(level="urgent"), START, False).action, "show")
        self.assertEqual(notes_mod.decide(shown, notes_mod.parse_config({"urgent": {"per_sender_seconds": 0}}),
                                          facts(level="urgent"), START, False).action, "show")

    def test_quiet_hours_by_level(self):
        self.assertEqual(notes_mod.decide(self.stored(), CONFIG, facts(), START, True).cause, "quiet_hours")
        self.assertEqual(notes_mod.decide(self.stored(), CONFIG, facts(level="urgent"), START, True).action, "show")
        drop = notes_mod.parse_config({"fyi": {"quiet_hours": "drop"}})
        found = notes_mod.decide(self.stored(), drop, facts(), START, True)
        self.assertEqual((found.action, found.cause), ("drop", "quiet_hours_dropped"))

    def test_the_held_line_counts_the_held_notes_since_the_last_shown(self):
        self.assertEqual(notes_mod.held_line(self.stored()), (None, ()))
        held = [{"key": "a", "at": instant(START - HOUR), "cause": "rate_limit"},
                {"key": "b", "at": instant(START - 2 * HOUR), "cause": "quiet_hours"}]
        shown = {"fyi": instant(START - 3 * HOUR), "urgent": instant(START - 4 * HOUR)}
        line, keys = notes_mod.held_line(self.stored(held=held, last_shown=shown))
        self.assertEqual((line, keys), ("+2 more since 07:00; see the decision log", ("a", "b")))
        line, _ = notes_mod.held_line(self.stored(held=held))
        self.assertEqual(line, "+2 more since 08:00; see the decision log")
        found = notes_mod.decide(self.stored(held=held), CONFIG, facts(), START, False)
        self.assertEqual((found.line, found.counted), ("+2 more since 08:00; see the decision log", ("a", "b")))


class SubmitTests(BudgetCase):
    """Deciding, sending, and recording."""

    def setUp(self):
        super().setUp()
        self.make_state()
        self.sent = []

    def send(self, outcome="sent"):
        """Return a sender that remembers the held line it was given."""
        def deliver(line):
            self.sent.append(line)
            return outcome
        return deliver

    def submit(self, note=None, quiet=False, now=None, outcome="sent", config=CONFIG):
        """Submit a note."""
        return notes_mod.submit(self.state, config, note or facts(), now or self.now, quiet, self.send(outcome))

    def test_a_shown_note_is_counted_and_a_later_one_of_the_same_level_is_held(self):
        answer = self.submit()
        self.assertEqual(answer, {"action": "show", "shown": True, "cause": None, "line": None})
        body = self.state_body()
        self.assertEqual(body["notes"]["last_shown"], {"fyi": instant(START)})
        self.assertEqual(body["notifications"]["k1"]["state"], "sent")
        self.tick(minutes=10)
        answer = self.submit(facts("k2", created=self.now))
        self.assertEqual((answer["action"], answer["cause"], answer["shown"]), ("hold", "rate_limit", False))
        self.assertEqual(self.sent, [None])
        body = self.state_body()
        self.assertEqual(body["notes"]["held"][0]["key"], "k2")
        self.assertEqual(body["notifications"]["k2"]["state"], "held_rate_limit")

    def test_the_next_shown_note_carries_the_held_line_and_clears_the_held_list(self):
        self.submit()
        self.tick(minutes=10)
        self.submit(facts("k2"))
        self.tick(hours=2)
        answer = self.submit(facts("k3"))
        self.assertEqual(answer["line"], "+1 more since 10:00; see the decision log")
        self.assertEqual(self.sent[-1], answer["line"])
        self.assertEqual(self.state_body()["notes"]["held"], [])

    def test_a_note_that_fails_to_send_is_failed_and_not_counted_as_shown(self):
        answer = self.submit(outcome="no display")
        self.assertEqual((answer["action"], answer["shown"]), ("show", False))
        body = self.state_body()
        self.assertEqual((body["notifications"]["k1"]["state"], body["notifications"]["k1"]["detail"]),
                         ("failed", "no display"))
        self.assertEqual(body["notes"]["last_shown"], {})
        self.assertEqual(self.submit(facts("k2"))["action"], "show")

    def test_quiet_hours_hold_or_drop(self):
        answer = self.submit(quiet=True)
        self.assertEqual((answer["action"], answer["cause"]), ("hold", "quiet_hours"))
        self.assertEqual(self.state_body()["notifications"]["k1"]["state"], "held_quiet_hours")
        drop = notes_mod.parse_config({"fyi": {"quiet_hours": "drop"}})
        answer = self.submit(facts("k2"), quiet=True, config=drop)
        self.assertEqual(answer["action"], "drop")
        body = self.state_body()
        self.assertEqual(body["notifications"]["k2"]["state"], "dropped")
        self.assertEqual([item["key"] for item in body["notes"]["held"]], ["k1"])

    def test_the_recent_list_keeps_a_day(self):
        self.submit(config=notes_mod.parse_config({"fyi": {"per_fleet_seconds": 0}}))
        self.tick(hours=25)
        self.submit(facts("k2"), config=notes_mod.parse_config({"fyi": {"per_fleet_seconds": 0}}))
        self.assertEqual(len(self.state_body()["notes"]["recent"]), 1)

    def test_counts_are_the_notes_shown_and_not_shown_in_a_day(self):
        self.submit()
        self.tick(minutes=10)
        self.submit(facts("k2"))
        recent = self.state_body()["notes"]
        self.assertEqual(notes_mod.counts(recent, self.now), {"sent": 1, "held": 1})
        self.assertEqual(notes_mod.counts(recent, self.now + 30 * HOUR), {"sent": 0, "held": 0})


class ReleaseTests(BudgetCase):
    """The daemon's release of notes held for quiet hours."""

    def setUp(self):
        super().setUp()
        self.make_state()
        self.sent = []
        self.cards = {}

    def hold(self, key, level="fyi", sender="w1", minutes=0):
        """Hold a note in quiet hours at a time."""
        self.cards[key] = facts(key, level, sender, START + timedelta(minutes=minutes))
        notes_mod.submit(self.state, CONFIG, self.cards[key], START + timedelta(minutes=minutes), True,
                         lambda line: "sent")

    def release(self, outcome="sent"):
        """Release the held notes."""
        def deliver(line):
            self.sent.append(line)
            return outcome
        return notes_mod.release(self.state, CONFIG, self.now, self.cards.get, deliver)

    def test_the_oldest_passes_and_its_line_counts_the_rest(self):
        self.hold("a", minutes=0)
        self.hold("b", minutes=1)
        self.now = START + 10 * HOUR
        answers = self.release()
        self.assertEqual([(item["key"], item["action"], item["shown"]) for item in answers],
                         [("a", "show", True), ("b", "hold", False)])
        self.assertEqual(self.sent, ["+1 more since 10:01; see the decision log"])
        body = self.state_body()
        self.assertEqual(body["notifications"]["a"]["state"], "sent")
        self.assertEqual(body["notifications"]["b"]["state"], "held_rate_limit")
        self.assertEqual(body["notes"]["held"], [])
        self.assertEqual(self.release(), [])

    def test_a_held_note_that_meets_the_rate_limit_again_stays_held_with_that_cause(self):
        self.hold("a")
        self.hold("b", sender="w2")
        self.now = START + 10 * HOUR
        recent = instant(self.now - timedelta(minutes=10))
        self.state.update("notes", lambda values: values["last_shown"].update(fyi=recent))
        answers = self.release()
        self.assertEqual((answers[0]["action"], answers[0]["cause"], self.sent), ("hold", "rate_limit", []))
        held = self.state_body()["notes"]["held"]
        self.assertEqual((held[0]["key"], held[0]["cause"]), ("a", "rate_limit"))
        self.assertEqual(self.state_body()["notes"]["recent"][-1]["result"], "skipped")

    def test_a_note_whose_card_is_gone_stays_held(self):
        self.hold("a")
        self.cards.clear()
        self.assertEqual(self.release(), [])
        self.assertEqual(len(self.state_body()["notes"]["held"]), 1)

    def test_a_failed_send_ends_the_hold_in_failed(self):
        self.hold("a")
        answers = self.release("no display")
        self.assertEqual((answers[0]["action"], answers[0]["shown"]), ("show", False))
        body = self.state_body()
        self.assertEqual(body["notes"]["recent"][-1]["result"], "failed")
        self.assertEqual(body["notes"]["held"], [])
        self.assertEqual((body["notifications"]["a"]["state"], body["notifications"]["a"]["detail"]),
                         ("failed", "no display"))

    def test_a_released_note_with_no_stored_state_is_entered_as_sent(self):
        self.hold("a")
        self.state.update("notifications", lambda values: values.clear())
        self.release()
        self.assertEqual(self.state_body()["notifications"]["a"]["state"], "sent")

    def test_only_quiet_hours_holds_are_released(self):
        self.hold("a")
        self.state.update("notes", lambda values: values["held"][0].update(cause="rate_limit"))
        self.assertEqual(self.release(), [])
        self.assertEqual(owned_state.empty_pool_readings()["recent"], [])


if __name__ == "__main__":
    unittest.main()
