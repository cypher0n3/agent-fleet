"""Tests of deterministic input repair.

Cites owner ruling OQ-05 (repair first, retryable refusals, no guessing), R-OUT-011 (a note with a step token for
each repair), R-OUT-008, R-OUT-009, R-OUT-013.
"""

import unittest
from unittest import mock

from agent_fleet_lib import input_repair as ir
from agent_fleet_lib.errors import FleetError
from agent_fleet_lib.machine_tables import TASK

STATUSES = ("pending", "in_progress", "done", "cancelled")
SPEC = ir.CommandSpec(
    "set",
    (ir.Field("task_id", required=True),
     ir.Field("status", allowed=STATUSES, alias_domain="task_status"),
     ir.Field("priority", default="normal"),
     ir.Field("note")),
    synonyms={"id": "task_id", "state": "status"},
)


def steps(result):
    """Return the step tokens of the notes of a repair."""
    return [n["step"] for n in result.notes]


class KeyRepairTests(unittest.TestCase):
    """Keys."""

    def test_clean_input_changes_nothing_but_the_default(self):
        result = ir.repair(SPEC, {"task_id": 3, "status": "done", "priority": "high"})
        self.assertEqual(result.arguments, {"task_id": 3, "status": "done", "priority": "high"})
        self.assertEqual(result.notes, [])

    def test_case_and_separator_fold(self):
        result = ir.repair(SPEC, {"TASK_ID": 3, "Priority": "p"})
        self.assertEqual(result.arguments, {"task_id": 3, "priority": "p"})
        self.assertEqual(steps(result), ["case_fold", "case_fold"])
        result = ir.repair(SPEC, {"task-id": 3, "Task Id": None})
        self.assertEqual(steps(result), ["separator_fold", "separator_fold", "null_stripped", "default_filled"])

    def test_key_synonym(self):
        result = ir.repair(SPEC, {"id": 3, "STATE": "done"})
        self.assertEqual(result.arguments["task_id"], 3)
        self.assertEqual(result.arguments["status"], "done")
        self.assertEqual(steps(result), ["key_synonym", "key_synonym", "default_filled"])
        self.assertEqual(result.notes[0], {"code": "repaired", "step": "key_synonym", "switch": "id",
                                           "from": "id", "to": "task_id"})

    def test_unknown_keys_and_nulls_are_stripped_with_a_note(self):
        result = ir.repair(SPEC, {"task_id": 1, "color": "red", "note": None})
        self.assertEqual(result.arguments, {"task_id": 1, "priority": "normal"})
        self.assertEqual([(n["code"], n["step"], n["switch"]) for n in result.notes],
                         [("dropped", "unknown_key_stripped", "color"), ("dropped", "null_stripped", "note"),
                          ("defaulted", "default_filled", "priority")])

    def test_the_canonical_key_wins_over_a_synonym_in_either_order(self):
        for arguments in ({"task_id": 1, "ID": 2}, {"ID": 2, "task_id": 1}):
            result = ir.repair(SPEC, arguments)
            self.assertEqual(result.arguments["task_id"], 1)
            dropped = [n for n in result.notes if n["code"] == "dropped"]
            self.assertEqual([(n["switch"], n["step"]) for n in dropped], [("ID", "key_synonym")])
        result = ir.repair(SPEC, {"task_id": 1, "id": 2})
        self.assertEqual(result.arguments["task_id"], 1)

    def test_two_synonyms_for_one_field_are_refused(self):
        with self.assertRaises(FleetError) as caught:
            ir.repair(SPEC, {"Id": 1, "ID": 2})
        record = caught.exception.record()
        self.assertEqual((record["code"], record["retryable"], record["conflict"]),
                         ("input_unrecognized", True, ["ID", "Id"]))

    def test_punctuation_and_wrappers_are_stripped_from_keys_and_values(self):
        result = ir.repair(SPEC, {"`task_id`:": 1, "**state**": ' "Done." ', "(note)": "x"})
        self.assertEqual(result.arguments, {"task_id": 1, "status": "done", "note": "x", "priority": "normal"})
        self.assertEqual([(n["switch"], n["step"]) for n in result.notes],
                         [("`task_id`:", "punctuation_strip"), ("**state**", "key_synonym"),
                          ("(note)", "punctuation_strip"), ("status", "case_fold"), ("priority", "default_filled")])
        self.assertEqual(ir.repair(SPEC, {"task_id": 1, "status": "`done`"}).notes[0]["step"], "punctuation_strip")
        self.assertEqual(ir.strip_wrappers(" <`Done`>; "), "Done")


