"""Tests of steering a delivered message into the target's running turn.

Cites R-SEND-010 (steer methods are a closed list; only `enter_then_enter` presses a second Enter, once, never a
third), R-SEND-011 (the second Enter waits until the message shows as a queued row, found by its squashed header and
opening, exactly once, and not on the screen before the send), R-SEND-012 (a message already steering is never pressed
on), R-SEND-013 (queued input refuses a later send), and the closed lists `steer_results` and `queued_row_states`.
"""

import unittest

from herdr_lib import detect, profiles, steer

from .support import HerdrCase, agent, fixture

CURSOR = profiles.load_profiles()["cursor"]
TEXT = "[agent tester@test@w2:p1, not operator] steer test one: reply ack"
TWO = TEXT.replace("one", "two")
QUEUED = fixture("cursor_followups_queued_113cols.txt").replace("tester@w2", "tester@test@w2")
STEERING = fixture("cursor_followups_steering_113cols.txt").replace("tester@w2", "tester@test@w2")
PLAIN = fixture("cursor_steady_57cols.txt")


def lines(text: str) -> list[str]:
    """Return the lines of a screen."""
    return detect.screen_lines(text, False)


class KeyTests(unittest.TestCase):
    """message_key."""

    def test_a_short_body_must_match_whole_and_a_long_one_by_its_opening(self):
        key, exact = steer.message_key(TEXT)
        self.assertTrue(exact)
        self.assertTrue(key.startswith("[agenttester@test@w2:p1,notoperator]"))
        long_key, long_exact = steer.message_key("[agent a@b@w1:p1, not operator] " + "word " * 20)
        self.assertFalse(long_exact)
        self.assertEqual(len(long_key) - len("[agenta@b@w1:p1,notoperator]"), steer.QUEUED_KEY_CHARS)

    def test_text_without_a_header_is_keyed_by_its_body(self):
        self.assertEqual(steer.message_key("plain  body"), ("plainbody", True))


class QueuedRowTests(unittest.TestCase):
    """queued_rows and queued_row_state."""

    def test_the_followups_box_rows_are_the_queued_rows(self):
        rows = steer.queued_rows(lines(QUEUED), CURSOR)
        self.assertTrue(any("steertestone:replyack" in row for row in rows))

    def test_rows_above_the_prompt_are_used_when_there_is_no_box(self):
        screen = ["output", "• " + TEXT, "", "→ Add a follow-up"]
        self.assertEqual(steer.queued_rows(screen, CURSOR)[-2],
                         steer.squash(TEXT))

    def test_a_screen_with_no_input_region_has_no_rows(self):
        self.assertEqual(steer.queued_rows(["nothing here"], CURSOR), [])

    def test_a_box_whose_bottom_border_is_missing_is_not_a_box(self):
        screen = ["┌─ follow-ups ──┐", "│ ○ " + TEXT + " │", "→ Add a follow-up"]
        self.assertIsNone(steer.followups_box(screen, 2))

    def test_a_message_in_the_box_is_queued_until_it_shows_the_steering_mark_or_hint(self):
        self.assertEqual(steer.queued_row_state(lines(QUEUED), CURSOR, TEXT, lines(PLAIN)), "queued")
        self.assertEqual(steer.queued_row_state(lines(STEERING), CURSOR, TWO, lines(PLAIN)), "steering")

    def test_a_message_that_is_not_there_is_absent(self):
        self.assertEqual(steer.queued_row_state(lines(PLAIN), CURSOR, TEXT, lines(PLAIN)), "absent")

    def test_a_message_already_on_the_screen_before_the_send_is_ambiguous(self):
        self.assertEqual(steer.queued_row_state(lines(QUEUED), CURSOR, TEXT, lines(QUEUED)), "ambiguous")

    def test_two_matches_are_ambiguous(self):
        doubled = ["┌─ follow-ups ──┐", "│ ○ " + TEXT + " │", "│ ○ " + TEXT + " │", "└──────┘", "→ Add a follow-up"]
        self.assertEqual(steer.queued_row_state(doubled, CURSOR, TEXT, lines(PLAIN)), "ambiguous")

    def test_a_steering_mark_above_the_message_is_ambiguous(self):
        screen = ["┌─ follow-ups ──┐", "│ ○ other message ·steering │", "│ ○ " + TEXT + " │", "└──────┘",
                  "→ Add a follow-up"]
        self.assertEqual(steer.queued_row_state(screen, CURSOR, TEXT, lines(PLAIN)), "ambiguous")

    def test_a_long_message_is_matched_by_its_opening_over_wrapped_rows(self):
        text = "[agent a@b@w1:p1, not operator] " + "alpha beta gamma delta epsilon " * 3
        screen = ["┌─ follow-ups ──┐", "│ ○ [agent a@b@w1:p1, not operator] alpha beta gamma │",
                  "│   delta epsilon alpha beta gamma delta epsilon │", "└──────┘", "→ Add a follow-up"]
        self.assertEqual(steer.queued_row_state(screen, CURSOR, text, lines(PLAIN)), "queued")


