"""Tests of the closed lists, the file kinds, and the exit-code table.

Cites R-FMT-026, R-FMT-020, R-OUT-015, R-STATE-036, R-STATE-017.
"""

import copy
import unittest

from agent_fleet_lib import closed_lists, exit_codes, file_kinds


class ClosedListTests(unittest.TestCase):
    """The closed lists."""

    def test_kinds_are_prefixed_and_closed(self):
        self.assertTrue(file_kinds.KINDS)
        self.assertTrue(all(kind.startswith(file_kinds.PREFIX) for kind in file_kinds.KINDS))
        self.assertEqual(file_kinds.check_kind("agent-fleet-todo"), "agent-fleet-todo")
        with self.assertRaises(ValueError):
            file_kinds.check_kind("agent-fleet-nothing")

    def test_every_kind_has_a_schema_version(self):
        self.assertEqual(set(file_kinds.SCHEMA_VERSIONS), set(file_kinds.KINDS))
        self.assertTrue(all(isinstance(v, int) and v >= 1 for v in file_kinds.SCHEMA_VERSIONS.values()))

    def test_reserved_names_and_types(self):
        self.assertEqual(closed_lists.RESERVED_NAMES, {"operator", "fleet-monitor"})
        self.assertEqual(closed_lists.ADDRESS_TYPES, {"human", "lane"})

    def test_no_value_is_listed_twice(self):
        for name, values in closed_lists.ALL.items():
            with self.subTest(name=name):
                self.assertEqual(len(values), len(set(values)))


class ExitCodeTests(unittest.TestCase):
    """The shared exit-code table."""

    def test_the_shipped_table_is_valid(self):
        self.assertEqual((exit_codes.CODES["ok"], exit_codes.CODES["error"], exit_codes.CODES["usage"]), (0, 1, 2))
        self.assertEqual(exit_codes.CODES["old_format"], 80)
        self.assertEqual(exit_codes.CODES["unsupported_file"], 81)

    def test_defects_are_named(self):
        base = exit_codes.TABLE
        cases = {}

        def broken(name, change):
            table = copy.deepcopy(base)
            change(table)
            cases[name] = table

        broken("low block", lambda t: t["blocks"]["herdr"].update(first=2))
        broken("backwards block", lambda t: t["blocks"]["herdr"].update(last=5))
        broken("overlap", lambda t: t["blocks"]["agent-fleet"].update(first=20))
        broken("repeat number", lambda t: t["codes"].append(
            {"code": 10, "name": "other", "tool": "herdr", "meaning": "x"}))
        broken("repeat name", lambda t: t["codes"].append(
            {"code": 28, "name": "refused_busy", "tool": "herdr", "meaning": "x"}))
        broken("outside block", lambda t: t["codes"].append(
            {"code": 90, "name": "far", "tool": "herdr", "meaning": "x"}))
        broken("unknown tool", lambda t: t["codes"].append(
            {"code": 28, "name": "far", "tool": "nobody", "meaning": "x"}))
        broken("universal renamed", lambda t: t["codes"][0].update(name="fine"))
        broken("universal owned", lambda t: t["codes"][1].update(tool="herdr"))
        broken("universal missing", lambda t: t["codes"].pop(2))
        for name, table in cases.items():
            with self.subTest(name=name), self.assertRaises(ValueError):
                exit_codes.validate(table)
