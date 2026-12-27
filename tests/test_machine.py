"""Tests of the state-machine framework and the shipped tables.

Cites R-STATE-001 to R-STATE-006, R-STATE-015, R-STATE-023, R-STATE-024, R-STATE-044 to R-STATE-047,
R-STATE-053 to R-STATE-055, R-STATE-030, R-STATE-032.
"""

import unittest

from agent_fleet_lib import machine_tables as tables
from agent_fleet_lib.errors import FleetError
from agent_fleet_lib.machine import ABSENT, Machine, MachineDefinitionError, Transition, rule


def small():
    """A three-state machine with a guarded exit from its final state."""
    return Machine("small", ("a", "b", "c"), ("c",),
                   [rule(ABSENT, "a", "create"), rule("a", ("b", "c"), "go"), rule("b", "a", "back"),
                    rule("b", "c", "end"), rule("c", "a", "reopen", guarded=True)],
                   waiting={"b": "someone acts"})


class FrameworkTests(unittest.TestCase):
    """Closed states and transitions."""

    def test_allowed_and_check(self):
        machine = small()
        self.assertEqual(machine.allowed("a"), ("b", "c"))
        self.assertEqual(machine.allowed("c"), ())
        self.assertEqual(machine.check("a", "b"), Transition("a", "b", "go", False))
        self.assertTrue(machine.known("a"))
        self.assertFalse(machine.known("z"))

    def test_refusal_names_current_requested_and_allowed(self):
        machine = small()
        with self.assertRaises(FleetError) as caught:
            machine.check("a", "a", subject={"kind": "x", "id": 1})
        error = caught.exception
        self.assertEqual((error.code, error.exit_code, error.retryable), ("transition_refused", 10, True))
        record = error.record()
        self.assertEqual((record["current"], record["requested"], record["allowed"]), ("a", "a", ["b", "c"]))
        self.assertEqual(record["subject"], {"kind": "x", "id": 1})
        self.assertNotIn("guarded", record)

    def test_guarded_transition_needs_its_guard(self):
        machine = small()
        with self.assertRaises(FleetError) as caught:
            machine.check("c", "a")
        self.assertEqual(caught.exception.record()["guarded"], ["a"])
        self.assertEqual(caught.exception.record()["allowed"], [])
        with self.assertRaises(FleetError):
            machine.check("c", "a", guard="other")
        self.assertEqual(machine.check("c", "a", guard="reopen").event, "reopen")

    def test_unknown_stored_state_is_an_error_not_a_default(self):
        machine = small()
        for value in ("z", None):
            with self.assertRaises(FleetError) as caught:
                machine.check(value, "a", subject="/f#1")
            record = caught.exception.record()
            self.assertEqual((record["code"], record["value"], record["allowed"]),
                             ("state_unknown_value", value, ["a", "b", "c"]))
        self.assertEqual(machine.require_known("a"), "a")

    def test_transition_changes_only_on_success(self):
        machine = small()
        item = {"status": "a"}
        self.assertEqual(machine.transition(item, "b", field="status").event, "go")
        self.assertEqual(item, {"status": "b"})
        with self.assertRaises(FleetError):
            machine.transition(item, "b", field="status")
        self.assertEqual(item, {"status": "b"})
        self.assertEqual(machine.transition({"state": "c"}, "a", guard="reopen").target, "a")

    def test_entry(self):
        machine = small()
        self.assertEqual(machine.enter("create"), "a")
        with self.assertRaises(FleetError) as caught:
            machine.enter("nope")
        self.assertEqual(caught.exception.record()["current"], "absent")

    def test_wildcards(self):
        machine = Machine("any", ("x", "y"), (), [rule("*", "*", "read")])
        self.assertEqual(machine.allowed("x"), ("x", "y"))

    def test_definition_defects(self):
        cases = {
            "duplicate state": lambda: Machine("m", ("a", "a"), (), []),
            "final not a state": lambda: Machine("m", ("a",), ("z",), []),
            "waiting final": lambda: Machine("m", ("a", "b"), ("b",), [rule("a", "b", "e")], waiting={"b": "x"}),
            "rule outside table": lambda: Machine("m", ("a", "b"), ("b",), [rule("a", "z", "e")]),
            "entry outside table": lambda: Machine("m", ("a", "b"), ("b",),
                                                   [rule("a", "b", "e"), rule(ABSENT, "z", "make")]),
            "final with a way out": lambda: Machine("m", ("a", "b"), ("a", "b"), [rule("a", "b", "e")]),
            "no way out": lambda: Machine("m", ("a", "b"), (), [rule("a", "b", "e")]),
            "self loop is not a way out": lambda: Machine("m", ("a", "b"), ("b",), [rule("a", "a", "e")]),
        }
        for name, build in cases.items():
            with self.subTest(name=name), self.assertRaises(MachineDefinitionError):
                build()


