"""Tests of one target's checks: the three tiers, the state and screen checks, and the delivery command.

Cites R-SEND-001 (a send passes only after the box was read as empty, except through the last-resort tier), R-SEND-009,
R-FLEET-016 (three tiers; tier 3 refuses a blocked, working, unknown, or not-ready agent, typed text the profile can
identify, and any busy or dialog sign), R-FLEET-005 (a blocked dialog, a changed state, and a working target under
`--disable-working` refuse; a working target otherwise passes), R-STATE-018 (the reasons), OQ-15.
"""

import unittest
from dataclasses import replace

from agent_fleet_lib.errors import FleetError
from herdr_lib import target as tg
from herdr_lib.targets import Found

from .support import HerdrCase, agent


class Base(HerdrCase):
    """Helpers over a target for `w1:p2`."""

    def build(self, requested="w1:p2", **options):
        """Build a target with the given options."""
        return tg.build(self.ctx, requested, tg.Options(**options))

    def refusal(self, target):
        """Return the code check_ready raises, or None."""
        try:
            target.check_ready()
        except FleetError as error:
            return error.code
        return None


class BuildTests(Base):
    """tg.build and the tier of a target."""

    def test_a_detected_kind_with_a_profile_is_tier_one(self):
        target = self.build()
        self.assertEqual((target.tier, target.tui, target.pane), (1, "claude", "w1:p2"))
        self.assertEqual(target.describe(), {"requested": "w1:p2", "pane_id": "w1:p2", "tui": "claude"})
        self.assertEqual(target.tier_fields(), {"tier": 1, "raw_fallback_reason": None})
        self.assertTrue(target.keeps_line_breaks)

    def test_a_tui_override_is_tier_two_and_folds_line_breaks(self):
        target = self.build(tui="pi")
        self.assertEqual((target.tier, target.tui), (2, "pi"))
        self.assertFalse(target.keeps_line_breaks)

    def test_tui_and_expect_tui_are_repaired_to_a_profile_name_with_a_note(self):
        target = self.build(tui="Pi", expect_tui="CLAUDE")
        self.assertEqual((target.tui, target.options.expect_tui), ("pi", "claude"))
        self.assertEqual([(n["code"], n["step"], n["from"], n["to"]) for n in self.ctx.notes],
                         [("repaired", "case_fold", "Pi", "pi"), ("repaired", "case_fold", "CLAUDE", "claude")])

    def test_a_tui_that_is_no_profile_is_a_retryable_refusal_with_candidates(self):
        for option in ("tui", "expect_tui"):
            with self.subTest(option=option), self.assertRaises(FleetError) as caught:
                self.build(**{option: "clxyz"})
            record = caught.exception.record()
            self.assertEqual((record["code"], record["retryable"]), ("input_unrecognized", True))
            self.assertIn("claude", record["candidates"])

    def test_a_one_edit_typo_of_a_tui_is_applied_with_a_close_match_note(self):
        target = self.build(tui="claued")
        self.assertEqual(target.tui, "claude")
        self.assertEqual([n["step"] for n in self.ctx.notes], ["close_match"])

    def test_a_kind_without_a_profile_is_refused_unless_raw_fallback_is_asked(self):
        self.herdr.agents = [agent(kind="mystery")]
        with self.assertRaises(FleetError) as caught:
            self.build()
        self.assertEqual(caught.exception.code, "no_profile")
        target = self.build(raw_fallback=True)
        self.assertEqual(target.undetected, "no_profile")
        self.assertFalse(target.keeps_line_breaks)

    def test_kinds_that_do_not_keep_line_breaks_fold_them(self):
        self.herdr.agents = [agent(kind="cursor")]
        self.assertFalse(self.build().keeps_line_breaks)
        self.herdr.agents = [agent(kind="codex")]
        self.assertTrue(self.build().keeps_line_breaks)

    def test_a_pane_id_herdr_no_longer_lists_may_be_reached_only_with_raw_fallback(self):
        self.herdr.agents = [agent("w1:p9")]
        with self.assertRaises(FleetError) as caught:
            self.build()
        self.assertEqual(caught.exception.code, "target_missing")
        target = self.build(raw_fallback=True)
        self.assertEqual((target.undetected, target.pane), ("target_missing", "w1:p2"))
        with self.assertRaises(FleetError):
            self.build("nobody", raw_fallback=True)

    def test_the_profile_names_are_the_values_of_tui(self):
        self.assertIn("claude", tg.profile_names())


class SendArgvTests(Base):
    """The herdr command a tier uses."""

    def test_tier_one_prompts_the_agent_and_tiers_two_and_three_run_in_the_pane(self):
        self.assertEqual(self.build().send_argv(), ["agent", "prompt", "w1:p2"])
        self.assertEqual(self.build(tui="claude").send_argv(), ["pane", "run", "w1:p2"])
        target = self.build()
        target.raw_reason = "no_profile"
        self.assertEqual((target.tier, target.send_argv()), (3, ["pane", "run", "w1:p2"]))

    def test_xorc_always_runs_in_the_pane(self):
        self.herdr.agents = [agent(kind="xorc")]
        self.assertEqual(self.build().send_argv(), ["pane", "run", "w1:p2"])


