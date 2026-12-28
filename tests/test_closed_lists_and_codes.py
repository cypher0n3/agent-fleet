"""Tests of the closed lists, the file kinds, and the exit-code table.

Cites R-FMT-026, R-FMT-020, R-OUT-015, R-STATE-036, R-STATE-017.
"""

import copy
import unittest

from agent_fleet_lib import closed_lists, exit_codes, exit_help, file_kinds
from agent_fleet_lib.errors import FleetError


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

    def test_schema_file_paths_have_one_key_and_resolve_from_the_repository_root(self):
        self.assertTrue(set(file_kinds.SCHEMA_FILES) <= set(file_kinds.KINDS))
        self.assertIsNone(file_kinds.schema_file("agent-fleet-todo", {}))
        found = file_kinds.schema_file("agent-fleet-todo", {"agent-fleet-todo": "skills/x/assets/todo.yaml"})
        self.assertEqual(found, file_kinds.REPOSITORY_ROOT / "skills" / "x" / "assets" / "todo.yaml")
        self.assertTrue((file_kinds.REPOSITORY_ROOT / "skills" / "agent-fleet-lib" / "SKILL.md").is_file())
        with self.assertRaises(ValueError):
            file_kinds.schema_file("agent-fleet-nothing")

    def test_reserved_names_and_types(self):
        self.assertEqual(closed_lists.RESERVED_NAMES, {"operator", "fleet-monitor"})
        self.assertEqual(closed_lists.BUILTIN_TYPES, {"human", "lane", "captain", "admiral", "watcher"})

    def test_no_value_is_listed_twice(self):
        for name, values in closed_lists.ALL.items():
            with self.subTest(name=name):
                self.assertEqual(len(values), len(set(values)))


class ExitCodeTests(unittest.TestCase):
    """The shared exit-code table (owner ruling OQ-06)."""

    def test_the_shipped_table(self):
        codes = exit_codes.CODES
        self.assertEqual({r: codes[r] for r in exit_codes.FIXED.values()},
                         {"success": 0, "general_error": 1, "usage_error": 2, "interrupted": 130, "terminated": 143})
        for reason in exit_codes.REASONS:
            self.assertIn(reason, codes)
        for row in exit_codes.TABLE["codes"]:
            self.assertTrue(row["meaning"] and row["remedy"])
        self.assertIn("agent-fleet-migrate", [r["remedy"] for r in exit_codes.TABLE["codes"]
                                              if r["name"] == "old_format"][0])

    def test_defects_are_named(self):
        def with_rows(change):
            table = copy.deepcopy(exit_codes.TABLE)
            change(table["codes"])
            return table

        cases = {
            "repeat code": lambda rows: rows.append({**rows[3], "name": "other"}),
            "repeat reason": lambda rows: rows.append({**rows[3], "code": 99}),
            "fixed renamed": lambda rows: rows[0].update(name="fine"),
            "not a status": lambda rows: rows[3].update(code=256),
            "not an int": lambda rows: rows[3].update(code="10"),
            "extra field": lambda rows: rows[3].update(extra=1),
            "missing field": lambda rows: rows[3].pop("remedy"),
            "missing reason": lambda rows: rows.pop(4),
        }
        for name, change in cases.items():
            with self.subTest(name=name), self.assertRaises(ValueError):
                exit_codes.validate(with_rows(change))

    def test_every_error_code_maps_to_a_reason_and_says_whether_it_is_retryable(self):
        for code, entry in closed_lists.ERROR_TABLE.items():
            with self.subTest(code=code):
                self.assertIn(entry["exit"], exit_codes.CODES)
                self.assertIsInstance(entry["retryable"], bool)
                self.assertEqual(set(entry), {"code", "retryable", "exit"})

    def test_every_schema_file_path_exists(self):
        for kind, path in file_kinds.SCHEMA_FILES.items():
            with self.subTest(kind=kind):
                self.assertTrue((file_kinds.REPOSITORY_ROOT / path).is_file(), path)

    def test_a_field_conflict_is_retryable_and_a_note_and_dry_runs_have_outcomes(self):
        self.assertEqual(closed_lists.ERROR_TABLE["field_conflict"], {"code": "field_conflict", "retryable": True,
                                                                      "exit": "refused_retryable"})
        self.assertIn("field_conflict", closed_lists.NOTE_CODES)
        self.assertLessEqual({"would_create", "would_update", "would_remove", "would_repair"}, closed_lists.OUTCOMES)

    def test_permanent_codes_are_integrity_or_operator_conditions(self):
        permanent = {c for c, e in closed_lists.ERROR_TABLE.items() if not e["retryable"]}
        expected = {"agent_types_unavailable", "config_conflict", "config_invalid", "file_invalid", "file_unreadable",
                    "force_required", "internal_error", "ndjson_invalid", "old_format", "output_folder_unsafe",
                    "policy_invalid", "registry_unreadable", "skill_missing", "unsupported_file", "yaml_invalid",
                    "zone_code_invalid", "zone_table_unreadable"}
        self.assertEqual(permanent, expected)
        for code in ("input_unrecognized", "validation_failed", "transition_refused", "state_unknown_value",
                     "identity_invalid", "time_invalid", "pattern_invalid", "usage", "file_missing"):
            self.assertTrue(closed_lists.ERROR_TABLE[code]["retryable"], code)


class ExitHelpTests(unittest.TestCase):
    """The shared `help exit-codes` lookup."""

    def test_all_rows_by_code_and_by_name(self):
        self.assertEqual(len(exit_help.lookup()), len(exit_codes.TABLE["codes"]))
        self.assertEqual(exit_help.lookup("17")[0]["name"], "approval_required")
        self.assertEqual(closed_lists.ERROR_TABLE["force_required"]["exit"], "approval_required")
        self.assertEqual(exit_help.lookup("11")[0]["name"], "old_format")
        self.assertEqual(exit_help.lookup("Old-Format")[0]["code"], 11)
        self.assertEqual(exit_help.help_document("0")["exit_codes"][0]["name"], "success")
        self.assertEqual(set(exit_help.lookup("lock_held")[0]), {"code", "name", "meaning", "remedy"})

    def test_an_unknown_query_is_refused_with_the_choices(self):
        with self.assertRaises(FleetError) as caught:
            exit_help.lookup("nope")
        record = caught.exception.record()
        self.assertEqual((record["code"], record["retryable"]), ("input_unrecognized", True))
        self.assertIn("11 old_format", record["candidates"])
