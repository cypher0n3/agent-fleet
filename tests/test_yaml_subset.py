"""Tests of the round-trip YAML subset reader and writer.

Cites yaml-lite.md (YAML Subset, Round-Trip Contract, Canonical Scalars, Flow Collection Repair), R-OUT-001 (one
document that standard parsers read), R-FMT-014 (instants stay strings), R-IMPL-001, and the review findings on
byte-for-byte round trips, CRLF, folded and `|+` blocks, YAML 1.2 scalars, plain non-string keys, escapes, and
exponent floats.
"""

import math
import random
import unittest

from agent_fleet_lib import yaml_scalars as scalars
from agent_fleet_lib import yaml_subset as yaml

try:
    import yaml as pyyaml
except ImportError:  # the cross-check is optional; the gate does not install PyYAML
    pyyaml = None

DOCUMENT = """---
# a header comment

name: demo   # trailing comment
count: 3
key : spaced
"quoted": 'single'   #   odd gap
list:
  - a   # first
  # before b
  - "b"
  - c: 1
    # inside the map
    d:
      - x
  -   wide: 2
  -
    k: v
  - # note
    e: 1
same_indent:
- one
- two
four:
    deep:
        deeper: 1
empty_list: []
empty_map: {}
nothing:
nothing_comment: # why
text: |
    kept@@
      indented
    end

folded: >-
  one
  two

  three
keep: |+
  x

after: 1


# footer comment
""".replace("@@", "   ")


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
double: "tab\\there \\u00e9 \\x41 \\" \\\\ \\/ \\0 \\r \\n \\e \\N \\_ \\L \\P \\a \\b \\v \\f \\U0001F600 \\  \\\t."
list:
  - a
  - b: 1
    c:
      - x
  -
    k: v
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
        self.assertEqual(data["double"], "tab\there \u00e9 A \" \\ / \0 \r \n \x1b \x85 \xa0 \u2028 \u2029 \a \b \v "
                                         "\f \U0001F600   \t.")
        self.assertEqual(data["list"][0], "a")
        self.assertEqual(data["list"][1], {"b": 1, "c": ["x"]})
        self.assertEqual(data["list"][2], {"k": "v"})
        self.assertEqual(data["list"][3], {"key": "line one\n\nline three\n", "other": "no newline"})
        self.assertEqual(data["same_indent_list"], ["one", "two"])
        self.assertEqual(data["text"], "quoted: with colon")
        self.assertEqual(data["url"], "http://x/y")
        self.assertEqual((data["single key"], data["double key"]), (1, 2))

    def test_empty_bom_and_roots(self):
        self.assertIsNone(yaml.loads(""))
        self.assertIsNone(yaml.loads("# only a comment\n"))
        self.assertIsNone(yaml.loads("---\n"))
        self.assertEqual(yaml.loads("\ufeffa: 1\r\nb: 2\r\n"), {"a": 1, "b": 2})
        self.assertEqual(yaml.loads("key:\n"), {"key": None})
        self.assertEqual(yaml.loads("key:\nnext: 1\n"), {"key": None, "next": 1})
        self.assertEqual(yaml.loads("- # c\n  a: 1\n"), [{"a": 1}])
        self.assertEqual(yaml.loads("-\n- x\n"), [None, "x"])
        self.assertEqual(yaml.loads("'007': x\n"), {"007": "x"})
        self.assertEqual(yaml.loads("v: 007\n"), {"v": 7})
        for text, kind in (("{}\n", dict), ("[]\n", list), ("{ }\n", dict), ("[ ]\n", list)):
            self.assertEqual(yaml.loads(text), kind())
            self.assertIsInstance(yaml.loads(text), kind)

    def test_scalars_resolve_like_a_yaml_1_2_parser(self):
        text = ("a: True\nb: NULL\nc: 0x1F\nd: .inf\ne: 1e5\nf: 0o17\ng: +1\nh: -.5\ni: .NaN\nj: 1_000\nk: yes\n"
                "l: 2026-12-27\nm: '1'\nn: Null\no: -.inf\np: FALSE\nq: 1.\nr: ~\n")
        data = yaml.loads(text)
        self.assertEqual([data[key] for key in "abcdefgh"], [True, None, 31, math.inf, 100000.0, 15, 1, -0.5])
        self.assertTrue(math.isnan(data["i"]))
        self.assertEqual([data[key] for key in "jklmnopqr"],
                         ["1_000", "yes", "2026-12-27", "1", None, -math.inf, False, 1.0, None])

    def test_scalars_agree_with_pyyaml_where_one_yaml_1_2_reader_and_pyyaml_overlap(self):
        if pyyaml is None:
            self.skipTest("PyYAML is not installed")
        text = "a: True\nb: NULL\nc: 0x1F\nd: .inf\ne: 1.5\nf: 'x'\ng: \"\\u00e9\\x7f\"\nh: |\n  l1\n  l2\n"
        ours, theirs = yaml.loads(text), pyyaml.safe_load(text)
        self.assertEqual(dict(ours), theirs)

    def test_a_plain_key_that_is_not_a_string_is_refused(self):
        for key in ("1", "true", "null", "0x1F", ".inf", "~", "True"):
            with self.subTest(key=key), self.assertRaises(yaml.YamlError) as caught:
                yaml.loads(f"{key}: a\n")
            self.assertEqual(caught.exception.line, 1)
        self.assertEqual(yaml.loads("'1': a\n"), {"1": "a"})

    def test_literal_and_folded_blocks(self):
        self.assertEqual(yaml.loads("a: |\n  x\n\nb: 1\n"), {"a": "x\n", "b": 1})
        self.assertEqual(yaml.loads("a:\n  b: |\n    x\n  c: 1\n"), {"a": {"b": "x\n", "c": 1}})
        self.assertEqual(yaml.loads("a: |\n\n  x\n"), {"a": "\nx\n"})
        self.assertEqual(yaml.loads("- |\n  x\n  y\n- z\n"), ["x\ny\n", "z"])
        self.assertEqual(yaml.loads("a: |+\n  x\n\n\nb: 1\n"), {"a": "x\n\n\n", "b": 1})
        self.assertEqual(yaml.loads("a: |+\n  x\n\n"), {"a": "x\n\n"})
        self.assertEqual(yaml.loads("a: |-\n  x\n\nb: 1\n"), {"a": "x", "b": 1})
        self.assertEqual(yaml.loads("a: |\n  x   \n  \n  y\n"), {"a": "x   \n\ny\n"})
        folded = "a: >\n  one\n  two\n\n  three\n    more\n  four\nb: >-\n\n  x\n  y\nc: >+\n  z\n\n"
        self.assertEqual(yaml.loads(folded), {"a": "one two\nthree\n  more\nfour\n", "b": "\nx y", "c": "z\n\n"})

    def test_flow_collections_are_repaired_and_listed(self):
        text = ("a: [1, 'two', \"th,ree\", {k: v, 'q': [x, y]}, null]\n"
                "b: {x: 1, y: [], z:, }   # trailing\n"
                "c:\n  - {m: 1}\n  - { }\n"
                "d: [ ]\n")
        data = yaml.loads(text)
        self.assertEqual(data["a"], [1, "two", "th,ree", {"k": "v", "q": ["x", "y"]}, None])
        self.assertEqual(data["b"], {"x": 1, "y": [], "z": None})
        self.assertEqual(data["c"], [{"m": 1}, {}])
        self.assertEqual(data["d"], [])
        self.assertEqual(data.yaml_repairs, [1, 2, 4, 5, 6])
        out = yaml.dumps(data)
        self.assertIn("a:\n  - 1\n  - two\n  - th,ree\n", out)
        self.assertIn("b:   # trailing\n  x: 1\n", out.replace("b: # trailing", "b:   # trailing"))
        self.assertEqual(yaml.loads(out), data)

    def test_flow_collection_errors(self):
        bad = {
            "a: [1, 2\n": "close",
            "a: [[1]]\n": "directly inside a sequence",
            "a: [a: 1]\n": "indicator",
            "a: [1,, 2]\n": "empty entry",
            "a: [,]\n": "empty entry",
            "a: [x:y]\n": "indicator",
            "a: [{a]\n": "close",
            "a: {k v}\n": "key: value",
            "a: {k:v}\n": "space after the colon",
            "a: {k: 1, k: 2}\n": "duplicate",
            "a: {1: x}\n": "not a string",
            "a: {&x: 1}\n": "not supported",
            "a: [1] x\n": "text after",
            "a: ['it\n": "unterminated",
            "a: [\"\\q\"]\n": "escape",
            "a: [@x]\n": "not supported",
            "- [1, 2]\n": "directly inside a sequence",
            "- {a: 1}\n- [1]\n": "directly inside a sequence",
            "[1, 2]\n": "expected",
        }
        for text, fragment in bad.items():
            with self.subTest(text=text), self.assertRaises(yaml.YamlError) as caught:
                yaml.loads(text)
            self.assertIn(fragment, str(caught.exception))
            self.assertGreaterEqual(caught.exception.line, 1)

    def test_errors_name_the_line(self):
        bad = {
            "a: 1\na: 2\n": "duplicate key",
            "a: 1\n\tb: 2\n": "tabs",
            "a: 1\n\t\nb: 2\n": "tab",
            "a: &x 1\n": "not supported",
            "a: *x\n": "not supported",
            "a: !tag x\n": "not supported",
            "a: @x\n": "not supported",
            "a: `x\n": "not supported",
            "a: ?\n": "not supported",
            "a: ,x\n": "cannot start",
            "a: ]\n": "cannot start",
            "a: x: y\n": "cannot hold",
            "a: x:\n": "cannot hold",
            "? a\n": "expected",
            "%YAML 1.2\na: 1\n": "directives",
            "a: 1\n---\nb: 2\n": "expected",
            "---\na: 1\n...\n": "expected",
            "--- a\n": "directives",
            "a: |2\n  x\n": "indentation indicator",
            "a: |\n": "empty block",
            "a: |\nb: 1\n": "empty block",
            "a: |\n  x\n \t\n  y\n": "whitespace-only",
            "a: |\n   \n  x\n": "whitespace-only",
            "a: |\n  x\n      \n  y\n": "whitespace-only",
            "a: 'open\n": "unterminated",
            "a: \"x\" y\n": "after a quoted",
            "a: \"x\n": "unterminated",
            "a: \"\\q\"\n": "escape",
            "a: \"\\u12\"\n": "escape",
            "a: \"\\U00110000\"\n": "escape",
            "'k' x: 1\n": "expected",
            "a:\n  b: 1\n c: 2\n": "unexpected content",
            "- a\nb: 1\n": "unexpected content",
            "a: 1\n- b\n": "unexpected content",
            "a: 1\n  - b\n": "unexpected content",
            "a:\n  - x\n- y\n": "unexpected content",
            "a:\n  just text\n": "expected",
            "  a: 1\n": "column zero",
            "- - x\n": "directly inside a sequence",
            "-\n  - x\n": "directly inside a sequence",
            "a: \x01\n": "not printable",
            "a: x\ry\n": "not printable",
            "a: \u2028\n": "not printable",
            "a: \x7f\n": "not printable",
            "a: \x85\n": "not printable",
            "a: \"\ufeff\"\n": "not printable",
        }
        for text, fragment in bad.items():
            with self.subTest(text=text), self.assertRaises(yaml.YamlError) as caught:
                yaml.loads(text)
            self.assertIn(fragment, str(caught.exception))
            self.assertGreaterEqual(caught.exception.line, 1)

    def test_a_scalar_document_is_refused(self):
        with self.assertRaises(yaml.YamlError):
            yaml.loads("hello\n")


