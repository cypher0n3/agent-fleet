"""Tests of the schema subset.

Cites R-FMT-024, R-FMT-021, R-FMT-014, R-FMT-018, R-STATE-006, R-FMT-026.
"""

import tempfile
import unittest
from pathlib import Path

from agent_fleet_lib import schema_lite as lite
from agent_fleet_lib.errors import FleetError

ROOT = {
    "type": "map",
    "required": ["id", "status"],
    "fields": {
        "id": {"type": "int", "id_counter": True},
        "status": {"type": "enum", "values": ["a", "b"]},
        "kind": {"type": "enum", "closed": "note_codes", "nullable": True},
        "at": {"type": "instant"},
        "by": {"type": "address"},
        "ratio": {"type": "float"},
        "name": {"type": "str"},
        "ok": {"type": "bool"},
        "any": {"type": "any"},
        "tags": {"type": "list", "items": {"type": "str"}},
        "by_name": {"type": "dict", "values": {"type": "int"}},
    },
}


def problems_of(value):
    """Return the problem records of value against ROOT."""
    return lite.problems(ROOT, value)


class ValidationTests(unittest.TestCase):
    """Checking values."""

    def test_a_good_value(self):
        good = {"id": 1, "status": "a", "kind": None, "at": "2026-12-27T15:04:05-05:00", "by": "w@f", "ratio": 2,
                "name": "n", "ok": False, "any": [1], "tags": ["x"], "by_name": {"k": 1}}
        self.assertEqual(problems_of(good), [])
        self.assertEqual(problems_of({"id": 1, "status": "b", "kind": "created"}), [])

    def test_each_problem_has_a_path_and_a_code(self):
        found = problems_of({"id": True, "status": "z", "kind": "nope", "at": "2026", "by": 3, "ratio": "x",
                             "name": None, "ok": 1, "tags": "x", "by_name": [], "extra": 1})
        by_path = {p["path"]: p["problem"] for p in found}
        self.assertEqual(by_path, {".id": "wrong_type", ".status": "not_in_list", ".kind": "not_in_list",
                                   ".at": "bad_instant", ".by": "bad_address", ".ratio": "wrong_type",
                                   ".name": "wrong_type", ".ok": "wrong_type", ".tags": "wrong_type",
                                   ".by_name": "wrong_type", ".extra": "unknown_field"})

    def test_missing_and_nested(self):
        found = problems_of({"tags": ["a", 2], "by_name": {"k": "v"}})
        self.assertEqual({(p["path"], p["problem"]) for p in found},
                         {(".id", "missing_field"), (".status", "missing_field"), (".tags[1]", "wrong_type"),
                          (".by_name.k", "wrong_type")})
        self.assertEqual(lite.problems({"type": "list", "items": {"type": "int"}}, "x")[0]["path"], ".")
        self.assertEqual(lite.problems({"type": "map", "fields": {}}, 3)[0]["problem"], "wrong_type")

    def test_validate_raises_validation_failed_with_a_capped_list(self):
        schema = lite.schema_for("agent-fleet-todo", {"type": "list", "items": {"type": "int"}})
        lite.validate(schema, [1, 2], "/f")
        with self.assertRaises(FleetError) as caught:
            lite.validate(schema, ["x"] * 30, "/f")
        record = caught.exception.record()
        self.assertEqual((record["code"], record["subject"], record["problem_count"]), ("validation_failed", "/f", 30))
        self.assertEqual(len(record["problems"]), lite.MAX_PROBLEMS)
        with self.assertRaises(FleetError) as stored:
            lite.validate(schema, ["x"], "/f", "file_invalid")
        self.assertEqual(stored.exception.code, "file_invalid")


class SchemaDefinitionTests(unittest.TestCase):
    """Building schemas."""

    def test_schema_takes_its_version_from_the_index(self):
        schema = lite.schema_for("agent-fleet-todo", ROOT)
        self.assertEqual((schema.kind, schema.version), ("agent-fleet-todo", 1))
        with self.assertRaises(ValueError):
            lite.schema_for("agent-fleet-unknown", ROOT)

    def test_schema_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "todo.schema.yaml"
            path.write_text("kind: agent-fleet-todo\nroot:\n  type: map\n  fields:\n    id:\n      type: int\n")
            self.assertEqual(lite.load_schema(path).root["fields"]["id"], {"type": "int"})

    def test_malformed_nodes(self):
        bad = [
            "x", {"type": "nope"}, {"type": "str", "extra": 1}, {"type": "enum"},
            {"type": "enum", "values": [], "closed": "kinds"}, {"type": "enum", "closed": "nothing"},
            {"type": "list"}, {"type": "dict"}, {"type": "map"},
            {"type": "list", "items": {"type": "bad"}},
            {"type": "map", "fields": {"a": {"type": "bad"}}},
            {"type": "map", "fields": {"a": {"type": "str"}}, "required": ["b"]},
        ]
        for node in bad:
            with self.subTest(node=node), self.assertRaises(ValueError):
                lite.check_node(node, "root")
