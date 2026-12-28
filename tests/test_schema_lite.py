"""Tests of the JSON Schema subset.

Cites R-FMT-024, R-FMT-021, R-FMT-014, R-FMT-018, R-STATE-006, R-FMT-026, and the Schema Subset of yaml-lite.md
(the whole-file schema with constant `schema` and `kind`, `closed-lists#/name` references).
"""

import tempfile
import unittest
from pathlib import Path

from agent_fleet_lib import file_repair
from agent_fleet_lib import schema_lite as lite
from agent_fleet_lib import yaml_subset
from agent_fleet_lib.closed_lists import ALL
from agent_fleet_lib.errors import FleetError

ROOT = {
    "$defs": {"name": {"type": "string", "minLength": 1}},
    "required": ["id", "status"],
    "additionalProperties": False,
    "properties": {
        "id": {"type": "integer", "x-id-counter": True, "minimum": 0, "maximum": 100},
        "status": {"enum": ["a", "b"]},
        "note": {"$ref": "closed-lists#/note_codes", "type": ["string", "null"]},
        "at": {"type": "string", "x-format": "instant"},
        "by": {"type": "string", "x-format": "address"},
        "ratio": {"type": "number"},
        "name": {"$ref": "#/$defs/name"},
        "code": {"type": "string", "pattern": "^[a-z]+$", "maxLength": 3},
        "ok": {"type": "boolean"},
        "any": {},
        "tags": {"type": "array", "items": {"type": "string"}, "uniqueItems": True},
        "by_name": {"type": "object", "additionalProperties": {"type": "integer"}},
        "either": {"oneOf": [{"type": "string"}, {"type": "integer"}]},
        "mode": {"const": "fixed", "title": "t", "description": "d", "default": "fixed", "examples": ["fixed"]},
    },
}
SCHEMA = lite.schema_for("agent-fleet-todo", ROOT)


def problems_of(value):
    """Return the problem records of a file body against the schema."""
    return lite.iter_errors({"schema": 1, "kind": "agent-fleet-todo", **value}, SCHEMA.root)


class ValidationTests(unittest.TestCase):
    """Checking values."""

    def test_a_good_value(self):
        good = {"id": 1, "status": "a", "note": "created", "at": "2026-12-27T15:04:05-05:00", "by": "w@f", "ratio": 2,
                "name": "n", "ok": False, "any": [1], "tags": ["x"], "by_name": {"k": 1}, "either": 3,
                "mode": "fixed", "code": "abc"}
        self.assertEqual(problems_of(good), [])
        self.assertEqual(problems_of({"id": 1.0, "status": "b", "note": "created"}), [])

    def test_each_problem_has_a_path_and_a_code(self):
        found = problems_of({"id": True, "status": "z", "note": "nope", "at": "2026", "by": 3, "ratio": "x",
                             "name": None, "ok": 1, "tags": "x", "by_name": [], "extra": 1, "mode": "x"})
        by_path = {p["path"]: p["problem"] for p in found}
        self.assertEqual(by_path, {"$.id": "wrong_type", "$.status": "not_in_list", "$.note": "not_in_list",
                                   "$.at": "bad_instant", "$.by": "wrong_type", "$.ratio": "wrong_type",
                                   "$.name": "wrong_type",
                                   "$.ok": "wrong_type", "$.tags": "wrong_type", "$.by_name": "wrong_type",
                                   "$.extra": "unknown_field", "$.mode": "not_const"})

    def test_a_format_applies_to_strings_only(self):
        self.assertEqual(lite.iter_errors(3, {"x-format": "address"}), [])
        self.assertEqual([p["problem"] for p in problems_of({"id": 1, "status": "a", "by": "bad"})], ["bad_address"])

    def test_missing_nested_and_bounds(self):
        found = problems_of({"tags": ["a", "a"], "by_name": {"k": "v"}, "id": 101, "name": "", "code": "ABCD",
                             "either": True})
        self.assertEqual({(p["path"], p["problem"]) for p in found},
                         {("$.status", "missing_field"), ("$.tags", "not_unique"), ("$.by_name.k", "wrong_type"),
                          ("$.id", "too_large"), ("$.name", "too_short"), ("$.code", "too_long"),
                          ("$.code", "pattern_mismatch"), ("$.either", "one_of")})
        self.assertEqual(lite.iter_errors({"id": -1}, {"properties": {"id": {"minimum": 0}}})[0]["problem"],
                         "too_small")
        self.assertEqual(lite.iter_errors([1], {"type": "array", "items": {"type": "integer"}}), [])
        self.assertEqual(lite.iter_errors("x", {"type": "integer"})[0]["path"], "$")
        self.assertEqual(lite.iter_errors(3, {"type": "integer"}), [])
        self.assertEqual(lite.iter_errors({"free": 1}, {"properties": {}}), [])
        self.assertEqual(lite.iter_errors(2.5, {"type": "integer"})[0]["problem"], "wrong_type")

    def test_the_header_constants_are_required(self):
        found = lite.iter_errors({"id": 1, "status": "a"}, SCHEMA.root)
        self.assertEqual({p["path"] for p in found}, {"$.schema", "$.kind"})
        found = lite.iter_errors({"schema": 2, "kind": "agent-fleet-todo", "id": 1, "status": "a"}, SCHEMA.root)
        self.assertEqual([(p["path"], p["problem"]) for p in found], [("$.schema", "not_const")])

    def test_validate_raises_for_the_first_failure(self):
        lite.validate(1, {"type": "integer"})
        with self.assertRaises(lite.SchemaValidationError) as caught:
            lite.validate(["x"], {"type": "array", "items": {"type": "integer"}})
        self.assertEqual(caught.exception.problem["path"], "$[0]")

    def test_check_raises_validation_failed_with_a_capped_list(self):
        schema = lite.schema_for("agent-fleet-todo", {"properties": {"l": {"type": "array", "items": {
            "type": "integer"}}}})
        lite.check(schema, {"schema": 1, "kind": "agent-fleet-todo", "l": [1, 2]}, "/f")
        with self.assertRaises(FleetError) as caught:
            lite.check(schema, {"schema": 1, "kind": "agent-fleet-todo", "l": ["x"] * 30}, "/f")
        record = caught.exception.record()
        self.assertEqual((record["code"], record["subject"], record["problem_count"]), ("validation_failed", "/f", 30))
        self.assertEqual(len(record["problems"]), lite.MAX_PROBLEMS)
        with self.assertRaises(FleetError) as stored:
            lite.check(schema, {"l": ["x"]}, "/f", "file_invalid")
        self.assertEqual(stored.exception.code, "file_invalid")


