"""Tests of the YAML subset reader and writer.

Cites R-OUT-001 (one document that standard parsers read), R-FMT-014 (instants stay strings), R-FMT-022,
R-IMPL-001.
"""

import random
import unittest

from agent_fleet_lib import yaml_subset as yaml


class ReadTests(unittest.TestCase):
    """Reading hand-written text."""

    def test_nested_document(self):
        text = """---
# a comment
name: demo   # trailing comment
count: 3
ratio: 1.5
flag: true
nothing: null
tilde: ~
empty_list: []
empty_map: {}
single: 'it''s'
double: "tab\\there \\u00e9 \\x41 \\" \\\\ \\/ \\0 \\r \\n"
list:
  - a
  - b: 1
    c:
      - x
  -
    - nested
  - key: |
      line one

      line three
    other: |-
      no newline
same_indent_list:
- one
- two
text: "quoted: with colon"   # c
url: http://x/y
'single key': 1
"double key": 2
"""
        data = yaml.loads(text)
        self.assertEqual(data["name"], "demo")
        self.assertEqual((data["count"], data["ratio"], data["flag"]), (3, 1.5, True))
        self.assertEqual((data["nothing"], data["tilde"]), (None, None))
        self.assertEqual((data["empty_list"], data["empty_map"]), ([], {}))
        self.assertEqual(data["single"], "it's")
        self.assertEqual(data["double"], "tab\there \u00e9 A \" \\ / \0 \r \n")
        self.assertEqual(data["list"][0], "a")
        self.assertEqual(data["list"][1], {"b": 1, "c": ["x"]})
        self.assertEqual(data["list"][2], ["nested"])
        self.assertEqual(data["list"][3], {"key": "line one\n\nline three\n", "other": "no newline"})
        self.assertEqual(data["same_indent_list"], ["one", "two"])
        self.assertEqual(data["text"], "quoted: with colon")
        self.assertEqual(data["url"], "http://x/y")
        self.assertEqual((data["single key"], data["double key"]), (1, 2))

    def test_empty_and_bom_and_scalar_documents(self):
        self.assertIsNone(yaml.loads(""))
        self.assertIsNone(yaml.loads("# only a comment\n"))
        self.assertEqual(yaml.loads("\ufeffa: 1\r\nb: 2\r\n"), {"a": 1, "b": 2})
        self.assertEqual(yaml.loads("hello\n"), "hello")
        self.assertEqual(yaml.loads("key:\n"), {"key": None})
        self.assertEqual(yaml.loads("key:\nnext: 1\n"), {"key": None, "next": 1})
        self.assertEqual(yaml.loads("- # c\n  a: 1\n"), [{"a": 1}])
        self.assertEqual(yaml.loads("007: x\n"), {"007": "x"})
        self.assertEqual(yaml.loads("v: 007\n"), {"v": "007"})

    def test_literal_block_edges(self):
        self.assertEqual(yaml.loads("a: |\n  x\n\nb: 1\n"), {"a": "x\n", "b": 1})
        self.assertEqual(yaml.loads("a:\n  b: |\n    x\n  c: 1\n"), {"a": {"b": "x\n", "c": 1}})
        self.assertEqual(yaml.loads("a: |\n\n  x\n"), {"a": "x\n"})
        self.assertEqual(yaml.loads("- |\n  x\n  y\n- z\n"), ["x\ny\n", "z"])

    def test_errors_name_the_line(self):
        bad = {
            "a: 1\na: 2\n": "duplicate key",
            "a: 1\n\tb: 2\n": "tabs",
            "a: &x 1\n": "not supported",
            "a: [1, 2]\n": "not supported",
            "a: >\n  x\n": "block scalars",
            "a: |\n": "empty block",
            "a: |\nb: 1\n": "empty block",
            "a: 'open\n": "unterminated",
            "a: \"x\" y\n": "after a quoted",
            "a: \"\\q\"\n": "escape",
            "a: \"\\u12\"\n": "escape",
            "a:\n  b: 1\n c: 2\n": "unexpected content",
            "- a\nb: 1\n": "unexpected content",
            "a: 1\n- b\n": "unexpected content",
            "a: 1\n- b\nc\n": "unexpected content",
        }
        for text, fragment in bad.items():
            with self.subTest(text=text), self.assertRaises(yaml.YamlError) as caught:
                yaml.loads(text)
            self.assertIn(fragment, str(caught.exception))
            self.assertGreaterEqual(caught.exception.line, 1)

    def test_a_mapping_where_an_entry_is_expected(self):
        with self.assertRaises(yaml.YamlError):
            yaml.loads("a: 1\n  - b\n")
        with self.assertRaises(yaml.YamlError):
            yaml.loads("a:\n  b: 1\n  [x\n")


