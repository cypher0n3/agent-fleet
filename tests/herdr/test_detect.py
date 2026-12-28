"""Tests of reading a screen: escapes, faint text, widths, the input region, and the empty-box decision.

Cites R-SEND-001 (a send waits for an input box read as empty), R-SEND-002 (chrome is matched by shape), R-SEND-003
and OQ-15 (the frame rule is the profile's own), R-SEND-004 (the top rule is at most 5 columns narrower than the
bottom one and never wider), R-SEND-005 (an empty framed box is exactly one line), R-SEND-006 (a rule pasted at the
first column within 5 columns of the pane width passes as a top rule: a known gap, pinned here so a change shows),
R-SEND-007 (idle shapes match exactly), R-SEND-008 (an unknown line below an empty prompt row is refused as
unrecognized chrome), R-SEND-013 (queued input refuses).
"""

import unittest

from agent_fleet_lib.errors import FleetError
from herdr_lib import detect, profiles

RULE = "─" * 40
PROFILES = profiles.load_profiles()


def refusal(lines: list[str], kind: str) -> str | None:
    """Return the refusal reason of a screen, or None when it reads as empty."""
    try:
        detect.classify(lines, PROFILES[kind])
    except FleetError as error:
        return error.code
    return None


class EscapeTests(unittest.TestCase):
    """screen_lines removes escapes, and faint text when the harness draws suggestions in it."""

    def test_plain_text_passes_through(self):
        self.assertEqual(detect.screen_lines("a\nb\n", False), ["a", "b"])

    def test_color_and_osc_and_other_escapes_are_removed(self):
        text = "\x1b[31mred\x1b[0m \x1b]0;title\x07x \x1b[2Ky z \x1b]8;;http://a\x1b\\link"
        self.assertEqual(detect.screen_lines(text, False), ["red x y z link"])

    def test_faint_text_is_dropped_when_asked_and_kept_otherwise(self):
        text = "a \x1b[2mfaint\x1b[22m b\n\x1b[2mwhole line\x1b[0m\nplain"
        self.assertEqual(detect.screen_lines(text, True), ["a  b", "", "plain"])
        self.assertEqual(detect.screen_lines(text, False), ["a faint b", "whole line", "plain"])

    def test_extended_colors_do_not_read_as_faint(self):
        for color in ("38;5;2", "38;2;1;2;3", "48;5;2", "38:2:1:2:3"):
            text = f"\x1b[{color}mtext\x1b[0m"
            self.assertEqual(detect.screen_lines(text, True), ["text"], color)

    def test_a_two_in_a_color_argument_is_not_faint(self):
        self.assertEqual(detect.screen_lines("\x1b[38;5;2;1mtext", True), ["text"])
        self.assertEqual(detect.screen_lines("\x1b[2;38;5;2mtext", True), [""])

    def test_a_bare_reset_ends_faint(self):
        self.assertEqual(detect.screen_lines("\x1b[2mgone\x1b[mshown", True), ["shown"])

    def test_width_counts_wide_characters_twice_and_ignores_trailing_spaces(self):
        self.assertEqual(detect.display_width("abc   "), 3)
        self.assertEqual(detect.display_width("日本"), 4)


class RegionTests(unittest.TestCase):
    """region_bounds and input_region."""

    def test_a_framed_region_is_between_the_last_two_rules(self):
        lines = ["old", RULE, "x", RULE, "❯ ", RULE, "footer"]
        self.assertEqual(detect.region_bounds(lines, PROFILES["claude"]), (4, 5))
        self.assertEqual(detect.input_region(lines, PROFILES["claude"]), ["❯ "])

    def test_a_top_rule_a_little_narrower_is_a_frame_and_a_wider_one_is_not(self):
        narrow = ["─" * 37, "❯ ", RULE]
        self.assertEqual(detect.region_bounds(narrow, PROFILES["claude"]), (1, 2))
        for top in ("─" * 34, "─" * 41):
            with self.subTest(top=len(top)), self.assertRaises(FleetError) as caught:
                detect.region_bounds([top, "❯ ", RULE], PROFILES["claude"])
            self.assertEqual(caught.exception.code, "no_input_frame")

    def test_no_frame_when_there_are_fewer_than_two_rules_or_no_line_between(self):
        for lines in ([RULE, "❯ "], ["❯ "], [RULE, RULE]):
            with self.subTest(lines=lines), self.assertRaises(FleetError) as caught:
                detect.region_bounds(lines, PROFILES["claude"])
            self.assertEqual(caught.exception.code, "no_input_frame")

    def test_a_prompt_row_profile_starts_at_the_last_prompt_row(self):
        lines = ["› old", "text", "› ", "", "footer"]
        self.assertEqual(detect.region_bounds(lines, PROFILES["codex"]), (2, 5))

    def test_no_prompt_row_is_refused(self):
        with self.assertRaises(FleetError) as caught:
            detect.region_bounds(["no prompt here"], PROFILES["codex"])
        self.assertEqual(caught.exception.code, "no_prompt_row")


class PastedRuleTests(unittest.TestCase):
    """R-SEND-006: the known gap, pinned so a change to it is deliberate."""

    def test_a_rule_pasted_in_the_input_box_is_two_lines_and_refuses(self):
        lines = [RULE, "❯ " + "x", RULE]
        self.assertEqual(refusal(lines, "claude"), "typed_text")

    def test_a_rule_pasted_at_the_first_column_passes_as_the_top_rule_gap(self):
        # A draft of a rule the width of the pane, typed as the first line of the box, reads as the top rule, so the
        # lines below it are taken as the box. The gap is documented in references/safe-send.md.
        draft = ["─" * 40, "❯ ", RULE]
        self.assertIsNone(refusal(draft, "claude"))


