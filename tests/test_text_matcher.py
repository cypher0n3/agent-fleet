"""Tests of the rg-style matcher.

Cites R-KEEP-003 (switches, smart case), R-OUT-008 (a bad pattern is an error record).
"""

import argparse
import unittest

from agent_fleet_lib import text_matcher as tm
from agent_fleet_lib.errors import FleetError

TEXT = "Alpha one\nbeta two\nalphabet three\nGamma\nfour"


class MatcherTests(unittest.TestCase):
    """Matching and lines."""

    def test_smart_case(self):
        self.assertTrue(tm.ignores_case(tm.Options(("alpha",))))
        self.assertFalse(tm.ignores_case(tm.Options(("Alpha",))))
        self.assertTrue(tm.ignores_case(tm.Options((r"\Walpha",))))
        self.assertFalse(tm.ignores_case(tm.Options((r"\Walpha", "X"), fixed=True)))
        self.assertTrue(tm.ignores_case(tm.Options(("Alpha",), case="ignore")))
        self.assertFalse(tm.ignores_case(tm.Options(("alpha",), case="sensitive")))
        found = tm.Matcher(tm.Options(("alpha",))).find(TEXT)
        self.assertEqual([m.first for m in found], [1, 3])
        found = tm.Matcher(tm.Options(("Alpha",))).find(TEXT)
        self.assertEqual([m.first for m in found], [1])

    def test_multiple_patterns_and_fixed(self):
        self.assertEqual([m.first for m in tm.Matcher(tm.Options(("beta", "four"))).find(TEXT)], [2, 5])
        self.assertEqual(tm.Matcher(tm.Options(("a.b",), fixed=True)).find("a.b\naxb"), [tm.Match(1, 1)])
        self.assertEqual(len(tm.Matcher(tm.Options(("a.b",))).find("a.b\naxb")), 2)

    def test_word_and_line(self):
        self.assertEqual([m.first for m in tm.Matcher(tm.Options(("alpha",), word=True)).find(TEXT)], [1])
        self.assertEqual([m.first for m in tm.Matcher(tm.Options(("beta two",), line=True)).find(TEXT)], [2])
        self.assertEqual(tm.Matcher(tm.Options(("beta",), line=True)).find(TEXT), [])

    def test_multiline(self):
        matcher = tm.Matcher(tm.Options((r"one\nbeta",), multiline=True))
        self.assertEqual(matcher.find(TEXT), [tm.Match(1, 2)])
        self.assertEqual(tm.Matcher(tm.Options((r"one\nbeta",))).find(TEXT), [])
        self.assertEqual(tm.Matcher(tm.Options(("",), multiline=True)).find("a")[0], tm.Match(1, 1))

    def test_invert_accepts(self):
        self.assertTrue(tm.Matcher(tm.Options(("beta",))).accepts(TEXT))
        self.assertFalse(tm.Matcher(tm.Options(("zzz",))).accepts(TEXT))
        self.assertTrue(tm.Matcher(tm.Options(("zzz",), invert=True)).accepts(TEXT))
        self.assertFalse(tm.Matcher(tm.Options(("beta",), invert=True)).accepts(TEXT))
        self.assertEqual(tm.Matcher(tm.Options(("beta",), invert=True)).lines(TEXT), [])

    def test_lines_with_context(self):
        lines = tm.Matcher(tm.Options(("beta",))).lines(TEXT, context=1)
        self.assertEqual([(row.number, row.matched) for row in lines], [(1, False), (2, True), (3, False)])
        edge = tm.Matcher(tm.Options(("four",))).lines(TEXT, context=2)
        self.assertEqual([row.number for row in edge], [3, 4, 5])
        self.assertEqual(tm.Matcher(tm.Options(("beta",))).lines(TEXT)[0].text, "beta two")

    def test_bad_patterns_are_errors(self):
        cases = [tm.Options(()), tm.Options(("(",)), tm.Options(("a",), case="loud")]
        for options in cases:
            with self.subTest(options=options), self.assertRaises(FleetError) as caught:
                tm.Matcher(options)
            self.assertEqual(caught.exception.code, "pattern_invalid")


class ArgumentTests(unittest.TestCase):
    """The shared switches."""

    def parse(self, *argv):
        """Parse switches the way a tool would."""
        parser = argparse.ArgumentParser()
        tm.add_arguments(parser)
        return parser.parse_args(argv)

    def test_switches_build_the_matcher(self):
        args = self.parse("-e", "Beta", "--regexp", "gamma", "-i", "-w", "-x", "-v", "-U", "-F")
        matcher = tm.from_args(args)
        self.assertEqual(matcher.options, tm.Options(("Beta", "gamma"), True, "ignore", True, True, True, True))

    def test_case_switches_and_extra_patterns(self):
        self.assertEqual(tm.from_args(self.parse("--search", "a", "-s")).options.case, "sensitive")
        self.assertEqual(tm.from_args(self.parse("-e", "a", "-S")).options.case, "smart")
        self.assertEqual(tm.from_args(self.parse("-e", "a"), extra=("first",)).options.patterns, ("first", "a"))
        self.assertIsNone(tm.from_args(self.parse()))
