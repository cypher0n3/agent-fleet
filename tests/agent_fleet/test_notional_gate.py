"""Tests of the notional work gate: its eight rules, in order, and the facts it stores.

Cites R-FLEET-046, R-FLEET-056 to R-FLEET-058, R-FLEET-099, R-FLEET-100, R-FLEET-105, R-FLEET-115, R-FLEET-188,
R-FLEET-202, OQ-17c, OQ-17g, R-STATE-026.
"""

import unittest
from dataclasses import dataclass, field
from datetime import timedelta

from .budget_support import (START, BudgetCase, budget_policy, budget_records, instant, notional_gate as gate,
                             owned_state, reading)

HOUR = timedelta(hours=1)
SMALL = gate.Seat("w1", "claude", "small", "high", "main")
WORDS = {"text": "operator", "date": "2026-12-27"}


def ok_reading(used=30, at=START):
    """Return a reading late in a week window: 100 hours in, so the mark is 59.5."""
    return reading(used=used, start=at - 100 * HOUR, resets=at + 68 * HOUR, read_at=at)


def task(name="w1", status="in_progress", tags=("notional", "budget:main")):
    """Return a board task of a seat."""
    return {"id": f"t-{name}", "status": status, "tags": list(tags), "assignee": name}


@dataclass
class World:
    """What the gate asks of the outside, which a test changes: the meter, the board, the backend, the overrides."""

    meter: tuple = field(default_factory=lambda: (ok_reading(), None))
    tasks: list = field(default_factory=list)
    events: list = field(default_factory=list)
    local: set = field(default_factory=set)
    backend: object = lambda seat: None
    overrides: dict = field(default_factory=dict)


class GateCase(BudgetCase):
    """A gate over the test's policy, records, state file, and meter."""

    def setUp(self):
        super().setUp()
        self.budget, _ = budget_policy.load(self.dir / "config" / "agent-fleet" / "fleets" / "qm" / "policy.yaml")
        self.make_state()
        self.path = self.dir / "state" / "quartermaster" / "budget-records.yaml"
        self.writer = budget_records.Writer(self.path, budget_records.Roles("qm"), self.budget, {}, None)
        self.world = World()

    def add(self, kind, pool="main", value=None, **fields):
        """Add a budget record."""
        extra = budget_records.Extra(**{key: fields.pop(key) for key in ("due", "day") if key in fields})
        request = budget_records.Request(kind, self.budget.pool(pool), value, fields.pop("scope", {}),
                                         fields.pop("until", None), WORDS, extra)
        return budget_records.add(self.writer, request, self.now, [])[0]

    def decide(self, seat=SMALL):
        """Run the gate."""
        records = budget_records.load(self.path) if self.path.exists() else []
        outside = gate.Outside(self.world.backend, lambda pool: self.world.meter, lambda: list(self.world.tasks),
                               lambda name: name in self.world.local)
        sources = gate.Sources(self.budget, records, "qm", self.world.overrides)
        return gate.decide(gate.Gate(sources, outside, self.state, lambda event, data: self.world.events.append(
            (event, data)), self.clock), seat)

    def notional(self):
        """Return the stored notional state of the main pool."""
        return self.state_body()["notional"].get("main")


