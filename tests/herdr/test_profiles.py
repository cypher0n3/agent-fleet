"""Tests of the TUI profiles and of the captured screens that pin each one.

Cites R-SEND-017 (each profile is pinned by screens captured from the real harness; a profile with no fixture
fails here), R-SEND-003 and owner ruling OQ-15 (the frame rule is the harness's own shape, the box-drawing rule
is the fallback), R-SEND-007 (idle shapes are exact), R-SEND-010 (a profile names one steering method from the
closed list), R-SEND-002 (the trailing footer is matched by shape).
"""

import re
import unittest

from agent_fleet_lib.errors import FleetError
from herdr_lib import detect, profiles

from .support import FIXTURES, fixture

# fixture file -> the refusal reason the screen gives, or None when the input reads as empty.
PINNED = {
    "claude": {"claude_empty.ansi": None, "claude_suggestion.ansi": None, "claude_typed.ansi": "typed_text",
               "claude_typed_after_suggestion.ansi": "typed_text", "claude_live_empty.ansi": None,
               "claude_live_suggestion.ansi": None, "claude_live_typed.ansi": "typed_text"},
    "pi": {"pi_idle.txt": None, "pi_working.txt": None, "pi_retrying.txt": None, "pi_live_idle.txt": None,
           "pi_live_typed.txt": "typed_text"},
    "codex": {"codex_57cols_idle.txt": None, "codex_57cols_working.txt": None, "codex-goal-achieved.txt": None,
              "codex-goal-working.txt": None, "codex_quit.txt": "no_prompt_row",
              "codex_trust_dialog.txt": "no_prompt_row"},
    "cursor": {"cursor_steady_57cols.txt": None, "cursor_working_no_task_row_56cols.txt": None,
               "cursor_working_task_row_113cols.txt": None, "cursor_working_task_row_56cols.txt": None,
               "cursor_followups_queued_113cols.txt": None, "cursor_followups_steering_113cols.txt": None,
               "cursor_reflow_a.txt": "typed_text", "cursor_reflow_b.txt": "typed_text",
               "cursor_trust_dialog.txt": "no_prompt_row"},
    "grok": {"grok_idle.txt": None, "grok_launch_ready.txt": None, "grok_resume_ready.txt": None,
             "grok_welcome.txt": None, "grok_working.txt": None, "grok_named_idle.txt": None,
             "grok_named_done.txt": None, "grok_named_working.txt": None, "grok_effort_high_empty.txt": None,
             "grok_mode_plan_empty.txt": None, "grok_typed.txt": "typed_text", "grok_multiline.txt": "typed_text",
             "grok_named_typed.txt": "typed_text", "grok_effort_high_draft.txt": "typed_text",
             "grok_mode_plan_draft.txt": "typed_text", "grok_queued.txt": "unsafe_submit",
             "grok_dialog.txt": "no_input_frame", "grok_narrow_typed.txt": "no_input_frame",
             "grok_narrow_welcome.txt": "no_input_frame", "grok_narrow_working.txt": "no_input_frame"},
    "agy": {"agy_idle.txt": None, "agy_quit.txt": "no_input_frame"},
}


def screen_result(name: str, kind: str) -> str | None:
    """Return the refusal reason of a captured screen for a profile, or None when it reads as empty."""
    profile = profiles.load_profiles()[kind]
    lines = detect.screen_lines(fixture(name), profile.faint_is_suggestion)
    try:
        detect.classify(lines, profile)
    except FleetError as error:
        return error.code
    return None


class PinnedScreenTests(unittest.TestCase):
    """R-SEND-017: every profile with a harness to capture is pinned by captured screens."""

    def test_each_captured_screen_gives_its_pinned_result(self):
        for kind, screens in PINNED.items():
            for name, expected in screens.items():
                with self.subTest(kind=kind, screen=name):
                    self.assertEqual(screen_result(name, kind), expected)

    def test_every_fixture_file_is_pinned_and_every_pin_has_a_file(self):
        pinned = {name for screens in PINNED.values() for name in screens}
        self.assertEqual({path.name for path in FIXTURES.iterdir()}, pinned)

    def test_every_profile_but_xorc_has_a_pinned_idle_screen(self):
        # xorc and agy are not installed on the capture host: agy has a hand-made frame, xorc has none (reported).
        pinned_kinds = {kind for kind, screens in PINNED.items() if None in screens.values()}
        self.assertEqual(set(profiles.load_profiles()) - pinned_kinds, {"xorc"})

    def test_a_frame_profile_has_a_real_capture_of_its_own_rule(self):
        for kind in ("claude", "pi", "grok"):
            profile = profiles.load_profiles()[kind]
            names = [name for name, expected in PINNED[kind].items() if expected is None]
            for name in names:
                lines = detect.screen_lines(fixture(name), profile.faint_is_suggestion)
                self.assertGreaterEqual(sum(bool(profile.rule.match(line)) for line in lines), 2, name)


