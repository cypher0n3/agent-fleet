"""Tests of the `budget` mapping of the quartermaster's policy.

Cites R-FLEET-056 to R-FLEET-059, R-FLEET-098, R-FLEET-099, R-FLEET-113, R-FLEET-188, R-FLEET-200 to R-FLEET-202,
R-FLEET-205, R-FLEET-206, R-FLEET-219, R-FLEET-051.
"""

import unittest
from pathlib import Path

from agent_fleet_lib import yaml_subset
from agent_fleet_lib.errors import FleetError

from .budget_support import POLICY, BudgetCase, budget_policy as policy

METER = {"command": ["m"]}
CHEAP = {"cheap_models": [{"model": "a"}]}


def pool(**fields):
    """Return a pool mapping with a meter."""
    return {"name": "p", "meter": dict(METER), **fields}


def budget(*pools, **fields):
    """Return a budget mapping."""
    return {"pools": list(pools), **fields}


class ParseTests(unittest.TestCase):
    """Reading the budget mapping."""

    def test_defaults(self):
        found = policy.parse(budget(pool(allowance=CHEAP)))
        self.assertEqual((found.over_pace_percent, found.small_adjustment_max_percent, found.quiet_hours),
                         (5, 2, None))
        one = found.pool("p")
        self.assertEqual((one.unit, one.money, one.shared, one.window_hours, one.allowed_models),
                         ("percent", False, False, None, ()))
        self.assertEqual(one.meter, policy.Meter(("m",), 10, 1800, 1, None))
        self.assertEqual(one.allowance, policy.Allowance(15, 0, (policy.CheapModel("a"),), 15))

    def test_an_empty_budget_has_no_pools(self):
        self.assertEqual(policy.parse({}).pools, ())

    def test_the_whole_declaration(self):
        node = pool(money=True, unit="amount", window_hours=720, shared=True, spills_to="paid",
                    models=["big"], members=[{"agent_kind": "grok"}, {"name_pattern": "x.*"}],
                    allowed_models=[{"model": "a", "efforts": ["low"]}, {"model": "b"}],
                    meter={"command": ["m", "--x"], "timeout_seconds": 3, "max_age_seconds": 60, "step": 0.5},
                    allowance={"reserve_percent": 20, "reset_eve_hours": 6, "burn_check_minutes": 30,
                               "cheap_models": [{"model": "a", "effort": "low"}]})
        paid = {"name": "paid", "unit": "amount", "meter": dict(METER)}
        found = policy.parse(budget(node, paid, over_pace_percent=7, quiet_hours={"start": "22:00", "end": "06:00"},
                                    jump_points=3, quiet_days=["2026-12-25"]))
        one = found.pool("p")
        self.assertEqual((one.unit, one.money, one.shared, one.window_hours), ("amount", True, True, 720))
        self.assertEqual(one.meter, policy.Meter(("m", "--x"), 3, 60, 0.5, 720))
        self.assertEqual(one.allowed_models, (("a", ("low",)), ("b", None)))
        self.assertEqual(one.allowance.cheap_models[0].effort, "low")
        self.assertEqual((found.over_pace_percent, found.quiet_hours), (7, ("22:00", "06:00")))
        self.assertEqual((found.quiet_days, found.tuning.jump_points), (("2026-12-25",), 3))

    def test_the_meter_timeout_default_is_the_one_kinds_own_else_ten(self):
        kinds = {"grok": 70}
        cases = [([{"agent_kind": "Grok"}, {"agent_kind": "grok"}], 70), ([], 10),
                 ([{"agent_kind": "grok"}, {"agent_kind": "claude"}], 10), ([{"agent_kind": "claude"}], 10),
                 ([{"agent_kind": "grok"}, {"name_pattern": "x"}], 10)]
        for members, expected in cases:
            with self.subTest(members=members):
                found = policy.parse(budget(pool(members=members)), kinds).pool("p")
                self.assertEqual(found.meter.timeout_seconds, expected)
        given = pool(members=[{"agent_kind": "grok"}], meter={"command": ["m"], "timeout_seconds": 4})
        self.assertEqual(policy.parse(budget(given), kinds).pool("p").meter.timeout_seconds, 4)

    def test_invalid_budgets_are_refused_with_the_problem(self):
        cases = {
            "grants": {"grants": []}, "unknown key": {"surprise": 1}, "bad pool name": budget(pool(name="Bad Name")),
            "no meter": {"pools": [{"name": "p"}]},
            "negative reserve": budget(pool(allowance={**CHEAP, "reserve_percent": -1})),
            "window under 1": budget(pool(window_hours=0)), "twice": budget(pool(), pool()),
            "empty allowance": budget(pool(allowance={})),
            "override without allowance": budget(pool(fleet_override=CHEAP)),
            "spills without models": budget(pool(spills_to="x")), "models without spills": budget(pool(models=["a"])),
            "spills to missing": budget(pool(spills_to="x", models=["a"])),
            "spills to percent": budget(pool(spills_to="q", models=["a"]), {"name": "q", "meter": dict(METER)}),
            "empty member": budget(pool(members=[{}])),
            "bad clock": budget(quiet_hours={"start": "25:00", "end": "01:00"}),
            "bad stop mode": budget(pool(stop_mode="never")), "bad unit": budget(pool(unit="bits")),
        }
        for name, node in cases.items():
            with self.subTest(name=name), self.assertRaises(FleetError) as caught:
                policy.parse(node)
            self.assertEqual(caught.exception.code, "policy_invalid")

    def test_grants_names_the_command_that_replaces_them(self):
        with self.assertRaises(FleetError) as caught:
            policy.parse({"grants": []})
        self.assertIn("add grant", caught.exception.message)
        self.assertEqual(caught.exception.remedies[0]["command"][:3], ["fleet_budget.py", "add", "grant"])

    def test_an_unknown_pool_lists_the_declared_ones(self):
        with self.assertRaises(FleetError) as caught:
            policy.parse(budget(pool())).pool("nope")
        self.assertEqual((caught.exception.code, caught.exception.candidates), ("pool_unknown", ["p"]))