class RoundTripTests(unittest.TestCase):
    """Loading then dumping an unchanged document gives it back, byte for byte."""

    def test_the_corpus_document(self):
        data = yaml.loads(DOCUMENT)
        self.assertEqual(yaml.dumps(data), DOCUMENT)
        self.assertEqual(data["keep"], "x\n\n")

    def test_small_documents(self):
        for text in ("a: 1\n", "- a\n- b\n", "---\n# c\na: 1\n# end\n", "a:   1   # gap\n", "a: 'x'\nb: \"y\"\n",
                     "a:\n  - 1\n  - 2\nb:\n- 3\n", "a:\n    b:\n        c: 1\n",
                     "- k: 1\n  j: 2\n-   k: 3\n    j: 4\n",
                     "a: |\n    four\n", "a: >\n  x\n  y\n",
                     "a: |+\n  x\n\n", "{}\n", "[]\n", "k: {}\nl: []\n",
                     "# only\na: 1\n\n\n# many\n\nb: 2\n", "a: 1e5\nb: 0x1F\nc: True\nd: ~\ne: NULL\n",
                     "'a': 1\n\"b\": 2\nc : 3\n", "- # note\n  k: v\n-\n- x # y\n", "k:   # c only\n  - 1\n"):
            with self.subTest(text=text):
                self.assertEqual(yaml.dumps(yaml.loads(text)), text)

    def test_whitespace_only_lines_become_empty_and_a_final_newline_is_written(self):
        self.assertEqual(yaml.dumps(yaml.loads("a: 1\n   \nb: 2")), "a: 1\n\nb: 2\n")

    def test_crlf_is_remembered_and_mixed_files_get_crlf(self):
        data = yaml.loads("a: 1\r\n# c\r\nb: |\r\n  x\r\n")
        self.assertEqual(data.yaml_newline, "\r\n")
        self.assertEqual(yaml.dumps(data), "a: 1\r\n# c\r\nb: |\r\n  x\r\n")
        mixed = yaml.loads("a: 1\r\nb: 2\nc: 3\n")
        self.assertEqual(yaml.dumps(mixed), "a: 1\r\nb: 2\r\nc: 3\r\n")
        self.assertEqual(yaml.loads("a: 1\n").yaml_newline, "\n")
        data.yaml_newline = "\n"
        self.assertEqual(yaml.dumps(data), "a: 1\n# c\nb: |\n  x\n")
        self.assertEqual(yaml.dumps({"a": 1}), "a: 1\n")

    def test_the_bom_is_not_written_back(self):
        self.assertEqual(yaml.dumps(yaml.loads("\ufeffa: 1\n")), "a: 1\n")

    def test_a_changed_value_is_written_canonically_and_keeps_its_comment(self):
        data = yaml.loads("# top\na: 'old'   # why\nb: 2\nc:\n  - x   # item\n  - y\n")
        data["a"] = "it's"
        data["c"][0] = "z"
        data["new"] = {"k": [1, 2]}
        text = yaml.dumps(data)
        self.assertEqual(text, "# top\na: it's   # why\nb: 2\nc:\n  - z\n  - y\nnew:\n  k:\n    - 1\n    - 2\n")
        self.assertEqual(yaml.loads(text), data)

    def test_a_deleted_key_takes_its_comments_and_a_re_added_key_is_fresh(self):
        data = yaml.loads("a: 1   # one\n# about b\nb: 'x'   # two\nc: 3\n")
        del data["b"]
        self.assertEqual(yaml.dumps(data), "a: 1   # one\nc: 3\n")
        data["b"] = "x"
        self.assertEqual(yaml.dumps(data), "a: 1   # one\nc: 3\nb: x\n")
        for remove in (lambda m: m.pop("a"), lambda m: m.clear()):
            fresh = yaml.loads("a: 1   # one\nb: 'x'   # two\n")
            remove(fresh)
            fresh["a"] = 1
            self.assertEqual(yaml.dumps(fresh).splitlines()[-1], "a: 1")
        last = yaml.loads("a: 1   # one\nb: 'x'   # two\n")
        self.assertEqual(last.popitem(), ("b", "x"))
        self.assertEqual(yaml.dumps(last), "a: 1   # one\n")

    def test_inserting_or_removing_an_item_never_moves_a_comment_or_quote_onto_another_item(self):
        data = yaml.loads("- 'a'   # first\n- \"b\"   # second\n- c\n")
        data.insert(0, "new")
        self.assertEqual(yaml.dumps(data), "- new\n- a\n- b\n- c\n")
        data = yaml.loads("- 'a'   # first\n- 'b'   # second\n")
        data.pop(0)
        self.assertEqual(yaml.dumps(data), "- b\n")

    def test_mapping_items_keep_their_comments_when_they_move(self):
        data = yaml.loads("# h\nitems:\n  # one\n  - k: 1   # a\n  # two\n  - k: 2\nother: []\n")
        data["other"].append(data["items"].pop(0))
        self.assertEqual(yaml.dumps(data), "# h\nitems:\n  # two\n  - k: 2\nother:\n  # one\n  - k: 1   # a\n")

    def test_a_new_sequence_matches_the_style_of_the_loaded_one(self):
        data = yaml.loads("a:\n- 1\nb:\n    - 2\n")
        data["c"] = ["x"]
        self.assertEqual(yaml.dumps(data), "a:\n- 1\nb:\n    - 2\nc:\n    - x\n")
        self.assertEqual(yaml.dumps({"a": ["x"], "b": [{"k": [1]}]}), "a:\n  - x\nb:\n  - k:\n      - 1\n")

    def test_detach_and_attach_keep_layout_and_header_values(self):
        data = yaml.loads("# top\nschema: 1   # version\nkind: x\nbody: 2   # b\n")
        body = data.detach("schema", "kind")
        self.assertEqual(dict(body), {"body": 2})
        body["more"] = 3
        text = yaml.dumps(body.attach({"schema": 1, "kind": "x"}))
        self.assertEqual(text, "# top\nschema: 1   # version\nkind: x\nbody: 2   # b\nmore: 3\n")
        changed = yaml.dumps(body.attach({"schema": 2, "kind": "x"}))
        self.assertTrue(changed.startswith("# top\nschema: 2\nkind: x\n"))
        self.assertEqual(yaml.dumps(yaml.CommentedMap(a=1).attach({"z": 0})), "z: 0\na: 1\n")


