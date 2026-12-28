"""Tests of the flow-collection reader behind the YAML subset.

Cites yaml-lite.md (Flow Collection Repair).
"""

import unittest

from agent_fleet_lib import yaml_flow as flow


def parse(text):
    """Return the parsed flow collection using plain containers."""
    return flow.parse_flow(text, dict, list)


class FlowTests(unittest.TestCase):
    """Reading and bounding one-line flow collections."""

    def test_parse(self):
        self.assertEqual(parse("[1, 'a''b', \"c\\td\", {k: [x]}, ]"), [1, "a'b", "c\td", {"k": ["x"]}])
        self.assertEqual(parse("{ 'a': 1, b: , c: {} }"), {"a": 1, "b": None, "c": {}})

    def test_refusals(self):
        for text, fragment in (
            ("x", "not a flow"),
            ("[1] x", "text after"),
            ("['a': 1]", "pair inside"),
            ("['a' 'b']", "expected"),
            ("[1,", "empty entry"),
            ("[\"\\q\"]", "escape"),
            ("{'a'}", "key: value"),
            ("['abc]", "unterminated"),
        ):
            with self.subTest(text=text), self.assertRaises(flow.FlowError) as caught:
                parse(text)
            self.assertIn(fragment, str(caught.exception))

    def test_ends(self):
        self.assertEqual(flow.flow_end("[1, ']' ] # c"), 9)
        self.assertEqual(flow.flow_end("{a: ['x', {b: \"}\"}]}x"), 20)
        self.assertEqual(flow.flow_end("['it''s']"), 9)
        self.assertEqual(flow.flow_end("[\"a\\\"b\"]"), 8)
        for text in ("[1, 2", "['x"):
            with self.subTest(text=text), self.assertRaises(flow.FlowError):
                flow.flow_end(text)

    def test_quote_end(self):
        self.assertEqual(flow.flow_quote_end("'a''b' x"), 6)
        self.assertEqual(flow.flow_quote_end('"a\\"b" x'), 6)