class ValueRepairTests(unittest.TestCase):
    """Values of a closed list."""

    def repaired(self, value):
        """Return the status after repair, and the steps used."""
        result = ir.repair(SPEC, {"task_id": 1, "status": value})
        return result.arguments["status"], steps(result)

    def test_each_step(self):
        self.assertEqual(self.repaired("done"), ("done", ["default_filled"]))
        self.assertEqual(self.repaired("DONE"), ("done", ["case_fold", "default_filled"]))
        self.assertEqual(self.repaired("In-Progress"), ("in_progress", ["separator_fold", "default_filled"]))
        self.assertEqual(self.repaired("in progress"), ("in_progress", ["separator_fold", "default_filled"]))
        self.assertEqual(self.repaired("WIP"), ("in_progress", ["alias_dictionary", "default_filled"]))
        self.assertEqual(self.repaired("Canceled"), ("cancelled", ["alias_dictionary", "default_filled"]))

    def test_the_note_records_the_old_and_new_value(self):
        result = ir.repair(SPEC, {"task_id": 1, "status": "Todo", "priority": "x"})
        self.assertEqual(result.notes, [{"code": "repaired", "step": "alias_dictionary", "switch": "status",
                                         "from": "Todo", "to": "pending"}])

    def test_no_guessing(self):
        for value in ("finished", "", 3, ["done"]):
            with self.subTest(value=value), self.assertRaises(FleetError) as caught:
                ir.repair(SPEC, {"task_id": 1, "status": value})
            record = caught.exception.record()
            self.assertEqual((record["code"], record["retryable"]), ("input_unrecognized", True))
            self.assertEqual(record["subject"], "status")
            self.assertEqual(record["candidates"], list(STATUSES))
            self.assertEqual(record["steps_tried"], ir.VALUE_STEPS)
            self.assertEqual(caught.exception.exit_code, 10)

    def test_an_alias_that_leaves_the_list_is_not_used(self):
        dictionary = {"version": 1, "values": {"task_status": {"gone": "vanished"}}}
        with self.assertRaises(FleetError):
            ir.repair(SPEC, {"task_id": 1, "status": "gone"}, dictionary)
        other = ir.CommandSpec("x", (ir.Field("status", allowed=STATUSES),))
        with self.assertRaises(FleetError):
            ir.repair(other, {"status": "wip"})

    def test_candidates_are_bounded(self):
        many = tuple(f"v{n}" for n in range(20))
        spec = ir.CommandSpec("x", (ir.Field("kind", allowed=many),))
        with self.assertRaises(FleetError) as caught:
            ir.repair(spec, {"kind": "v"})
        record = caught.exception.record()
        self.assertEqual(len(record["candidates"]), ir.MAX_CANDIDATES)
        self.assertEqual(record["remedies"][0]["label"], "correct the input and run the command again")


class DefaultAndRequiredTests(unittest.TestCase):
    """Missing keys."""

    def test_a_declared_default_fills_a_missing_key_with_a_note(self):
        result = ir.repair(SPEC, {"task_id": 1})
        self.assertEqual(result.arguments, {"task_id": 1, "priority": "normal"})
        self.assertEqual(result.notes, [{"code": "defaulted", "step": "default_filled", "switch": "priority",
                                         "from": None, "to": "normal"}])

    def test_a_required_key_without_a_default_is_refused_not_guessed(self):
        with self.assertRaises(FleetError) as caught:
            ir.repair(SPEC, {"status": "done"})
        record = caught.exception.record()
        self.assertEqual((record["code"], record["subject"], record["steps_tried"]),
                         ("input_unrecognized", "task_id", ir.KEY_STEPS))
        self.assertNotIn("candidates", record)

    def test_a_null_required_key_counts_as_missing(self):
        with self.assertRaises(FleetError):
            ir.repair(SPEC, {"task_id": None})

    def test_a_missing_optional_key_without_a_default_stays_missing(self):
        self.assertNotIn("note", ir.repair(SPEC, {"task_id": 1}).arguments)

    def test_no_default_is_invented(self):
        self.assertNotIn("status", ir.repair(SPEC, {"task_id": 1}).arguments)


class DictionaryTests(unittest.TestCase):
    """The versioned alias dictionary."""

    def test_the_shipped_dictionary_is_versioned_and_folded(self):
        self.assertIsInstance(ir.DICTIONARY["version"], int)
        for aliases in ir.DICTIONARY["values"].values():
            for alias, value in aliases.items():
                self.assertEqual(alias, ir.fold(alias))
                self.assertEqual(value, ir.fold(value))

    def test_its_status_aliases_land_on_the_task_states(self):
        for value in ir.DICTIONARY["values"]["task_status"].values():
            self.assertTrue(TASK.known(value), value)

    def test_a_bad_dictionary_is_refused(self):
        for data in ({"version": "1", "values": {}}, {"version": 1, "values": {"d": {"Bad": "x"}}}):
            with self.subTest(data=data), mock.patch.object(ir, "load_asset", return_value=data):
                with self.assertRaises(ValueError):
                    ir.load_dictionary()

    def test_a_synonym_must_be_folded_and_name_a_field(self):
        for synonyms in ({"Id": "a"}, {"id": "missing"}):
            with self.subTest(synonyms=synonyms), self.assertRaises(ValueError):
                ir.CommandSpec("x", (ir.Field("a"),), synonyms)

    def test_fold(self):
        self.assertEqual(ir.fold("  In-Progress Now "), "in_progress_now")