class RuleTests(GateCase):
    """The rules in order."""

    def test_a_local_seat_gets_the_backends_answer(self):
        self.world.backend = lambda seat: (True, "local is fine")
        self.assertEqual(self.decide(), {"allowed": True, "reason": "local is fine"})
        self.world.backend = lambda seat: (False, "no local backend")
        self.assertFalse(self.decide()["allowed"])

    def test_a_cloud_seat_must_name_a_declared_pool(self):
        for pool in (None, "nope"):
            answer = self.decide(gate.Seat("w1", "claude", "small", "high", pool))
            self.assertFalse(answer["allowed"])
            self.assertEqual(answer["candidates"], ["main", "paid", "plain"])

    def test_a_hold_denies_by_scope(self):
        hold = self.add("hold", scope={"agent": "w1"})
        answer = self.decide()
        self.assertEqual((answer["allowed"], answer["pool"]), (False, "main"))
        self.assertIn(hold["id"], answer["reason"])
        self.assertIn("standing", answer["reason"])
        self.assertTrue(self.decide(gate.Seat("w2", "claude", "small", "high", "main"))["allowed"])

    def test_a_timed_hold_names_its_end(self):
        self.add("hold", until=START + HOUR)
        self.assertIn(instant(START + HOUR), self.decide()["reason"])

    def test_allowed_models_deny_the_rest(self):
        self.budget = budget_policy.parse({"pools": [{
            "name": "main", "meter": {"command": ["m"]}, "window_hours": 168,
            "allowed_models": [{"model": "small", "efforts": ["high"]}, {"model": "tiny"}],
            "allowance": {"cheap_models": [{"model": "small"}]}}]})
        self.assertTrue(self.decide()["allowed"])
        self.assertFalse(self.decide(gate.Seat("w1", "claude", "small", "low", "main"))["allowed"])
        self.assertIn("allows only", self.decide(gate.Seat("w1", "claude", "big", "high", "main"))["reason"])
        self.assertTrue(gate.model_allowed(self.budget.pool("main"), "tiny", "any"))

    def test_without_a_grant_a_money_pool_a_bare_pool_and_an_amount_pool_deny(self):
        for name, text in (("paid", "money pool"), ("plain", "no allowance")):
            answer = self.decide(gate.Seat("w1", "claude", "small", "high", name))
            self.assertIn(text, answer["reason"])
            self.assertEqual(answer["grant_command"], f"fleet-budget add grant {name} <AMOUNT> --until <TIME> "
                                                      "--quartermaster-call")
        amount = budget_policy.parse({"pools": [{"name": "a", "unit": "amount", "meter": {"command": ["m"]},
                                                 "allowance": {"cheap_models": [{"model": "small"}]}}]})
        self.budget = amount
        self.assertIn("no allowance", self.decide(gate.Seat("w1", "claude", "small", "high", "a"))["reason"])

    def test_quiet_hours_deny_without_a_grant(self):
        self.budget = budget_policy.parse({"quiet_hours": {"start": "09:00", "end": "11:00"}, "pools": [{
            "name": "main", "meter": {"command": ["m"]}, "window_hours": 168,
            "allowance": {"cheap_models": [{"model": "small"}]}}]})
        self.assertIn("quiet hours", self.decide()["reason"])
        self.add("grant", value=20, until=START + 5 * HOUR)
        self.assertTrue(self.decide()["allowed"])

    def test_an_unreadable_meter_opens_nothing(self):
        down = {"read_at": instant(START), "result": "unreadable", "dry_run": False, "error": "command_timeout"}
        self.world.meter = (down, "slow")
        answer = self.decide()
        self.assertFalse(answer["allowed"])
        self.assertIn("command_timeout", answer["reason"])

    def test_the_model_must_be_cheap(self):
        self.assertFalse(self.decide(gate.Seat("w1", "claude", "big", "high", "main"))["allowed"])
        self.assertFalse(self.decide(gate.Seat("w1", "claude", "tiny", "high", "main"))["allowed"])
        self.assertTrue(self.decide(gate.Seat("w1", "claude", "tiny", "low", "main"))["allowed"])

    def test_the_fleet_override_narrows_the_cheap_models(self):
        self.world.overrides = {"main": {"cheap_models": [{"model": "tiny", "effort": "low"}]}}
        self.assertFalse(self.decide()["allowed"])