class SchemaErrorTests(unittest.TestCase):
    """What the subset refuses."""

    def test_keywords_outside_the_subset_are_refused_when_reached(self):
        for schema in ({"allOf": []}, {"properties": {"a": {"minItems": 1}}}, {"x-other": 1}):
            with self.subTest(schema=schema), self.assertRaises(lite.SchemaError):
                lite.iter_errors({"a": []}, schema)
        self.assertEqual(lite.iter_errors({}, {"properties": {"a": {"minItems": 1}}}), [])
        self.assertEqual(lite.iter_errors({}, {"$defs": {"unused": {"allOf": []}}}), [])

    def test_bad_types_and_formats_and_references(self):
        for schema in ({"type": "map"}, {"type": ["string", "nope"]}, {"x-format": "date"}, {"$ref": "#/nope"},
                       {"$ref": "http://x/y"}, {"$ref": "closed-lists#/nothing"}, {"$ref": "#"},
                       {"$ref": "#/$defs/loop", "$defs": {"loop": {"$ref": "#/$defs/loop"}}},
                       {"$ref": "#/$defs/n", "$defs": {"n": 3}}):
            with self.subTest(schema=schema), self.assertRaises(lite.SchemaError):
                lite.iter_errors("x", schema)

    def test_resolve_follows_references_and_escapes(self):
        root = {"$defs": {"a/b": {"$ref": "#/$defs/c~0d"}, "c~d": {"type": "string"}}}
        self.assertEqual(lite.resolve({"$ref": "#/$defs/a~1b"}, root), {"type": "string"})
        self.assertEqual(lite.resolve({"$ref": "closed-lists#/outcomes"}, root)["enum"][0], "created")


class SchemaDefinitionTests(unittest.TestCase):
    """Building schemas."""

    def test_schema_takes_its_version_from_the_index(self):
        self.assertEqual((SCHEMA.kind, SCHEMA.version), ("agent-fleet-todo", 1))
        self.assertEqual(SCHEMA.root["required"][:2], ["schema", "kind"])
        with self.assertRaises(ValueError):
            lite.schema_for("agent-fleet-unknown", ROOT)

    def test_schema_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "todo.schema.yaml"
            path.write_text("type: object\nrequired:\n  - schema\n  - kind\nproperties:\n  schema:\n    const: 1\n"
                            "  kind:\n    const: agent-fleet-todo\n  id:\n    type: integer\n")
            self.assertEqual(lite.load_schema(path).root["properties"]["id"], {"type": "integer"})
            for text in ("properties:\n  kind:\n    const: agent-fleet-todo\n  schema:\n    const: 9\n"
                         "required:\n  - schema\n  - kind\n", "type: object\n"):
                path.write_text(text)
                with self.assertRaises(lite.SchemaError):
                    lite.load_schema(path)