class WriteTests(unittest.TestCase):
    """Writing documents."""

    def test_layout(self):
        data = {"a": 1, "b": [{"x": "hi: there", "y": [1, {"z": None}]}, "s", {}, []], "m": "multi\nline\n",
                "n": "no\ntrailing", "e": "", "t": True, "f": 1.5, "i": "2026-12-27T10:00:00-05:00", "yes": "yes",
                "k": {}, "l": []}
        text = yaml.dumps(data)
        self.assertEqual(text.splitlines()[0], "a: 1")
        self.assertIn("  - x: 'hi: there'", text)
        self.assertIn("m: |\n  multi\n  line\n", text)
        self.assertIn("'n': |-\n  no\n  trailing\n", text)
        self.assertIn("i: '2026-12-27T10:00:00-05:00'", text)
        self.assertIn("'yes': 'yes'", text)
        self.assertEqual(yaml.loads(text), data)

    def test_literal_inside_a_list_item_and_blank_lines(self):
        data = {"a": [{"k": "x\n\ny\n"}, "p\nq\n"]}
        self.assertEqual(yaml.loads(yaml.dumps(data)), data)

    def test_refusals(self):
        for bad in ("text", 3, None):
            with self.subTest(bad=bad), self.assertRaises(yaml.YamlError):
                yaml.dumps(bad)
        for bad in ({1: "x"}, {"a": object()}, [[1]], [[]] and [[1, 2]]):
            with self.subTest(bad=bad), self.assertRaises(yaml.YamlError):
                yaml.dumps(bad)
        self.assertEqual(yaml.dumps(("a", "b")), "- a\n- b\n")

    def test_strings_that_need_quotes_round_trip(self):
        for text in ("", " lead", "trail ", "- x", "a: b", "a #b", "ends:", "yes", "NULL", "~", "12", "1.5e3", "0x1F",
                     "2026-12-27", "tab\there", "line\nbreak\n\n", "\nlead", " x\ny\n", "a\n \nb", ".5", "@x",
                     "quote\"s", "it's", "\x01", "back\\slash", "é", "<<", "=", "1_000", "0o17", ".inf", "-.nan",
                     "a\u2028b", "a\x85b", "x\x7fy", "a\x0cb", "line1\nline\u2028two\n", "a\nb   \n", "#x\ny\n",
                     "\ufeff", "a\r\nb", "\x80", "\u2029", "1:30", "y", "On", "true"):
            with self.subTest(text=text):
                data = yaml.loads(yaml.dumps({"k": text, text: 1}))
                self.assertEqual(data, {"k": text, text: 1})

    def test_non_printables_are_escaped_as_unicode(self):
        text = yaml.dumps({"k": "a\u2028b\x85\x7f\x80\x00\u2029\ufeff"})
        self.assertEqual(text, 'k: "a\\u2028b\\u0085\\u007F\\u0080\\u0000\\u2029\\uFEFF"\n')
        self.assertEqual(yaml.dumps({"k": 'q"\\\n\t\r\b\f'}), 'k: "q\\"\\\\\\n\\t\\r\\b\\f"\n')
        self.assertEqual(yaml.loads(yaml.dumps({"k": "\ud800"})), {"k": "\ud800"})

    def test_floats_round_trip_including_exponent_forms_and_non_finite_values(self):
        for number in (1e20, 1e-5, 1.5e300, -2.5e-7, 0.1, 1e16, 5e-324, 1.7976931348623157e308, 100.0):
            with self.subTest(number=number):
                self.assertEqual(yaml.loads(yaml.dumps({"k": number}))["k"], number)
                self.assertIsInstance(yaml.loads(yaml.dumps({"k": number}))["k"], float)
        self.assertEqual(yaml.dumps({"a": math.inf, "b": -math.inf, "c": math.nan}), "a: .inf\nb: -.inf\nc: .nan\n")
        loaded = yaml.loads("a: .inf\nb: -.inf\nc: .nan\n")
        self.assertEqual((loaded["a"], loaded["b"]), (math.inf, -math.inf))
        self.assertTrue(math.isnan(loaded["c"]))
        self.assertEqual(yaml.dumps(yaml.loads("c: .nan\n")), "c: .nan\n")

    def test_scalar_helpers(self):
        self.assertEqual(scalars.quote("' x"), "''' x'")
        self.assertEqual(scalars.quote("a\nb"), '"a\\nb"')
        self.assertFalse(scalars.literal_ok("single line"))
        self.assertFalse(scalars.literal_ok("a\n\n"))
        self.assertFalse(scalars.literal_ok("a\nb\r"))
        self.assertTrue(scalars.literal_ok("a\n  b\n"))

    def test_the_output_is_read_back_by_pyyaml_when_it_is_installed(self):
        if pyyaml is None:
            self.skipTest("PyYAML is not installed")
        document = {"k": ["a\u2028b", "x\x7fy", "a\x85b", "1e20", "yes", "<<", "a\nb\n", 1e20, 1.5e-7, -3,
                          "2026-12-27", "é", {"n": None, "t": True}], "m": "multi\nline\n"}
        self.assertEqual(pyyaml.safe_load(yaml.dumps(document)), document)

    def test_random_round_trip(self):
        rng = random.Random(7)
        alphabet = list("ab :#-'\"\n\t\\x1.[]{}!&*|>%@`~,?\u00e9\u2028\x85\x0c\x7f\x01\r") + [
            "yes", "null", "12", "1.5", "true", "- ", "a: b", "1e5", "0x1", ".inf", "\u2029", "\x9f"]

        def string():
            return "".join(rng.choice(alphabet) for _ in range(rng.randint(0, 8)))

        def number():
            return rng.choice([rng.random(), rng.random() * 10 ** rng.randint(-30, 30), float(rng.randint(-9, 9)),
                               rng.randint(-5, 99)])

        def value(depth=0):
            roll = rng.random()
            if depth > 2 or roll < 0.5:
                return rng.choice([string(), string(), number(), None, True])
            if roll < 0.75:
                return [item for item in (value(depth + 1) for _ in range(rng.randint(0, 3)))
                        if not isinstance(item, list)]
            return {string(): value(depth + 1) for _ in range(rng.randint(0, 3))}

        for _ in range(3000):
            document = {"k": value(), "l": [item for item in (value(), value()) if not isinstance(item, list)]}
            text = yaml.dumps(document)
            self.assertEqual(yaml.loads(text), document, text)
            self.assertEqual(yaml.dumps(yaml.loads(text)), text)
            if pyyaml is not None and "\r" not in text:
                self.assertEqual(pyyaml.safe_load(text), document, text)
