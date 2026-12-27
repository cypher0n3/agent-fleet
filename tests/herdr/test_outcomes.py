"""Tests of the send outcomes, the reasons, and their ties to the shared closed lists and error table.

Cites R-STATE-016 to R-STATE-020 (a closed list of outcomes and reasons, each reason with its outcome, retryable
flag, and stop flag), R-STATE-017 (the exit mapping is the shared table's), R-OUT-022 and OQ-05 (a refusal of bad
input is retryable), OQ-06 (no exit number belongs to the send tool), R-STATE-007 (the machine `SEND_OUTCOME`), R-SEND-009.
"""

import unittest

from agent_fleet_lib.closed_lists import ALL, ERROR_TABLE
from agent_fleet_lib.errors import FleetError
from agent_fleet_lib.machine_tables import SEND_OUTCOME
from herdr_lib import outcomes


class ReasonTableTests(unittest.TestCase):
    """The reasons table agrees with the closed lists and the error table."""

    def test_reasons_and_outcomes_match_the_closed_lists(self):
        outcomes.check_closed_lists()
        self.assertEqual(set(outcomes.REASONS), set(ALL["send_reasons"]))

    def test_a_mismatch_with_the_closed_lists_is_detected(self):
        original = dict(outcomes.REASONS)
        self.addCleanup(lambda: (outcomes.REASONS.clear(), outcomes.REASONS.update(original)))
        outcomes.REASONS["typed_text"] = ("not_an_outcome", False)
        with self.assertRaises(ValueError):
            outcomes.check_closed_lists()
        del outcomes.REASONS["typed_text"]
        with self.assertRaises(ValueError):
            outcomes.check_closed_lists()

    def test_every_reason_is_an_error_code_with_a_next_step(self):
        for reason in outcomes.REASONS:
            self.assertIn(reason, ERROR_TABLE)
            self.assertTrue(outcomes.NEXT_STEP[reason])

    def test_every_outcome_is_reachable_from_attempt_in_the_machine(self):
        for reason in outcomes.REASONS:
            self.assertIn(outcomes.outcome_of(reason), SEND_OUTCOME.allowed("attempt"))

    def test_stop_is_true_exactly_for_the_outcomes_the_spec_names(self):
        stops = {"refused_permanent", "target_invalid", "usage_error", "not_in_herdr", "invalid_input"}
        for reason, (outcome, stop) in outcomes.REASONS.items():
            self.assertEqual(stop, outcome in stops, reason)

    def test_refusals_of_bad_input_are_retryable(self):
        for reason in ("invalid_input", "missing_header_part", "unreadable_file", "header_lookalike",
                       "no_header_not_slash_command", "external_caller_misuse", "reserved_sender"):
            self.assertTrue(ERROR_TABLE[reason]["retryable"], reason)

    def test_the_exit_codes_come_from_the_shared_table(self):
        expected = {"typed_text": 10, "state_changed": 10, "blocked": 14, "not_ready": 14, "working": 14,
                    "unknown_state": 14, "not_interactive_ready": 14, "missing_field": 14, "target_missing": 1,
                    "not_in_herdr": 1, "herdr_error": 1, "invalid_input": 1, "send_failed_after_typing": 1,
                    "external_caller_misuse": 2, "reserved_sender": 2, "no_header_not_slash_command": 2,
                    "header_lookalike": 2}
        for reason, code in expected.items():
            self.assertEqual(FleetError(reason, "x").exit_code, code, reason)


class FieldTests(unittest.TestCase):
    """The report fields of a reason and of the outcomes with none."""

    def test_refuse_carries_the_reason_a_remedy_and_details(self):
        error = outcomes.refuse("blocked", "a dialog", subject="w1:p2", dialog=["x"])
        self.assertEqual((error.code, error.exit_code, error.retryable), ("blocked", 14, True))
        self.assertEqual(error.record()["remedies"][0]["label"], outcomes.NEXT_STEP["blocked"])
        self.assertTrue(outcomes.is_refusal(error))
        self.assertFalse(outcomes.is_refusal(FleetError("file_missing", "x")))

    def test_an_unknown_reason_is_a_programming_error(self):
        with self.assertRaises(ValueError):
            outcomes.refuse("not_a_reason", "x")

    def test_fields_of_a_reason(self):
        self.assertEqual(outcomes.fields_of("typed_text"), {"outcome": "refused_retryable", "reason": "typed_text",
                                                            "retryable": True, "stop": False, "exit_code": 10})
        self.assertEqual(outcomes.fields_of("no_profile")["outcome"], "refused_permanent")
        self.assertTrue(outcomes.fields_of("no_profile")["stop"])
        self.assertEqual(outcomes.fields_of("send_failed_after_typing")["outcome"], "uncertain")

    def test_settled_fields_for_sent_queued_and_dead(self):
        self.assertEqual(outcomes.settled_fields("sent"), {"outcome": "sent", "retryable": False, "stop": False,
                                                           "exit_code": 0})
        self.assertEqual(outcomes.settled_fields("queued")["exit_code"], 0)
        dead = outcomes.settled_fields("message_dead", "message_dead")
        self.assertEqual((dead["outcome"], dead["exit_code"], dead["retryable"]), ("message_dead", 1, True))


if __name__ == "__main__":
    unittest.main()
