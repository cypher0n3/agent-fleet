"""Tests of the decision log's schema file.

Cites R-FMT-024 (one schema per file type), R-FMT-025 (`schema` and `kind` are required constants), R-STATE-006
and R-STATE-007 (the status list is the card machine's), R-FMT-029 (typed references and evidence places use the
shared closed lists), OQ-14 (`type` has three values, there is no `kind`, `blocking` is a boolean), OQ-13 (the
`supersedes` link).
"""

import unittest

from agent_fleet_lib import closed_lists, schema_lite
from agent_fleet_lib.file_kinds import SCHEMA_VERSIONS

from .support import load

store, states = load("store"), load("states")
CARD = store.SCHEMA.root["properties"]["cards"]["items"]["properties"]


class SchemaTests(unittest.TestCase):
    """What the schema file says."""

    def test_the_whole_file_is_described_with_the_header_as_required_constants(self):
        root = store.SCHEMA.root
        self.assertEqual((root["properties"]["schema"], root["properties"]["kind"]),
                         ({"const": SCHEMA_VERSIONS["agent-fleet-decision-log"]},
                          {"const": "agent-fleet-decision-log"}))
        self.assertEqual(root["required"][:2], ["schema", "kind"])

    def test_the_status_list_is_the_card_machines(self):
        self.assertEqual(CARD["status"]["enum"], list(states.STATUSES))

    def test_type_has_three_values_and_there_is_no_kind(self):
        self.assertEqual(CARD["type"]["enum"], ["decision", "question", "note"])
        self.assertNotIn("kind", CARD)
        self.assertEqual((CARD["blocking"]["type"], CARD["blocking"]["default"]), ("boolean", False))
        self.assertIn("supersedes", CARD)
        self.assertNotIn("revisions", CARD)

    def test_closed_lists_are_referenced_and_not_copied(self):
        refs = {CARD["blocks"]["items"]["properties"]["kind"]["$ref"],
                CARD["answer"]["properties"]["evidence"]["properties"]["where"]["properties"]["kind"]["$ref"]}
        self.assertEqual(refs, {"closed-lists#/card_ref_kinds", "closed-lists#/evidence_kinds"})
        for name in ("card_ref_kinds", "evidence_kinds"):
            self.assertIn(name, closed_lists.ALL)

    def test_a_closed_value_outside_the_list_is_named_by_the_check(self):
        errors = schema_lite.iter_errors({"kind": "bogus", "id": "x"}, CARD["blocks"]["items"])
        self.assertEqual([item["problem"] for item in errors], ["not_in_list"])