class FrameShapeTests(unittest.TestCase):
    """R-SEND-003 and OQ-15: rules match by shape, with tolerance for minor version tweaks."""

    def test_the_fallback_matches_a_plain_rule_and_a_labelled_one(self):
        rule = profiles.FALLBACK_FRAME.pattern
        self.assertTrue(rule.match("─" * 30))
        self.assertTrue(rule.match("─" * 25 + " Label ─"))
        self.assertTrue(rule.match("━" * 30))

    def test_the_fallback_refuses_a_short_run_and_other_text(self):
        rule = profiles.FALLBACK_FRAME.pattern
        self.assertFalse(rule.match("─" * 10))
        self.assertFalse(rule.match("not a rule " + "─" * 30))
        self.assertFalse(rule.match("─" * 30 + " trailing text"))

    def test_a_label_and_padding_change_still_match(self):
        rule = profiles.load_profiles()["claude"].rule
        for label in ("", " Worker ", " A much longer label here ", "   "):
            self.assertTrue(rule.match("─" * 40 + label + "─"), label)

    def test_a_grok_rule_needs_corners_and_a_run(self):
        rule = profiles.load_profiles()["grok"].rule
        self.assertTrue(rule.match("  ╭" + "─" * 40 + "╮"))
        self.assertTrue(rule.match("    ╰" + "─" * 30 + " Grok (high) ─╯"))
        self.assertFalse(rule.match("     ╭" + "─" * 40 + "╮"))
        self.assertFalse(rule.match("  ╭── Name ─╮"))
        self.assertFalse(rule.match("  ❯ ╭" + "─" * 40 + "╮"))

    def test_a_profile_without_a_frame_uses_the_fallback(self):
        codex = profiles.load_profiles()["codex"]
        self.assertIsNone(codex.frame)
        self.assertEqual(codex.rule.pattern, profiles.FALLBACK_FRAME.pattern.pattern)


class BuildTests(unittest.TestCase):
    """The checks `build` makes on a profile."""

    BASE = {"steer": "enter", "idle": ["^$"]}

    def test_a_good_profile_builds(self):
        built = profiles.build("demo", {**self.BASE, "reflow_tail": "x", "multi_line": True, "unsafe_submit": ["q"],
                                        "footer": {"model": "m", "wrap": "w", "status": "s", "shortcuts": "k"}})
        self.assertEqual((built.name, built.multi_line, built.reflow_tail), ("demo", True, "x"))

    def test_each_defect_is_refused_with_the_profile_named(self):
        frame = {"rule_chars": "-", "left": "-", "right": "-", "min_run": 5, "indent": 0}
        bad = [{**self.BASE, "steer": "bogus"}, {"steer": "enter"}, {**self.BASE, "footer": {"model": "m"}},
               {**self.BASE, "footer": {"model": "m", "wrap": "w", "extra": "e"}},
               {**self.BASE, "prompt_regex": "p", "frame": frame},
               {**self.BASE, "frame": {**frame, "min_run": 0}}, {**self.BASE, "frame": {**frame, "left": ""}}]
        for raw in bad:
            with self.subTest(raw=raw), self.assertRaisesRegex(ValueError, "demo"):
                profiles.build("demo", raw)

    def test_the_profiles_file_loads_and_each_regex_compiles(self):
        loaded = profiles.load_profiles()
        self.assertEqual(set(loaded), {"claude", "codex", "cursor", "agy", "pi", "xorc", "grok"})
        for profile in loaded.values():
            self.assertTrue(all(isinstance(item, re.Pattern) for item in profile.idle))

    def test_profile_for_prefers_the_override_then_the_kind(self):
        self.assertEqual(profiles.profile_for("claude", None).name, "claude")
        self.assertEqual(profiles.profile_for("claude", "pi").name, "pi")
        self.assertIsNone(profiles.profile_for("unknown", None))
        self.assertIsNone(profiles.profile_for(None, None))

    def test_every_steer_method_is_in_the_closed_list(self):
        for profile in profiles.load_profiles().values():
            self.assertIn(profile.steer, ("enter", "enter_then_enter", "setting", "none_verified"))


if __name__ == "__main__":
    unittest.main()