class LineTests(GateCase):
    """The line a pool's usage must stay under."""

    def test_the_pace_line_is_the_mark_less_the_reserve_of_what_is_left(self):
        answer = self.decide()
        self.assertEqual((answer["allowed"], answer["reason"], answer["used"], answer["line"], answer["pool"]),
                         (True, "within the allowance", 30, 52.52, "main"))
        self.assertIsNone(answer["cost_hint"])
        self.world.meter = (ok_reading(56), None)
        self.assertIn("at or past the line", self.decide()["reason"])

    def test_over_pace_denies_first(self):
        self.world.meter = (ok_reading(70), None)
        self.assertIn("over pace", self.decide()["reason"])

    def test_in_the_reset_eve_window_the_line_is_the_target_less_the_reserve(self):
        self.world.meter = (reading(used=80, start=START - 160 * HOUR, resets=START + 8 * HOUR, read_at=START), None)
        answer = self.decide()
        self.assertEqual((answer["allowed"], answer["line"]), (True, 90))

    def test_the_target_record_moves_the_line(self):
        self.add("target", value=50)
        self.world.meter = (ok_reading(30), None)
        self.assertFalse(self.decide()["allowed"])

    def test_usage_above_100_is_just_a_number(self):
        self.world.meter = (reading(used=120, start=START - 100 * HOUR, resets=START + 68 * HOUR), None)
        self.assertFalse(self.decide()["allowed"])

    def test_a_drifting_window_uses_the_last_good_one(self):
        good = ok_reading(30)
        drifted = {**reading(used=30, start=START - 100 * HOUR, resets=START + 70 * HOUR), "drift": "moved"}
        stored = {**owned_state.empty_pool_readings(), "last_no_drift": good}
        self.state.update("readings", lambda body: body.update(main=stored))
        self.world.meter = (drifted, None)
        self.assertEqual(self.decide()["line"], 52.52)


class GrantTests(GateCase):
    """Grants."""

    def test_a_grant_starts_on_first_use_with_the_pools_usage_as_its_baseline(self):
        grant = self.add("grant", value=10, until=START + 5 * HOUR)
        answer = self.decide()
        self.assertEqual((answer["allowed"], answer["line"], answer["grant"]), (True, 40, grant["id"]))
        self.assertEqual(self.state_body()["grants"][grant["id"]], {"status": "started", "started_at": instant(START),
                                                                    "baseline": 30})
        self.assertEqual([event for event, _ in self.world.events], ["grant_start", "notional_start"])
        self.world.events.clear()
        self.world.meter = (ok_reading(35, START + HOUR), None)
        self.tick(hours=1)
        self.assertEqual(self.decide(gate.Seat("w2", "claude", "small", "high", "main"))["line"], 40)
        self.assertNotIn("grant_start", [event for event, _ in self.world.events])

    def test_a_grant_that_is_used_up_denies(self):
        self.add("grant", value=10, until=START + 5 * HOUR)
        self.decide()
        self.world.meter = (ok_reading(40), None)
        answer = self.decide(gate.Seat("w2", "claude", "small", "high", "main"))
        self.assertFalse(answer["allowed"])
        self.assertIn("at or past the line", answer["reason"])

    def test_a_grant_opens_a_money_pool_without_a_cheap_list_and_names_its_models(self):
        self.world.meter = (ok_reading(30), None)
        self.add("grant", pool="paid", value=100, until=START + 5 * HOUR)
        answer = self.decide(gate.Seat("w1", "claude", "anything", "high", "paid"))
        self.assertEqual((answer["allowed"], answer["line"]), (True, 130))
        self.add("grant", value=10, until=START + 5 * HOUR, scope={"model": ["big"]})
        self.assertTrue(self.decide(gate.Seat("w1", "claude", "big", "high", "main"))["allowed"])

    def test_a_grant_started_with_no_baseline_is_spent(self):
        grant = self.add("grant", value=10, until=START + 5 * HOUR)
        self.state.update("grants", lambda grants: grants.update({grant["id"]: {
            "status": "started", "started_at": instant(START), "baseline": None}}))
        self.assertIn("no baseline", self.decide()["reason"])

    def test_a_grant_of_another_status_is_not_used_and_falls_back_to_the_pace_rules(self):
        grant = self.add("grant", value=10, until=START + 5 * HOUR)
        self.state.update("grants", lambda grants: grants.update({grant["id"]: {
            "status": "expired", "started_at": None, "baseline": None}}))
        self.assertNotIn("grant", self.decide())

    def test_a_started_grant_with_no_stored_baseline_in_the_reading(self):
        grant = self.add("grant", value=10, until=START + 5 * HOUR)
        original = gate.grant_state.start
        gate.grant_state.start = lambda grants, ident, at, baseline: grants.update({ident: {
            "status": "started", "started_at": at, "baseline": None}}) or True
        self.addCleanup(setattr, gate.grant_state, "start", original)
        self.assertIn("no baseline", self.decide()["reason"])
        self.assertEqual(self.state_body()["grants"][grant["id"]]["baseline"], None)


