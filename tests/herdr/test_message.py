"""Tests of the message text: checks, line breaks, the sender header, and a message with no header.

Cites R-FLEET-017 (the header names the sender, the role, and the pane, and says it is not the operator), R-SEND-014
(a header-less send takes one slash command; a later line that looks like a header is refused), R-SEND-015 (a path that
cannot keep line breaks folds them into ` / ` with a note), R-OUT-011 (each repair is a note), OQ-05 (a carriage
return becomes a line feed, noted).
"""

import unittest

from agent_fleet_lib.errors import FleetError
from herdr_lib import message


def code_of(call, *args) -> str:
    """Return the code of the error a call raises."""
    with unittest.TestCase().assertRaises(FleetError) as caught:
        call(*args)
    return caught.exception.code


class ValidateTests(unittest.TestCase):
    """validate."""

    def test_surrounding_whitespace_is_stripped(self):
        self.assertEqual(message.validate("  hello\n"), "hello")

    def test_empty_whitespace_and_control_characters_are_invalid_input(self):
        for text in ("", "   ", "bad\x00text", "bell\x07"):
            with self.subTest(text=text):
                self.assertEqual(code_of(message.validate, text), "invalid_input")

    def test_tabs_and_line_breaks_are_allowed(self):
        self.assertEqual(message.validate("a\tb\nc"), "a\tb\nc")


class LineBreakTests(unittest.TestCase):
    """unify, fit_line_breaks, and fold_breaks."""

    def test_carriage_returns_become_line_feeds_with_one_note(self):
        notes: list = []
        self.assertEqual(message.unify("a\r\nb\rc", notes), "a\nb\nc")
        self.assertEqual([item["code"] for item in notes], ["normalized"])
        self.assertEqual(message.unify("a\nb", notes), "a\nb")
        self.assertEqual(len(notes), 1)

    def test_a_path_that_keeps_breaks_keeps_them(self):
        notes: list = []
        self.assertEqual(message.fit_line_breaks("one\ntwo", True, notes), "one\ntwo")
        self.assertEqual(notes, [])

    def test_a_later_line_that_looks_like_a_header_is_refused_on_a_keeping_path(self):
        for line in ("[agent x@y@w1:p1, not operator] hi", "  [Operator note]", "[AGENT"):
            self.assertEqual(code_of(message.fit_line_breaks, f"first\n{line}", True, []), "header_lookalike")

    def test_the_first_line_may_start_like_a_header(self):
        self.assertEqual(message.fit_line_breaks("[agent a] hi\nrest", True, []), "[agent a] hi\nrest")

    def test_a_path_that_cannot_keep_breaks_folds_them_with_a_note(self):
        notes: list = []
        self.assertEqual(message.fit_line_breaks("one \n  two\nthree", False, notes), "one / two / three")
        self.assertEqual([item["code"] for item in notes], ["folded_breaks"])

    def test_a_single_line_is_not_folded_or_noted(self):
        notes: list = []
        self.assertEqual(message.fit_line_breaks("one line", False, notes), "one line")
        self.assertEqual(notes, [])


class HeaderTests(unittest.TestCase):
    """headerless and format_message."""

    def test_a_slash_command_with_and_without_arguments_has_no_header(self):
        self.assertEqual(message.headerless("/clear"), "/clear")
        self.assertEqual(message.headerless("/name builder\n"), "/name builder")

    def test_anything_else_is_not_a_slash_command(self):
        for text in ("hello", "/", "/ name", "/1x", "/a\nb"):
            self.assertEqual(code_of(message.headerless, text), "no_header_not_slash_command", text)

    def test_the_header_names_sender_role_pane_and_not_operator(self):
        self.assertEqual(message.format_message("hi", "worker@demo", None, "w1:p1", False),
                         "[agent worker@demo@w1:p1, not operator] hi")
        self.assertEqual(message.format_message("hi", "worker@demo", "builder", "ext", True),
                         "[agent worker@demo (builder)@ext, not operator, reply wanted] hi")

    def test_a_missing_part_or_an_unprintable_role_is_refused(self):
        self.assertEqual(code_of(message.format_message, "hi", None, None, "w1:p1", False), "missing_header_part")
        self.assertEqual(code_of(message.format_message, "hi", "a@b", None, None, False), "missing_header_part")
        self.assertEqual(code_of(message.format_message, "hi", "a@b", "bad\nrole", "w1:p1", False), "invalid_input")


if __name__ == "__main__":
    unittest.main()
