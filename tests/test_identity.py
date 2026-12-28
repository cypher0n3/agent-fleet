"""Tests of addresses and identity records.

Cites R-FMT-018, R-FMT-019, R-FMT-020, R-FMT-028, R-FMT-032, R-FMT-033, R-FMT-034.
"""

import tempfile
import unittest
from pathlib import Path

from agent_fleet_lib import file_repair, identity
from agent_fleet_lib.errors import FleetError

TYPES = identity.agent_types(lambda: ["coder", "researcher"])


class AddressTests(unittest.TestCase):
    """name@fleet strings."""

    def test_format_parse_resolve(self):
        self.assertEqual(identity.format_address("worker1", "alpha"), "worker1@alpha")
        self.assertEqual(identity.parse_address("worker1@alpha"), ("worker1", "alpha"))
        self.assertEqual(identity.resolve("worker1", "alpha"), "worker1@alpha")
        self.assertEqual(identity.resolve("worker1@beta", "alpha"), "worker1@beta")
        self.assertEqual(identity.resolve("operator@alpha", None), "operator@alpha")

    def test_bad_input(self):
        for call in (lambda: identity.parse_address("nofleet"), lambda: identity.parse_address("Bad@x"),
                     lambda: identity.parse_address("a@"), lambda: identity.check_name(3),
                     lambda: identity.format_address("a", "B")):
            with self.assertRaises(FleetError) as caught:
                call()
            self.assertEqual(caught.exception.code, "identity_invalid")

    def test_a_bare_name_without_a_fleet_is_a_usage_error(self):
        with self.assertRaises(FleetError) as caught:
            identity.resolve("worker1", None)
        self.assertEqual((caught.exception.code, caught.exception.exit_code), ("usage", 2))

    def test_reserved_names(self):
        for name in ("operator", "operator-2", "Operator", "fleet-monitor", "Fleet_Monitor", "fleet monitor",
                     "OPERATOR_X"):
            with self.subTest(name=name):
                self.assertTrue(identity.is_reserved(name))
        self.assertFalse(identity.is_reserved("worker1"))
        self.assertEqual(identity.check_agent_name("worker1"), "worker1")
        with self.assertRaises(FleetError) as caught:
            identity.check_agent_name("operator-x")
        self.assertEqual(caught.exception.code, "reserved_name")
        self.assertEqual(identity.format_address("operator", "alpha"), "operator@alpha")


class IdentityTests(unittest.TestCase):
    """Identity records and the agent type list."""

    def test_types_include_human_and_lane(self):
        self.assertEqual(TYPES, {"coder", "researcher", "human", "lane", "captain", "admiral", "watcher"})

    def test_record_round_trip(self):
        who = identity.make_identity("worker1", "alpha", "coder", TYPES, "pi")
        self.assertEqual(who.record(), {"name": "worker1", "fleet": "alpha", "type": "coder", "tui": "pi"})
        self.assertEqual(who.address, "worker1@alpha")
        self.assertEqual(identity.from_record(who.record(), TYPES), who)
        plain = identity.make_identity("operator", "alpha", "human", TYPES)
        self.assertEqual(plain.record(), {"name": "operator", "fleet": "alpha", "type": "human"})

    def test_a_stored_kind_is_repaired_to_tui_and_both_keys_are_left_alone(self):
        record = {"name": "worker1", "fleet": "alpha", "type": "coder", "kind": "pi"}
        notes = file_repair.repair_document(identity.RECORD_SCHEMA, record)
        self.assertEqual(identity.from_record(record, TYPES).tui, "pi")
        self.assertEqual([(n["step"], n["from"], n["to"]) for n in notes], [("key_synonym", "kind", "tui")])
        both = {"name": "worker1", "fleet": "alpha", "type": "coder", "kind": "pi", "tui": "pi"}
        self.assertEqual([n for n in file_repair.repair_document(identity.RECORD_SCHEMA, both) if "step" in n], [])
        self.assertIn("kind", both)

    def test_from_record_forwards_the_notes_and_leaves_the_record_alone(self):
        record = {"name": "worker1", "fleet": "alpha", "type": "coder", "kind": "pi"}
        notes = []
        self.assertEqual(identity.from_record(record, TYPES, notes).tui, "pi")
        self.assertEqual([n["step"] for n in notes], ["key_synonym"])
        self.assertIn("kind", record)
        self.assertEqual(identity.from_record(record, TYPES).tui, "pi")
        with self.assertRaises(FleetError):
            identity.from_record("worker1", TYPES)

    def test_refusals(self):
        with self.assertRaises(FleetError) as caught:
            identity.make_identity("worker1", "alpha", "worker1", TYPES)
        self.assertEqual(caught.exception.code, "agent_type_unknown")
        with self.assertRaises(FleetError):
            identity.make_identity("worker1", "alpha", "coder", TYPES, "Bad Kind")
        for record in ("worker1@alpha", {"name": "a"}, {"name": "a", "fleet": "f", "type": "coder", "extra": 1}):
            with self.subTest(record=record), self.assertRaises(FleetError):
                identity.from_record(record, TYPES)

    def test_type_source_is_the_definitions_folder(self):
        with tempfile.TemporaryDirectory() as tmp:
            skills = Path(tmp) / "skills"
            self.assertEqual(identity.definitions_folder(skills), Path(tmp) / "agent_sources")
            self.assertEqual(identity.definitions_folder(skills, "/else"), Path("/else"))
            folder = Path(tmp) / "agent_sources"
            with self.assertRaises(FleetError) as caught:
                identity.definitions_source(folder)()
            self.assertEqual(caught.exception.code, "agent_types_unavailable")
            folder.mkdir()
            definition = "---\nschema: 1\nname: {}\n---\nbody\n"
            (folder / "reviewer.md").write_text(definition.format("reviewer"))
            (folder / "coder.md").write_text(definition.format("coder"))
            (folder / "notes.txt").write_text(definition.format("notes"))
            (folder / "other.md").write_text(definition.format("different"))
            (folder / "broken.md").write_text("---\nname: [\n---\n")
            (folder / "list.md").write_text("---\n- a\n---\n")
            (folder / "README.md").write_text("# Agent Index\n\nEach file is one agent.\n")
            (folder / "empty.md").write_text("")
            (folder / "nameless.md").write_text("---\nschema: 1\n---\nbody\n")
            (folder / "unclosed.md").write_text("---\nschema: 1\nbody\n")
            (folder / "blank.md").write_text("---\nname:\n---\n")
            skipped = []
            self.assertEqual(identity.definitions_source(folder, skipped)(), ["coder", "reviewer"])
            self.assertEqual([(n["code"], Path(n["file"]).name) for n in skipped],
                             [("source_ignored", name) for name in ("blank.md", "nameless.md", "other.md")])
            self.assertEqual(identity.definitions_source(folder)(), ["coder", "reviewer"])
            self.assertEqual(identity.agent_types(identity.definitions_source(folder)),
                             {"coder", "reviewer", "human", "lane", "captain", "admiral", "watcher"})
