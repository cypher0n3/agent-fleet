"""Tests of the hung-captain notification: its format, its excerpt, and the masking of secrets.

Cites docs/specs/fleet-notifications.md#notifications-carry-detail.
"""

import time
import unittest

from .support import load

hung_notice = load("hung_notice")
HUNG = hung_notice.Hung("alpha", "alpha-captain", 20, "hung-1", "the decision log")


class MaskTests(unittest.TestCase):
    """What looks like a secret."""

    def test_each_form_is_masked(self):
        cases = ["key sk-abc123def", "ghp_abcDEF123", "gho_abc123", "github_pat_ab12_cd", "glpat-ab12-cd", "xoxb-12-ab",
                 "xoxa-1", "xoxp-1", "AKIAABCDEFGHIJKLMNOP", "Authorization: Bearer abc.def", "a" * 32,
                 "0123456789abcdef0123456789abcdef"]
        for text in cases:
            with self.subTest(text=text):
                self.assertIn("***", hung_notice.mask(text))
                self.assertNotIn(text.split()[-1], hung_notice.mask(text))

    def test_a_named_value_keeps_its_name_and_a_key_block_is_masked_whole(self):
        self.assertEqual(hung_notice.mask("API_TOKEN=abc123 and password: hunter2 x"),
                         "API_TOKEN=*** and password: *** x")
        block = "-----BEGIN RSA PRIVATE KEY-----\nabc\n-----END RSA PRIVATE KEY-----"
        self.assertEqual(hung_notice.mask(f"a {block} b"), "a *** b")
        self.assertEqual(hung_notice.mask("-----BEGIN PRIVATE KEY-----\nabc"), "***")

    def test_plain_text_is_unchanged(self):
        self.assertEqual(hung_notice.mask("running tests, 12 passed"), "running tests, 12 passed")


class ExcerptTests(unittest.TestCase):
    """The last two useful lines."""

    def test_the_last_two_lines_that_say_something_are_joined(self):
        text = "old\nbuilding\n\n────────\n> \n❯\nrunning tests\n"
        self.assertEqual(hung_notice.excerpt(text), "building / running tests")

    def test_nothing_useful_is_none(self):
        self.assertIsNone(hung_notice.excerpt("\n  \n────\n>\n"))

    def test_a_long_excerpt_is_cut_with_an_ellipsis_and_secrets_are_masked(self):
        found = hung_notice.excerpt("word " * 40)
        self.assertEqual((len(found), found[-1]), (120, "…"))
        self.assertEqual(hung_notice.excerpt("TOKEN=abcdef"), "TOKEN=***")


class FormatTests(unittest.TestCase):
    """The title and the body."""

    def test_the_title_and_body_follow_the_format(self):
        title, body = hung_notice.hung_captain(HUNG, lambda: "building\nrunning tests\n")
        self.assertEqual(title, "alpha: captain not responding")
        self.assertEqual(body, 'alpha-captain has not responded for 20 min; last output "building / running tests". '
                               "Check its pane, or run agent relaunch alpha-captain. Card hung-1 in the decision log")

    def test_the_excerpt_is_left_out_when_off_unreadable_empty_or_slow(self):
        plain = ("alpha-captain has not responded for 20 min. Check its pane, or run agent relaunch alpha-captain. "
                 "Card hung-1 in the decision log")
        self.assertEqual(hung_notice.hung_captain(HUNG, lambda: "x\n", False)[1], plain)
        self.assertEqual(hung_notice.hung_captain(HUNG, None)[1], plain)
        self.assertEqual(hung_notice.hung_captain(HUNG, lambda: "\n")[1], plain)

        def broken():
            raise OSError("no herdr")

        self.assertEqual(hung_notice.hung_captain(HUNG, broken)[1], plain)

    def test_a_slow_read_is_not_waited_for(self):
        started = time.monotonic()
        self.assertIsNone(hung_notice.bounded_read(lambda: time.sleep(0.5) or "late", 0.05))
        self.assertLess(time.monotonic() - started, 0.4)

    def test_the_card_path_is_always_whole_and_the_excerpt_gives_way(self):
        path = "/very/long/" + "p" * 200
        hung = hung_notice.Hung("alpha", "alpha-captain", 20, "hung-1", path)
        body = hung_notice.hung_captain(hung, lambda: "word " * 70)[1]
        self.assertLessEqual(len(body), 400)
        self.assertTrue(body.endswith(path))
        crowded = hung_notice.Hung("alpha", "alpha-captain", 20, "hung-1", "p" * 230)
        body = hung_notice.hung_captain(crowded, lambda: "word " * 70)[1]
        self.assertLessEqual(len(body), 400)
        self.assertIn("…", body)
        tight = hung_notice.Hung("alpha", "alpha-captain", 20, "hung-1", "p" * 275)
        self.assertNotIn("last output", hung_notice.hung_captain(tight, lambda: "word")[1])