class RefSiblingTests(unittest.TestCase):
    """Keywords beside a `$ref` survive the resolve."""

    def test_x_aliases_and_default_beside_a_ref_are_kept(self):
        node = {"$ref": "closed-lists#/outcomes", "x-aliases": "outcome", "default": "unchanged"}
        resolved = lite.resolve(node, {})
        self.assertEqual((resolved["x-aliases"], resolved["default"]), ("outcome", "unchanged"))
        self.assertEqual(resolved["enum"], list(ALL["outcomes"]))
        root = {"$defs": {"s": {"enum": ["a"], "x-aliases": "inner"}}}
        local = lite.resolve({"$ref": "#/$defs/s", "x-aliases": "outer"}, root)
        self.assertEqual((local["enum"], local["x-aliases"]), (["a"], "outer"))
        self.assertEqual(lite.resolve({"$ref": "#/$defs/s"}, root), root["$defs"]["s"])

    def test_a_missing_property_takes_any_declared_default_null_included(self):
        schema = {"type": "object", "properties": {"owner": {"type": ["string", "null"], "default": None},
                                                   "count": {"type": "integer", "default": 0}, "plain": {}}}
        document = {}
        notes = file_repair.repair_document(schema, document)
        self.assertEqual(document, {"owner": None, "count": 0})
        self.assertEqual(notes[0]["to"], None)
        self.assertIn("to", notes[0])
        self.assertEqual([(n["step"], n["switch"]) for n in notes],
                         [("default_filled", "$.owner"), ("default_filled", "$.count")])

    def test_a_key_synonym_is_repaired_inside_a_record_or_null(self):
        record = {"type": "object", "additionalProperties": False, "properties": {"tui": {"type": "string"}},
                  "x-key-aliases": {"kind": "tui"}}
        schema = {"type": "object", "properties": {"by": {"oneOf": [{"type": "null"}, record]}}}
        document = {"by": {"kind": "pi"}}
        notes = file_repair.repair_document(schema, document)
        self.assertEqual(document, {"by": {"tui": "pi"}})
        self.assertEqual([note["step"] for note in notes], ["key_synonym"])
        empty = {"by": None}
        self.assertEqual(file_repair.repair_document(schema, empty), [])
        self.assertEqual(empty, {"by": None})
        odd = {"oneOf": [{"enum": ["a"]}, {"type": "string"}]}
        self.assertEqual(file_repair.repair_document({"type": "object", "properties": {"x": odd}}, {"x": 3}), [])

    def test_a_closed_list_branch_and_a_nested_branch_are_chosen_by_the_value_type(self):
        listed = {"type": "object", "properties": {
            "o": {"oneOf": [{"$ref": "closed-lists#/outcomes"}, {"type": "null"}]}}}
        document = {"o": "UPDATED"}
        notes = file_repair.repair_document(listed, document)
        self.assertEqual((document, [n["step"] for n in notes]), ({"o": "updated"}, ["case_fold"]))
        nested = {"type": "object", "properties": {"s": {"oneOf": [
            {"oneOf": [{"enum": ["pending", "done"]}, {"type": "null"}]}, {"type": "integer"}]}}}
        document = {"s": "Pendng"}
        file_repair.repair_document(nested, document)
        self.assertEqual(document, {"s": "pending"})
        for stored in (None, 5):
            self.assertEqual(file_repair.repair_document(nested, {"s": stored}), [])
        const = {"type": "object", "properties": {"c": {"oneOf": [{"const": "a"}, {"type": "null"}]}}}
        self.assertEqual(file_repair.repair_document(const, {"c": "a"}), [])
        listy = {"type": "object", "properties": {"l": {"oneOf": [{"items": {"enum": ["x"]}}, {"type": "null"}]}}}
        self.assertEqual(file_repair.repair_document(listy, {"l": ["x"]}), [])
        mapping = {"type": "object", "properties": {"m": {"oneOf": [{"properties": {}}, {"type": "null"}]}}}
        self.assertEqual(file_repair.repair_document(mapping, {"m": {}}), [])
        multi = {"type": "object", "properties": {"n": {"oneOf": [{"type": ["string", "null"]}, {"type": "boolean"}]}}}
        self.assertEqual(file_repair.repair_document(multi, {"n": None}), [])

    def test_x_exact_stops_a_close_match_but_not_a_case_fold(self):
        schema = {"type": "object", "properties": {"id": {"enum": ["alphabet"], "x-exact": True},
                                                   "tag": {"enum": ["alphabet"]}}}
        document = {"id": "alphabt", "tag": "alphabt"}
        notes = file_repair.repair_document(schema, document)
        self.assertEqual(document, {"id": "alphabt", "tag": "alphabet"})
        self.assertEqual([(n["step"], n["switch"]) for n in notes], [("close_match", "$.tag")])
        document = {"id": "ALPHABET"}
        file_repair.repair_document(schema, document)
        self.assertEqual(document["id"], "alphabet")

    def test_a_renamed_key_keeps_its_place_and_comments(self):
        schema = {"type": "object", "x-key-aliases": {"kind": "tui"},
                  "properties": {"name": {}, "tui": {}, "type": {}}}
        text = "name: a\n# about the kind\nkind: pi  # trailing\ntype: coder\n"
        document = yaml_subset.loads(text)
        file_repair.repair_document(schema, document)
        self.assertEqual(list(document), ["name", "tui", "type"])
        self.assertEqual(yaml_subset.dumps(document), text.replace("kind: pi", "tui: pi"))
        plain = {"name": "a", "kind": "pi", "type": "coder"}
        file_repair.repair_document(schema, plain)
        self.assertEqual(list(plain), ["name", "tui", "type"])

    def test_keys_are_put_in_the_schema_order_with_comments_kept(self):
        schema = {"type": "object", "properties": {"a": {}, "b": {"type": "object", "properties": {"x": {}, "y": {}}},
                                                   "c": {}}}
        text = "c: 3  # last\nb:\n  # lead\n  y: 2\n  x: 1\nz: 9\na: 1\n"
        document = yaml_subset.loads(text)
        notes = file_repair.repair_document(schema, document)
        self.assertEqual([(n["code"], n["switch"]) for n in notes], [("repaired", "$"), ("repaired", "$.b")])
        # a comment above an entry stays with that entry
        self.assertEqual(yaml_subset.dumps(document), "a: 1\nb:\n  x: 1\n  # lead\n  y: 2\nz: 9\nc: 3  # last\n")
        self.assertEqual(file_repair.repair_document(schema, document), [])
        self.assertEqual({n.get("step") for n in notes}, {"key_order"})

    def test_keys_are_ordered_by_the_branch_the_record_matches(self):
        first = {"type": "object", "required": ["id"], "additionalProperties": False,
                 "properties": {"id": {}, "a": {}, "b": {}}}
        second = {"type": "object", "required": ["name"], "additionalProperties": False,
                  "properties": {"name": {}, "z": {}, "y": {}}}
        schema = {"oneOf": [first, second]}
        document = {"name": "n", "z": 1, "y": 2}
        self.assertEqual(file_repair.repair_document(schema, document), [])
        document = {"y": 2, "name": "n", "z": 1}
        notes = file_repair.repair_document(schema, document)
        self.assertEqual((list(document), len(notes)), (["name", "z", "y"], 1))
        neither = {"zz": 1, "b": 2, "a": 3}
        self.assertEqual(file_repair.repair_document({"oneOf": [first, second], "properties": {"a": {}, "b": {}}},
                                                     neither)[0]["step"], "key_order")
        self.assertEqual(list(neither), ["zz", "a", "b"])

    def test_a_synonym_beside_its_key_is_refused_with_a_remedy(self):
        schema = lite.schema_for("agent-fleet-config", {
            "type": "object", "x-key-aliases": {"extra": "tui"}, "additionalProperties": False,
            "properties": {"tui": {"type": "string"}}})
        with self.assertRaises(FleetError) as caught:
            lite.check(schema, {"schema": 1, "kind": "agent-fleet-config", "tui": "a", "extra": "b"}, "x",
                       "file_invalid")
        self.assertEqual([r["label"] for r in caught.exception.remedies],
                         ["remove one of the keys $.extra and $.tui"])
        with self.assertRaises(FleetError) as caught:
            lite.check(schema, {"schema": 1, "kind": "agent-fleet-config", "stray": "b"}, "x", "file_invalid")
        self.assertEqual(caught.exception.remedies, [])

    def test_a_one_edit_closed_value_is_applied_with_a_close_match_note(self):
        schema = {"type": "object", "properties": {"outcome": {"$ref": "closed-lists#/outcomes"}}}
        document = {"outcome": "updatd"}
        notes = file_repair.repair_document(schema, document)
        self.assertEqual(document, {"outcome": "updated"})
        self.assertEqual([note["step"] for note in notes], ["close_match"])

    def test_an_alias_repair_applies_through_a_closed_list_ref(self):
        schema = {"type": "object",
                  "properties": {"outcome": {"$ref": "closed-lists#/outcomes", "x-aliases": "outcome"}}}
        dictionary = {"version": 1, "values": {"outcome": {"changed": "updated"}}}
        document = {"outcome": "Changed"}
        notes = file_repair.repair_document(schema, document, dictionary)
        self.assertEqual(document, {"outcome": "updated"})
        self.assertEqual([note["step"] for note in notes], ["alias_dictionary"])