class ClassifyTests(unittest.TestCase):
    """The decision on one screen."""

    def test_an_empty_framed_box_and_a_blank_one_read_as_empty(self):
        self.assertIsNone(refusal([RULE, "❯", RULE], "claude"))
        self.assertIsNone(refusal([RULE, "", RULE], "pi"))

    def test_text_or_a_second_line_in_a_framed_box_is_typed_text(self):
        self.assertEqual(refusal([RULE, "❯ hello", RULE], "claude"), "typed_text")
        self.assertEqual(refusal([RULE, "❯", "", RULE], "claude"), "typed_text")

    def test_queued_input_refuses_before_anything_else(self):
        lines = ["▾ Queued 2", "  ╭" + "─" * 40 + "╮", "  │ ❯", "  ╰" + "─" * 40 + "╯"]
        self.assertEqual(refusal(lines, "grok"), "unsafe_submit")
        self.assertEqual(refusal(["Enter:send now │ other"], "grok"), "unsafe_submit")

    def test_an_empty_prompt_row_with_no_extra_lines_is_empty(self):
        self.assertIsNone(refusal(["› Ask Codex to do anything"], "codex"))
        self.assertIsNone(refusal(["→ Add a follow-up   ctrl+c to stop"], "cursor"))

    def test_an_unknown_line_after_an_empty_prompt_row_is_unrecognized_chrome(self):
        self.assertEqual(refusal(["›", "", "  something the profile does not know"], "codex"),
                         "unrecognized_chrome")

    def test_an_unknown_line_directly_below_an_empty_prompt_row_is_a_typed_continuation(self):
        self.assertEqual(refusal(["›", "  typed continuation"], "codex"), "typed_text")

    def test_typed_text_on_the_prompt_row_is_typed_text(self):
        self.assertEqual(refusal(["› run the tests"], "codex"), "typed_text")


CODEX_FOOTER = ["  GPT-6 medium · Context 3% used · weekly 87%", "  left", "  ← for agents    ? for shortcuts"]


class FooterTests(unittest.TestCase):
    """R-SEND-002: a footer counts only as the trailing block, each piece anchored to one fixed word."""

    def region(self, *tail: str) -> list[str]:
        """Return a codex region with the given trailing lines."""
        return ["›", *tail]

    def unknown(self, region: list[str], kind: str = "codex") -> list[str]:
        """Return the unknown lines of a region."""
        return detect.unknown_lines(region, PROFILES[kind])

    def test_the_full_trailing_block_is_chrome(self):
        self.assertEqual(self.unknown(self.region("", *CODEX_FOOTER)), [])

    def test_the_wrapped_line_may_be_missing_and_so_may_the_shortcuts(self):
        self.assertEqual(self.unknown(self.region("", CODEX_FOOTER[0])), [])
        self.assertEqual(self.unknown(self.region("", CODEX_FOOTER[0], CODEX_FOOTER[2])), [])
        self.assertEqual(self.unknown(self.region("", *CODEX_FOOTER, "", "")), [])

    def test_a_footer_shape_without_the_blank_line_before_it_is_unknown(self):
        self.assertEqual(self.unknown(self.region(*CODEX_FOOTER[:1])), [CODEX_FOOTER[0]])

    def test_a_footer_shape_that_is_not_trailing_is_unknown(self):
        region = self.region("", CODEX_FOOTER[0], "  and then more")
        self.assertEqual(self.unknown(region), [CODEX_FOOTER[0], "  and then more"])

    def test_a_region_that_is_only_the_prompt_row_has_no_footer(self):
        self.assertEqual(self.unknown(["›"]), [])
        self.assertEqual(self.unknown(["›", "", ""]), [])

    def test_a_model_line_too_close_to_the_prompt_row_is_unknown(self):
        self.assertEqual(self.unknown(["›", CODEX_FOOTER[0]]), [CODEX_FOOTER[0]])

    def test_a_profile_without_a_footer_keeps_every_unknown_line(self):
        self.assertEqual(self.unknown(["›", "x"], "xorc"), ["›", "x"])

    def test_the_cursor_status_line_is_part_of_the_footer(self):
        footer = ["", "  1 task", "  [work] {Auto} | models 17%", "  used"]
        self.assertEqual(self.unknown(["→ Add a follow-up", *footer], "cursor"), [])

    def test_a_status_line_alone_without_a_model_line_is_unknown(self):
        self.assertEqual(self.unknown(["→", "", "  1 task"], "cursor"), ["  1 task"])


class ReflowTests(unittest.TestCase):
    """is_reflow_tail tells a split follow-up hint from typed text."""

    def test_the_hint_split_over_two_rows_is_a_reflow_tail(self):
        cursor = PROFILES["cursor"]
        self.assertTrue(detect.is_reflow_tail(["  ctrl+c to st", "op"], cursor))

    def test_one_row_a_wrong_split_and_a_profile_without_a_tail_are_not(self):
        cursor = PROFILES["cursor"]
        self.assertFalse(detect.is_reflow_tail(["  ctrl+c to stop"], cursor))
        self.assertFalse(detect.is_reflow_tail(["ctrl+c to st", "opx"], cursor))
        self.assertFalse(detect.is_reflow_tail(["ctrl+c to st", ""], cursor))
        self.assertFalse(detect.is_reflow_tail(["ctrl", "c"], PROFILES["codex"]))


if __name__ == "__main__":
    unittest.main()