class WriteTests(unittest.TestCase):
    """Writing documents."""

    def test_layout(self):
        data = {"a": 1, "b": [{"x": "hi: there", "y": [1, {"z": None}]}, "s", [1, [2]], {}], "m": "multi\nline\n",
                "n": "no\ntrailing", "e": "", "t": True, "f": 1.5, "i": "2026-12-27T10:00:00-05:00", "yes": "yes",
                "k": {}, "l": []}
        text = yaml.dumps(data)
        self.assertEqual(text.splitlines()[0], "a: 1")
        self.assertIn('  - x: "hi: there"', text)
        self.assertIn("m: |\n  multi\n  line\n", text)
        self.assertIn('"n": |-\n  no\n  trailing\n', text)
        self.assertIn('i: "2026-12-27T10:00:00-05:00"', text)
        self.assertIn('"yes": "yes"', text)
        self.assertEqual(yaml.loads(text), data)

    def test_literal_inside_a_list_item_and_blank_lines(self):
        data = {"a": [{"k": "x\n\ny\n"}, "p\nq\n"]}
        self.assertEqual(yaml.loads(yaml.dumps(data)), data)

    def test_refusals(self):
        for bad in ("text", 3, None):
            with self.subTest(bad=bad), self.assertRaises(yaml.YamlError):
                yaml.dumps(bad)
        for bad in ({1: "x"}, {"a": float("nan")}, {"a": float("inf")}, {"a": object()}):
            with self.subTest(bad=bad), self.assertRaises(yaml.YamlError):
                yaml.dumps(bad)
        self.assertEqual(yaml.dumps(("a", "b")), "- a\n- b\n")

    def test_strings_that_need_quotes_round_trip(self):
        for text in ("", " lead", "trail ", "- x", "a: b", "a #b", "ends:", "yes", "NULL", "~", "12", "1.5e3", "0x1F",
                     "2026-12-27", "tab\there", "line\nbreak\n\n", "\nlead", " x\ny\n", "a\n \nb", ".5", "@x",
                     "quote\"s", "it's", "\x01", "back\\slash", "é"):
            with self.subTest(text=text):
                self.assertEqual(yaml.loads(yaml.dumps({"k": text, text: 1})), {"k": text, text: 1})

    def test_random_round_trip(self):
        rng = random.Random(7)
        alphabet = list("ab :#-'\"\n\t\\x1.[]{}!&*|>%@`~,?\u00e9") + ["yes", "null", "12", "1.5", "true", "- ", "a: b"]

        def string():
            return "".join(rng.choice(alphabet) for _ in range(rng.randint(0, 8)))

        def value(depth=0):
            roll = rng.random()
            if depth > 2 or roll < 0.5:
                return rng.choice([string(), string(), rng.randint(-5, 99), None, True, rng.random()])
            if roll < 0.75:
                return [value(depth + 1) for _ in range(rng.randint(0, 3))]
            return {string(): value(depth + 1) for _ in range(rng.randint(0, 3))}

        for _ in range(3000):
            document = {"k": value(), "l": [value(), value()]}
            self.assertEqual(yaml.loads(yaml.dumps(document)), document)