class AllowanceTests(unittest.TestCase):
    """The allowance a fleet gets."""

    def setUp(self):
        self.pool = policy.parse(budget(pool(allowance={
            "reserve_percent": 10, "reset_eve_hours": 12, "burn_check_minutes": 15,
            "cheap_models": [{"model": "a"}, {"model": "b", "effort": "low"}]}))).pool("p")

    def test_no_override_is_the_pools_own(self):
        self.assertIs(policy.effective_allowance(self.pool, None), self.pool.allowance)
        self.assertIs(policy.effective_allowance(self.pool, {}), self.pool.allowance)
        bare = policy.parse(budget(pool())).pool("p")
        self.assertIsNone(policy.effective_allowance(bare, {"reserve_percent": 50}))

    def test_an_override_only_lowers(self):
        found = policy.effective_allowance(self.pool, {"reserve_percent": 30, "reset_eve_hours": 4,
                                                       "burn_check_minutes": 60})
        self.assertEqual((found.reserve_percent, found.reset_eve_hours, found.burn_check_minutes), (30, 4, 60))
        higher = policy.effective_allowance(self.pool, {"reserve_percent": 1, "reset_eve_hours": 99,
                                                        "burn_check_minutes": 1})
        self.assertEqual((higher.reserve_percent, higher.reset_eve_hours, higher.burn_check_minutes), (10, 12, 15))

    def test_cheap_models_are_the_ones_both_list(self):
        both = [{"model": "a"}, {"model": "c"}, {"model": "b"}]
        found = policy.effective_allowance(self.pool, {"cheap_models": both})
        self.assertEqual([item.model for item in found.cheap_models], ["a"])
        kept = policy.effective_allowance(self.pool, {"cheap_models": [{"model": "b", "effort": "low"}]})
        self.assertEqual([item.model for item in kept.cheap_models], ["b"])


class QuietHoursTests(unittest.TestCase):
    """The quiet-hours window."""

    def test_windows(self):
        self.assertFalse(policy.in_quiet_hours(None, "03:00"))
        day = ("09:00", "17:00")
        self.assertTrue(policy.in_quiet_hours(day, "09:00"))
        self.assertFalse(policy.in_quiet_hours(day, "17:00"))
        night = ("22:00", "06:00")
        self.assertTrue(policy.in_quiet_hours(night, "23:30"))
        self.assertTrue(policy.in_quiet_hours(night, "05:59"))
        self.assertFalse(policy.in_quiet_hours(night, "12:00"))


class LoadTests(BudgetCase):
    """Reading a policy file."""

    def path(self):
        """Return the policy file."""
        return policy.policy_path(Path(self.env["XDG_CONFIG_HOME"]) / "agent-fleet", "qm")

    def test_the_file_is_read_with_its_roles(self):
        found, body = policy.load(self.path())
        self.assertEqual([item.name for item in found.pools], ["main", "paid", "plain"])
        self.assertEqual(body["quartermaster"]["name"], "Bond")

    def test_the_path_names_a_fleet(self):
        with self.assertRaises(FleetError):
            policy.policy_path(Path("x"), "Bad Fleet")

    def test_defects(self):
        file = self.path()
        cases = {"old": ("budget: {}\n", "old_format"),
                 "yaml": ("schema: 1\nkind: agent-fleet-policy\nx: [\n", "yaml_invalid")}
        for name, (text, code) in cases.items():
            with self.subTest(name=name):
                file.write_text(text, encoding="utf-8")
                with self.assertRaises(FleetError) as caught:
                    policy.load(file)
                self.assertEqual(caught.exception.code, code)
        file.unlink()
        with self.assertRaises(FleetError) as caught:
            policy.load(file)
        self.assertEqual(caught.exception.code, "file_missing")

    def test_a_policy_with_no_budget_has_no_pools(self):
        file = self.path()
        file.write_text("schema: 1\nkind: agent-fleet-policy\nquartermaster:\n  name: Bond\n", encoding="utf-8")
        found, body = policy.load(file)
        self.assertEqual((found.pools, body["quartermaster"]["name"]), ((), "Bond"))


class ExampleTests(unittest.TestCase):
    """The policy the tests share reads."""

    def test_the_example(self):
        self.assertEqual(len(policy.parse(yaml_subset.loads(POLICY)["budget"]).pools), 3)


if __name__ == "__main__":
    unittest.main()