class CloseMatchTests(unittest.TestCase):
    """A value or switch one edit from exactly one allowed name is applied, with a note (Q-DYM, Q-DYM-2)."""

    SPEC = ir.CommandSpec("run", (
        ir.Field("status", allowed=("pending", "done", "cancelled"), default="pending"),
        ir.Field("mode", allowed=("full", "fast"), exact=True, default="full"),
        ir.Field("dry_run", default=False), ir.Field("force", default=False, exact=True),
        ir.Field("target", exact=True)), changes=True)

    def repaired(self, arguments):
        """Return the repaired arguments and the (step, from, to) of each repair but a default."""
        result = ir.repair(self.SPEC, arguments)
        shown = [(n["step"], n["from"], n["to"]) for n in result.notes if n["step"] != "default_filled"]
        return result.arguments, shown

    def test_each_kind_of_edit_is_applied_to_a_value(self):
        for typo in ("pendng", "pendding", "pendinq", "pedning"):
            with self.subTest(typo=typo):
                arguments, notes = self.repaired({"status": typo})
                self.assertEqual(arguments["status"], "pending")
                self.assertEqual(notes[-1][0], "close_match")

    def test_case_and_separator_fold_compare_both_sides(self):
        spec = ir.CommandSpec("x", (ir.Field("level", allowed=("High-Risk", "low")),
                                    ir.Field("Mixed_Key", default=0)))
        result = ir.repair(spec, {"level": "high risk", "mixed-key": 1})
        self.assertEqual(result.arguments, {"level": "High-Risk", "Mixed_Key": 1})
        self.assertEqual([n["step"] for n in result.notes], ["separator_fold", "separator_fold"])

    def test_a_switch_name_is_never_corrected_only_offered(self):
        with self.assertRaises(FleetError) as caught:
            self.repaired({"dry-rn": True})
        self.assertEqual((caught.exception.code, caught.exception.candidates[0]), ("unknown_switch", "dry_run"))

    def test_a_short_value_two_edits_or_an_exact_field_is_only_a_candidate(self):
        with self.assertRaises(FleetError) as caught:
            self.repaired({"status": "doen"})
        self.assertEqual(caught.exception.candidates, ["done"])
        with self.assertRaises(FleetError) as caught:
            self.repaired({"status": "pnedign"})
        self.assertEqual(caught.exception.candidates, ["pending"])
        with self.assertRaises(FleetError) as caught:
            self.repaired({"mode": "fulll"})
        self.assertEqual(caught.exception.candidates, ["full"])

    def test_two_names_one_edit_away_are_not_resolved(self):
        spec = ir.CommandSpec("x", (ir.Field("level", allowed=("alpha1", "alpha2")),))
        with self.assertRaises(FleetError) as caught:
            ir.repair(spec, {"level": "alpha3"})
        self.assertEqual(caught.exception.candidates, ["alpha1", "alpha2"])

    def test_candidates_are_the_close_ones_else_the_whole_short_list_else_none(self):
        self.assertEqual(ir.candidates_for("zzz", ["b", "a"]), ["b", "a"])
        self.assertEqual(ir.candidates_for("zzz", [f"v{n}" for n in range(13)]), [])
        self.assertEqual(len(ir.candidates_for("v", [f"v{n}" for n in range(13)])), ir.MAX_CANDIDATES)


class ChangingCommandTests(unittest.TestCase):
    """A command that changes something refuses an unknown key; a read-only one strips it (ruling BR-02)."""

    def test_an_unknown_key_is_refused_with_candidates_by_a_changing_command(self):
        spec = ir.CommandSpec("add", (ir.Field("title"), ir.Field("kind")), changes=True)
        with self.assertRaises(FleetError) as caught:
            ir.repair(spec, {"title": "t", "colour": "red"})
        self.assertEqual((caught.exception.code, caught.exception.exit_code, caught.exception.retryable),
                         ("unknown_switch", 2, True))
        self.assertEqual(caught.exception.subject, "colour")
        self.assertEqual(caught.exception.candidates, ["kind", "title"])
        with self.assertRaises(FleetError) as close:
            ir.repair(spec, {"ttle": "t"})
        self.assertEqual(close.exception.candidates, ["title"])
        self.assertEqual(ir.repair(spec, {"Title": "t"}).arguments, {"title": "t"})

    def test_a_read_only_command_strips_it_with_a_note(self):
        spec = ir.CommandSpec("show", (ir.Field("title"),))
        repaired = ir.repair(spec, {"title": "t", "colour": "red"})
        self.assertEqual(repaired.arguments, {"title": "t"})
        self.assertEqual([n["step"] for n in repaired.notes], ["unknown_key_stripped"])
