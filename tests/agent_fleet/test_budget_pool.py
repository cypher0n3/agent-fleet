"""Tests of one pool's view: status, window in force, target, line, pace, flags, and projection.

Cites R-FLEET-111, R-FLEET-188, R-FLEET-189, R-FLEET-205, docs/specs/fleet-budget.md#check-in.
"""

from datetime import timedelta

from .budget_support import START, BudgetCase, budget_policy, budget_records, instant, owned_state, reading
from .support import load

pool_view = load("budget_pool")
HOUR = timedelta(hours=1)
WORDS = {"text": "x", "date": "2026-12-27"}


class ViewCase(BudgetCase):
    """A budget, a record writer, and helpers for storing readings."""

    def setUp(self):
        super().setUp()
        self.budget, _ = budget_policy.load(self.dir / "config" / "agent-fleet" / "fleets" / "qm" / "policy.yaml")
        self.path = self.dir / "state" / "quartermaster" / "budget-records.yaml"
        self.writer = budget_records.Writer(self.path, budget_records.Roles("qm"), self.budget, {}, None)

    def add(self, kind, pool="main", value=None, **fields):
        """Add a record."""
        extra = budget_records.Extra(**{key: fields.pop(key) for key in ("due", "day") if key in fields})
        request = budget_records.Request(kind, self.budget.pool(pool), value, fields.pop("scope", {}),
                                         fields.pop("until", None), WORDS, extra)
        return budget_records.add(self.writer, request, self.now, [])[0]

    def stored(self, *items, **slots):
        """Return the readings record of a pool holding the given recent readings."""
        record = owned_state.empty_pool_readings()
        record["recent"] = list(items)
        last = items[-1] if items else None
        record.update(latest=last, latest_ok=last, latest_live=last, latest_settled=last, last_no_drift=last,
                      day_start=items[0] if items else None)
        record.update(slots)
        return record

    def view(self, pool, stored, sample=None, now=None):
        """Return the pool's view."""
        records = budget_records.load(self.path) if self.path.exists() else []
        return pool_view.view(self.budget.pool(pool), pool_view.Inputs(self.budget, records, stored, sample, "qm"),
                              now or self.now)


class StatusTests(ViewCase):
    """A pool that cannot be paced."""

    def test_no_reading_is_unknown_and_listed(self):
        found = self.view("main", None)
        self.assertEqual((found.entry["status"], found.entry["flags"], found.used), ("unknown", ["unknown"], None))

    def test_a_stale_pool_keeps_its_last_usage(self):
        item = reading(used=40, read_at=START - 3 * HOUR)
        found = self.view("main", self.stored(item))
        self.assertEqual((found.entry["status"], found.entry["flags"], found.used), ("stale", ["stale"], 40))

    def test_a_shared_pool_says_so(self):
        self.budget = budget_policy.parse({"pools": [{"name": "main", "shared": True, "meter": {"command": ["m"]}}]})
        found = self.view("main", None)
        self.assertEqual((found.entry["shared"], found.entry["note"]), (True, "usage includes use outside the fleet"))


