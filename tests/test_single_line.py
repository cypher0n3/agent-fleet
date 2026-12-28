"""`one_line`, the renderer of text from herdr, a pane, or the board (docs/specs/cli-tolerance.md#single-line-text)."""

import unittest

from agent_fleet_lib.single_line import one_line


class OneLineTests(unittest.TestCase):
    """Each control character and run of white space becomes one space."""

    def test_control_characters_and_runs_of_breaks_spaces_and_tabs_become_single_spaces(self):
        self.assertEqual(one_line("a\x1b[0m\r\n\tb  \u200bc"), "a [0m b c")

    def test_the_ends_are_trimmed_and_other_values_are_text(self):
        self.assertEqual(one_line("\n  x \n"), "x")
        self.assertEqual(one_line(12), "12")
        self.assertEqual(one_line(""), "")