class CheckTests(Base):
    """check_ready on the profile path."""

    def test_an_idle_agent_with_an_empty_box_passes_and_records_what_it_saw(self):
        target = self.build()
        self.assertIsNone(self.refusal(target))
        self.assertEqual(target.observed["input"], "empty")
        self.assertEqual((target.observed["agent_status"], target.observed["seq"]), ("idle", 1))
        self.assertEqual(target.observed["observed_at"][:4], "2027")
        self.assertTrue(target.screen_before)

    def test_a_claude_screen_is_read_with_its_escapes_for_the_faint_suggestion(self):
        self.build().check_ready()
        self.assertIn(["pane", "read", "w1:p2", "--source", "visible", "--ansi"], self.herdr.reads)

    def test_a_profile_without_faint_text_is_read_plain(self):
        self.herdr.agents = [agent(kind="pi")]
        self.set_screen("pi_idle.txt")
        self.build().check_ready()
        self.assertIn(["pane", "read", "w1:p2", "--source", "visible"], self.herdr.reads)

    def test_typed_text_refuses_and_is_recorded_as_the_input(self):
        self.set_screen("claude_typed.ansi")
        target = self.build()
        self.assertEqual(self.refusal(target), "typed_text")
        self.assertEqual(target.observed["input"], "typed_text")

    def test_a_blocked_agent_refuses_with_the_dialog(self):
        self.herdr.agents = [agent(status="blocked")]
        with self.assertRaises(FleetError) as caught:
            self.build().check_ready()
        self.assertEqual(caught.exception.code, "blocked")
        self.assertIn("Allow this command?", caught.exception.record()["dialog"][0])

    def test_a_blocked_agent_whose_dialog_cannot_be_read_still_refuses(self):
        self.herdr.agents = [agent(status="blocked")]
        self.herdr.fail["agent read"] = "no pane"
        self.assertEqual(self.refusal(self.build()), "blocked")

    def test_states_that_are_not_ready_refuse(self):
        for status in ("unknown", "mystery"):
            self.herdr.agents = [agent(status=status)]
            self.assertEqual(self.refusal(self.build()), "unknown_state", status)
        self.herdr.agents = [agent(interactive_ready=False)]
        self.assertEqual(self.refusal(self.build()), "not_interactive_ready")

    def test_a_missing_interactive_ready_does_not_refuse_but_a_missing_status_does(self):
        row = agent()
        del row["interactive_ready"]
        self.herdr.agents = [row]
        self.assertIsNone(self.refusal(self.build()))
        for missing in ("agent_status", "state_change_seq"):
            row = agent()
            del row[missing]
            self.herdr.agents = [row]
            self.assertEqual(self.refusal(self.build()), "missing_field", missing)

    def test_a_working_agent_passes_unless_disable_working_is_set(self):
        self.herdr.agents = [agent(status="working")]
        self.assertIsNone(self.refusal(self.build()))
        self.assertEqual(self.refusal(self.build(disable_working=True)), "working")

    def test_a_state_that_changes_during_the_checks_refuses(self):
        def bump(row):
            if self.herdr.reads:
                row["state_change_seq"] += 1
        self.herdr.agent_get_hook = bump
        self.assertEqual(self.refusal(self.build()), "state_changed")

    def test_herdr_returning_no_agent_is_a_herdr_error(self):
        target = self.build()
        self.herdr.agents = []
        self.assertEqual(self.refusal(target), "herdr_error")

    def test_a_failed_screen_read_is_a_herdr_error_and_leaves_the_input_unchecked(self):
        target = self.build()
        self.herdr.fail["pane read"] = "gone"
        self.assertEqual(self.refusal(target), "herdr_error")
        self.assertEqual(target.observed["input"], "unchecked")