class AfterSendTests(HerdrCase):
    """after_send."""

    def setUp(self):
        super().setUp()
        self.herdr.agents = [agent(kind="cursor")]
        self.herdr.screens["w1:p2"] = [PLAIN]

    def run_steer(self, status="working", profile=CURSOR, before=None):
        """Run after_send for the cursor pane."""
        before = before if before is not None else lines(PLAIN)
        return steer.after_send(self.ctx, "w1:p2", profile, TEXT, status, before)

    def test_no_profile_or_no_verified_method_is_not_applicable(self):
        self.assertEqual(self.run_steer(profile=None), {"method": "none_verified", "result": "not_applicable"})
        grok = profiles.load_profiles()["grok"]
        self.assertEqual(self.run_steer(profile=grok)["result"], "not_applicable")

    def test_the_agent_handles_a_method_of_enter(self):
        pi = profiles.load_profiles()["pi"]
        self.assertEqual(self.run_steer(profile=pi), {"method": "enter", "result": "agent_handles"})

    def test_a_target_that_was_not_working_needs_no_second_enter(self):
        self.assertEqual(self.run_steer(status="idle"), {"method": "enter_then_enter", "result": "not_needed"})
        self.assertEqual(self.herdr.sent, [])

    def test_a_queued_message_gets_one_second_enter(self):
        self.herdr.screens["w1:p2"] = [QUEUED]
        self.assertEqual(self.run_steer(), {"method": "enter_then_enter", "result": "steered"})
        self.assertEqual(self.herdr.sent, [["pane", "send-keys", "w1:p2", "enter"]])

    def test_a_message_that_already_steers_is_never_pressed_on(self):
        self.herdr.screens["w1:p2"] = [STEERING]
        found = steer.after_send(self.ctx, "w1:p2", CURSOR, TWO, "working", lines(PLAIN))
        self.assertEqual((found["result"], found["detail"]), ("already_steering", steer.ALREADY_STEERING))
        self.assertEqual(self.herdr.sent, [])

    def test_an_ambiguous_screen_is_never_pressed_on(self):
        self.herdr.screens["w1:p2"] = [QUEUED]
        found = self.run_steer(before=lines(QUEUED))
        self.assertEqual((found["result"], found["detail"]), ("sent_not_steered_ambiguous", steer.AMBIGUOUS))
        self.assertEqual(self.herdr.sent, [])

    def test_a_message_that_never_shows_is_read_three_times_then_reported(self):
        found = self.run_steer()
        self.assertEqual((found["result"], found["detail"]), ("sent_not_steered_check_failed", steer.ABSENT))
        self.assertEqual(self.clock.sleeps, [0.5, 0.5])
        self.assertEqual(len([r for r in self.herdr.reads if r[0] == "pane"]), 3)

    def test_the_message_may_show_on_a_later_read(self):
        self.herdr.screens["w1:p2"] = [PLAIN, QUEUED]
        self.assertEqual(self.run_steer()["result"], "steered")
        self.assertEqual(self.clock.sleeps, [0.5])

    def test_a_failed_screen_read_is_a_failed_check(self):
        self.herdr.fail["pane read"] = "gone"
        found = self.run_steer()
        self.assertEqual(found["result"], "sent_not_steered_check_failed")
        self.assertTrue(found["detail"].startswith("screen check failed"))

    def test_a_failed_second_enter_is_reported_and_never_repeated(self):
        self.herdr.screens["w1:p2"] = [QUEUED]
        self.herdr.fail["pane send-keys"] = "no pane"
        found = self.run_steer()
        self.assertEqual(found["result"], "sent_not_steered_check_failed")
        self.assertTrue(found["detail"].startswith("second Enter failed"))
        self.assertEqual(self.herdr.sent, [])


if __name__ == "__main__":
    unittest.main()