class CostHintTests(GateCase):
    """The cost hint."""

    def test_a_record_beats_a_learned_value_and_a_shared_pool_has_none(self):
        pool = self.budget.pool("main")
        seat = gate.Seat("w1", "claude", "small", "high", "main")
        learned = {"burn": {"small": {"high": [1.0, 3.0, 2.0]}}}
        self.assertEqual(gate.cost_hint(pool, [], learned, seat, START, "qm"), 2.0)
        self.assertIsNone(gate.cost_hint(pool, [], {"burn": {}}, seat, START, "qm"))
        self.add("cost_hint", value=4, scope={"model": ["small"]})
        records = budget_records.load(self.path)
        self.assertEqual(gate.cost_hint(pool, records, learned, seat, START, "qm"), 4)
        shared = budget_policy.parse({"pools": [{"name": "s", "shared": True, "meter": {"command": ["m"]}}]}).pool("s")
        self.assertIsNone(gate.cost_hint(shared, [], learned, seat, START, "qm"))

    def test_a_denial_carries_the_hint(self):
        self.add("cost_hint", value=4, scope={"model": ["small"]})
        self.world.meter = (ok_reading(70), None)
        self.assertEqual(self.decide()["cost_hint"], 4)


class BurnTests(GateCase):
    """Rule 8: the burn check."""

    def open_first(self):
        """Open a first seat and record its task."""
        self.assertTrue(self.decide()["allowed"])
        self.world.tasks.append(task("w1"))

    def test_the_first_seat_is_stored(self):
        self.open_first()
        self.assertEqual(self.notional()["seats"]["w1"], {
            "tui": "claude", "model": "small", "effort": "high", "started_at": instant(START), "used": 30,
            "resets": instant(START + 68 * HOUR)})
        self.assertIsNone(self.notional()["burn_check"])

    def test_a_second_seat_waits_for_one_check_period_then_projects_the_burn(self):
        self.open_first()
        self.tick(minutes=5)
        self.world.meter = (ok_reading(31, self.now), None)
        answer = self.decide(gate.Seat("w2", "claude", "small", "high", "main"))
        self.assertFalse(answer["allowed"])
        self.assertIn("10 more minutes", answer["reason"])
        self.assertEqual(self.notional()["burn_check"]["used"], 30)
        self.tick(minutes=10)
        self.world.meter = (ok_reading(32, self.now), None)
        answer = self.decide(gate.Seat("w2", "claude", "small", "high", "main"))
        self.assertTrue(answer["allowed"], answer)
        self.assertEqual(set(self.notional()["seats"]), {"w1", "w2"})
        self.assertAlmostEqual(self.notional()["burn"]["small"]["high"][0], 8.0)
        self.assertEqual(self.world.events[-2][0], "burn")

    def test_a_burn_that_would_reach_the_line_denies_and_still_learns(self):
        self.open_first()
        self.tick(minutes=15)
        self.world.meter = (ok_reading(45, self.now), None)
        answer = self.decide(gate.Seat("w2", "claude", "small", "high", "main"))
        self.assertFalse(answer["allowed"])
        self.assertIn("reaches the line", answer["reason"])
        self.assertEqual(len(self.notional()["burn"]["small"]["high"]), 1)
        self.assertNotIn("w2", self.notional()["seats"])

    def test_no_rise_counts_one_step_and_a_fall_measures_nothing_negative(self):
        self.open_first()
        self.tick(minutes=15)
        self.world.meter = (ok_reading(30, self.now), None)
        self.assertTrue(self.decide(gate.Seat("w2", "claude", "small", "high", "main"))["allowed"])
        self.assertEqual(self.notional()["burn"]["small"]["high"], [0.0])

    def test_a_seat_without_a_stored_record_blocks_more(self):
        self.world.tasks.append(task("ghost"))
        answer = self.decide()
        self.assertFalse(answer["allowed"])
        self.assertIn("no stored seat record", answer["reason"])

    def test_seats_of_mixed_kinds_and_shared_pools_measure_nothing(self):
        self.open_first()
        self.state.update("notional", lambda body: body["main"]["seats"].update(
            w3={"tui": "claude", "model": "tiny", "effort": "low", "started_at": instant(START), "used": 30,
                "resets": instant(START + 68 * HOUR)}))
        self.world.tasks.append(task("w3"))
        self.tick(minutes=20)
        self.world.meter = (ok_reading(32, self.now), None)
        self.assertTrue(self.decide(gate.Seat("w2", "claude", "small", "high", "main"))["allowed"])
        self.assertEqual(self.notional()["burn"], {})

    def test_the_history_keeps_ten_measures(self):
        self.open_first()
        self.state.update("notional", lambda body: body["main"].update(burn={"small": {"high": [1.0] * 10}}))
        self.tick(minutes=15)
        self.world.meter = (ok_reading(31, self.now), None)
        self.decide(gate.Seat("w2", "claude", "small", "high", "main"))
        self.assertEqual(len(self.notional()["burn"]["small"]["high"]), 10)

    def test_the_stored_check_of_the_same_window_is_kept_and_a_new_window_restarts_it(self):
        self.open_first()
        stored = {"started_at": instant(START - 20 * 60 * timedelta(seconds=1)), "used": 25,
                  "resets": instant(START + 68 * HOUR)}
        self.state.update("notional", lambda body: body["main"].update(burn_check=stored))
        self.assertTrue(self.decide(gate.Seat("w2", "claude", "small", "high", "main"))["allowed"])
        self.assertEqual(self.notional()["burn_check"], stored)
        self.state.update("notional", lambda body: body["main"].update(
            burn_check={**stored, "resets": instant(START + 300 * HOUR)}))
        self.tick(minutes=1)
        self.world.meter = (ok_reading(30, self.now), None)
        answer = self.decide(gate.Seat("w3", "claude", "small", "high", "main"))
        self.assertIn("more minutes", answer["reason"])

    def test_seats_of_another_window_are_not_counted_for_the_check(self):
        self.open_first()
        self.state.update("notional", lambda body: body["main"]["seats"]["w1"].update(
            resets=instant(START + 300 * HOUR)))
        answer = self.decide(gate.Seat("w2", "claude", "small", "high", "main"))
        self.assertIn("more minutes", answer["reason"])

    def test_closed_seats_are_dropped_and_paused_tasks_keep_the_check(self):
        self.open_first()
        self.world.tasks[0]["status"] = "done"
        self.world.tasks.append(task("w5"))
        self.state.update("notional", lambda body: body["main"].update(
            seats={**body["main"]["seats"], "w5": body["main"]["seats"]["w1"]}))
        self.tick(minutes=20)
        self.world.meter = (ok_reading(31, self.now), None)
        self.decide(gate.Seat("w6", "claude", "small", "high", "main"))
        self.assertNotIn("w1", self.notional()["seats"])
        self.world.tasks[1]["status"] = "blocked"
        self.state.update("notional", lambda body: body["main"].update(
            burn_check={"started_at": instant(START), "used": 1, "resets": instant(START + 68 * HOUR)}))
        self.decide(gate.Seat("w7", "claude", "small", "high", "main"))
        self.assertEqual(self.notional()["burn_check"]["used"], 1)

    def test_a_pool_task_of_a_local_seat_does_not_count(self):
        self.world.local.add("w1")
        self.world.tasks.append(task("w1", tags=("notional",)))
        self.assertTrue(self.decide()["allowed"])

    def test_the_allowance_free_default_period(self):
        self.assertEqual(gate.DEFAULT_BURN_MINUTES, 15)


if __name__ == "__main__":
    unittest.main()