class RawFallbackTests(Base):
    """Tier 3."""

    def setUp(self):
        super().setUp()
        self.herdr.agents = [agent(kind="codex")]

    def test_an_unrecognized_screen_falls_back_to_the_raw_checks_and_reports_tier_three(self):
        self.herdr.screens["w1:p2"] = ["›\n\n  an unknown status bar\n"]
        target = self.build(raw_fallback=True)
        target.check_ready()
        self.assertEqual((target.tier, target.raw_reason, target.observed["input"]),
                         (3, "unrecognized_chrome", "unverified"))
        self.assertEqual(target.tier_fields()["raw_fallback_reason"], "unrecognized_chrome")

    def test_other_profile_refusals_do_not_fall_back(self):
        self.herdr.screens["w1:p2"] = ["› typed text\n"]
        self.assertEqual(self.refusal(self.build(raw_fallback=True)), "typed_text")
        self.assertEqual(self.refusal(self.build()), "typed_text")

    def test_an_unrecognized_screen_without_raw_fallback_refuses(self):
        self.herdr.screens["w1:p2"] = ["›\n\n  an unknown status bar\n"]
        self.assertEqual(self.refusal(self.build()), "unrecognized_chrome")

    def test_a_kind_with_no_profile_goes_straight_to_the_raw_checks(self):
        self.herdr.agents = [agent(kind="mystery")]
        self.herdr.screens["w1:p2"] = ["plain output\n"]
        target = self.build(raw_fallback=True)
        target.check_ready()
        self.assertEqual((target.tier, target.raw_reason), (3, "no_profile"))

    def test_the_raw_tier_still_refuses_a_busy_or_blocked_or_unready_agent(self):
        cases = (({"status": "working"}, "working"), ({"status": "blocked"}, "blocked"),
                 ({"status": "unknown"}, "unknown_state"), ({"interactive_ready": False}, "not_interactive_ready"))
        for extra, code in cases:
            self.herdr.agents = [agent(kind="mystery", **extra)]
            self.assertEqual(self.refusal(self.build(raw_fallback=True)), code, extra)

    def test_the_raw_tier_refuses_every_busy_or_dialog_sign(self):
        self.herdr.agents = [agent(kind="mystery")]
        for sign in ("esc to interrupt", "2 messages to be submitted", "Do you want to proceed? (y/n)",
                     "Trust this workspace?", "Working..."):
            self.herdr.screens["w1:p2"] = [f"output\n{sign}\n"]
            self.assertEqual(self.refusal(self.build(raw_fallback=True)), "raw_unsafe", sign)

    def test_the_raw_tier_refuses_typed_text_and_queued_input_the_profile_can_see(self):
        self.herdr.screens["w1:p2"] = ["› run the tests\n"]
        target = self.build(raw_fallback=True)
        target.options = replace(target.options, undetected="no_profile")
        self.assertEqual(self.refusal(target), "typed_text")
        self.herdr.agents = [agent(kind="grok")]
        self.set_screen("grok_queued.txt")
        target = self.build(raw_fallback=True)
        target.options = replace(target.options, undetected="no_profile")
        self.assertEqual(self.refusal(target), "unsafe_submit")

    def test_the_raw_tier_passes_a_profile_screen_it_cannot_judge(self):
        self.herdr.screens["w1:p2"] = ["no prompt row here\n"]
        target = self.build(raw_fallback=True)
        target.options = replace(target.options, undetected="no_profile")
        target.check_ready()
        self.assertEqual(target.observed["input"], "unverified")

    def test_a_pane_herdr_does_not_list_gets_a_screen_check_and_no_state_check(self):
        self.herdr.agents = []
        self.herdr.screens["w1:p2"] = ["a plain shell prompt\n"]
        target = self.build(raw_fallback=True)
        target.check_ready()
        self.assertEqual((target.tier, target.raw_reason, target.observed["input"]),
                         (3, "target_missing", "unverified"))
        self.herdr.screens["w1:p2"] = ["esc to interrupt\n"]
        self.assertEqual(self.refusal(target), "raw_unsafe")
        self.assertEqual(target.observed["input"], "raw_unsafe")

    def test_a_state_change_during_the_raw_checks_refuses(self):
        self.herdr.agents = [agent(kind="mystery")]
        self.herdr.screens["w1:p2"] = ["plain\n"]
        self.herdr.agent_get_hook = lambda row: row.update(state_change_seq=row["state_change_seq"] + 1) \
            if self.herdr.reads else None
        self.assertEqual(self.refusal(self.build(raw_fallback=True)), "state_changed")

    def test_a_failed_screen_read_in_the_raw_tier_is_a_herdr_error(self):
        self.herdr.agents = [agent(kind="mystery")]
        self.herdr.fail["pane read"] = "gone"
        target = self.build(raw_fallback=True)
        self.assertEqual(self.refusal(target), "herdr_error")
        self.assertEqual(target.observed["input"], "unchecked")


class RefreshTests(Base):
    """refresh."""

    def test_refresh_reads_the_state_again_and_marks_the_input_submitted(self):
        target = self.build()
        target.check_ready()
        self.herdr.agents[0]["agent_status"] = "working"
        target.refresh()
        self.assertEqual((target.observed["input"], target.observed["agent_status"]), ("submitted", "working"))

    def test_a_failed_refresh_is_recorded_not_raised(self):
        target = self.build()
        self.herdr.agents = []
        target.refresh()
        self.assertEqual(target.observed["input"], "submitted")
        self.assertIn("refresh_error", target.observed)

    def test_an_undetected_pane_is_not_refreshed(self):
        target = tg.Target(self.ctx, "w1:p2", Found("w1:p2", "", ""), tg.Options(undetected="target_missing"))
        self.herdr.agents = []
        target.refresh()
        self.assertNotIn("refresh_error", target.observed)
        self.assertEqual(target.observed["input"], "submitted")


if __name__ == "__main__":
    unittest.main()