class TableTests(unittest.TestCase):
    """The tables, checked against the requirements' wording independently of the published lists."""

    def test_task_transitions_follow_r_state_054(self):
        task = tables.TASK
        self.assertEqual(task.allowed("pending"), ("blocked", "cancelled", "done", "duplicate", "in_progress",
                                                   "superseded"))
        self.assertEqual(task.allowed("in_progress"), ("blocked", "cancelled", "done", "duplicate", "in_review",
                                                       "pending", "superseded"))
        self.assertEqual(task.allowed("blocked"), ("cancelled", "duplicate", "in_progress", "pending", "superseded"))
        self.assertEqual(task.allowed("in_review"), ("done", "in_progress"))
        for final in ("done", "cancelled", "superseded", "duplicate"):
            self.assertEqual(task.allowed(final), ())
            self.assertEqual(task.check(final, "pending", guard="reopen").event, "reopen")
        with self.assertRaises(FleetError):
            task.check("blocked", "done")
        self.assertEqual(task.final, {"done", "cancelled", "superseded", "duplicate"})

    def test_card_transitions_follow_r_state_024(self):
        card = tables.CARD
        self.assertEqual(card.allowed("open"), ("answered", "deferred", "duplicate", "interim", "superseded",
                                                "withdrawn"))
        self.assertEqual(card.allowed("interim"), ("answered", "duplicate", "superseded", "withdrawn"))
        self.assertEqual(card.allowed("deferred"), ("answered", "open", "superseded", "withdrawn"))
        self.assertEqual(card.allowed("answered"), ())
        self.assertEqual(card.check("answered", "superseded", guard="superseded").target, "superseded")
        for closed, target in (("answered", "open"), ("withdrawn", "open"), ("superseded", "open"),
                               ("duplicate", "open"), ("answered", "superseded")):
            with self.assertRaises(FleetError):  # OQ-13: answered is final; a reopen no longer exists
                card.check(closed, target)
        self.assertEqual(card.final, {"answered", "withdrawn", "superseded", "duplicate"})

    def test_backend_statuses_follow_r_state_044_to_047(self):
        backend = tables.BACKEND
        self.assertEqual(backend.states, ("available", "reserved", "away", "suspect"))
        self.assertEqual(backend.check("suspect", "available").event, "health_check_passed")
        self.assertEqual(backend.allowed("suspect"), ("available", "suspect"))
        self.assertEqual(backend.check("away", "away").event, "reported_away_again")
        self.assertEqual(set(backend.waiting), {"away", "suspect"})

    def test_uncertain_wake(self):
        wake = tables.WAKE_RECORD
        self.assertEqual(wake.enter("send_ambiguous"), "ambiguous")
        self.assertEqual(wake.final, {"acknowledged", "abandoned"})
        self.assertEqual(wake.allowed("superseded"), ("abandoned", "acknowledged"))

    def test_seat_lock_and_grant(self):
        self.assertEqual(tables.SEAT_STATE.allowed("working"), ("blocked", "ready", "unknown", "working"))
        self.assertEqual(tables.LOCK.check("breaking", "held").event, "breaker_acquires")
        self.assertEqual(tables.GRANT.final, {"expired", "revoked"})
        self.assertEqual(tables.GRANT.allowed("granted"), ("expired", "revoked", "started"))

    def test_every_published_machine_is_registered(self):
        self.assertEqual(len(tables.PUBLISHED), 11)