class PacedTests(ViewCase):
    """A pool with a reading."""

    def recents(self, used_now=40):
        """Return readings over the last five hours."""
        window = {"start": START - 100 * HOUR, "resets": START + 68 * HOUR}
        return [reading(used=used_now - 10 + hours * 2, read_at=START - (5 - hours) * HOUR, **window)
                for hours in range(6)]

    def test_a_percent_pool_with_the_default_target_has_every_line(self):
        found = self.view("main", self.stored(*self.recents()))
        entry = found.entry
        self.assertEqual((entry["status"], entry["used"], entry["target"]), ("ok", 40, 100))
        for key in ("day_target", "mark", "pace", "flags", "rate_per_hour", "projected", "window"):
            self.assertIn(key, entry)
        self.assertEqual(entry["window"]["state"], "started")
        self.assertIs(found.line is not None, True)
        self.assertEqual(found.target, 100)

    def test_flags_over_and_behind_and_the_records_in_force(self):
        self.add("target", value=50)
        self.assertIn("over_pace", self.view("main", self.stored(*self.recents(70))).entry["flags"])
        self.add("ceiling", value=95, due="start+150h")
        found = self.view("main", self.stored(*self.recents(10)))
        self.assertEqual(found.entry["due"], "start+150h")
        self.assertNotIn("behind_pace", found.entry["flags"])
        self.add("day_target", value=75.0, day="2026-12-27", until=START + 12 * HOUR)
        self.assertEqual(self.view("main", self.stored(*self.recents(70))).entry["day_target"], 75.0)

    def test_a_cap_limits_where_the_pool_runs_out_and_a_money_pool_with_no_target_has_no_lines(self):
        self.add("cap", pool="paid", value=30)
        window = {"start": START - 100 * HOUR, "resets": START + 68 * HOUR}
        item = reading(used=10, type="used_amount", **window)
        found = self.view("paid", self.stored(item))
        self.assertEqual((found.entry["used"], found.entry["target"], found.cap, found.line), (10, None, 30, None))
        self.assertEqual(found.entry["flags"], [])

    def test_an_amount_pool_with_a_target_is_paced_in_its_own_unit(self):
        self.add("target", pool="paid", value=50)
        window = {"start": START - 100 * HOUR, "resets": START + 68 * HOUR}
        items = [reading(used=value, type="used_amount", read_at=START - (5 - hour) * HOUR, **window)
                 for hour, value in enumerate((10, 12, 14, 16, 18, 20))]
        found = self.view("paid", self.stored(*items))
        self.assertEqual(found.entry["target"], 50)
        self.assertIn("mark", found.entry)

    def test_a_balance_pool_reports_the_amount_spent(self):
        window = {"start": START - 100 * HOUR, "resets": START + 68 * HOUR}
        first = reading(used=30, type="balance_amount", read_at=START - 3 * HOUR, **window)
        now = reading(used=22, type="balance_amount", **window)
        self.assertEqual(self.view("paid", self.stored(first, now)).entry["used"], 8)

    def test_a_late_first_reading_of_the_day_is_marked(self):
        window = {"start": START - 100 * HOUR, "resets": START + 68 * HOUR}
        first = reading(used=20, read_at=START.replace(hour=2), **window)
        newest = reading(used=30, **window)
        found = self.view("main", self.stored(first, newest))
        self.assertTrue(found.entry["late_start"])

    def test_a_first_reading_at_midnight_is_not_late_and_a_missing_one_counts_from_zero(self):
        window = {"start": START - 100 * HOUR, "resets": START + 68 * HOUR}
        first = reading(used=20, read_at=START.replace(hour=0, minute=1), **window)
        newest = reading(used=30, **window)
        self.assertNotIn("late_start", self.view("main", self.stored(first, newest)).entry)
        self.assertNotIn("late_start", self.view("main", self.stored(first, newest, day_start=None)).entry)

    def test_the_window_in_force_and_the_drift_flags(self):
        good = reading(used=30, start=START - 100 * HOUR, resets=START + 68 * HOUR)
        drifted = {**reading(used=30, start=START - 100 * HOUR, resets=START + 80 * HOUR), "drift": "mismatch"}
        found = self.view("main", self.stored(good, drifted, last_no_drift=good))
        self.assertIn("reset_mismatch", found.entry["flags"])
        self.assertEqual(found.entry["window"]["resets_at"], good["resets"])
        early = {**good, "early_reset": True}
        self.assertIn("early_reset", self.view("main", self.stored(early)).entry["flags"])

    def test_free_reset_values_are_shown(self):
        item = reading(used=30, start=START - 100 * HOUR, resets=START + 68 * HOUR, free_resets=1, applicable=False,
                       free_expires=instant(START + 24 * HOUR))
        found = self.view("main", self.stored(item))
        expected = {"available": 1, "applicable": False, "expires_at": instant(START + 24 * HOUR)}
        self.assertEqual(found.entry["free_resets"], expected)
        partial = reading(used=30, start=START - 100 * HOUR, resets=START + 68 * HOUR, free_resets=2)
        self.assertEqual(self.view("main", self.stored(partial)).entry["free_resets"]["applicable"], None)
