"""Tests of the monitor state keys the budget owns, grants, pool tasks, and the budget watch file.

Cites R-STATE-039, R-STATE-040, R-STATE-026, R-STATE-001 to R-STATE-004, OQ-17c, OQ-17g, R-FLEET-062, P-09, P-11.
"""

import unittest
from datetime import timedelta

from agent_fleet_lib.errors import FleetError

from .budget_support import (START, BudgetCase, budget_records, budget_watch, grant_state, instant, owned_state,
                             pool_tasks, reading)


class StateAccessTests(BudgetCase):
    """The one way the owning modules write the state file."""

    def test_a_missing_file_reads_empty_and_is_not_created_by_default(self):
        self.assertEqual(self.state.read(), {})
        self.state_path.parent.mkdir(parents=True)
        with self.assertRaises(FleetError) as caught:
            self.state.update("grants", lambda grants: None)
        self.assertEqual(caught.exception.code, "file_missing")
        self.assertFalse(self.state_path.exists())

    def test_a_creator_starts_a_missing_file(self):
        access = owned_state.StateAccess(self.state_path, create=lambda: {})
        self.state_path.parent.mkdir(parents=True)
        access.update("grants", lambda grants: grants.update(a={"status": "granted", "started_at": None,
                                                                "baseline": None}))
        self.assertEqual(access.read()["grants"]["a"]["status"], "granted")

    def test_update_changes_one_key_and_keeps_the_others(self):
        self.make_state()
        self.state.update("notional", lambda notional: notional.update(main=owned_state.empty_pool_notional()))
        self.state.update("notes", lambda notes: notes["held"].append(
            {"key": "k", "at": instant(START), "cause": "rate_limit"}))
        body = self.state.read()
        self.assertEqual(list(body["notional"]), ["main"])
        self.assertEqual(body["notes"]["held"][0]["key"], "k")
        self.assertEqual(body["readings"], {})

    def test_update_keys_writes_several_in_one_write_and_a_bad_value_changes_nothing(self):
        self.make_state()

        def good(values):
            values["grants"]["a"] = {"status": "granted", "started_at": None, "baseline": None}
            values["notifications"]["k"] = {"state": "sent", "at": instant(START), "detail": "shown"}

        found = self.state.update_keys(good, "grants", "notifications")
        self.assertEqual(set(found), {"grants", "notifications"})

        def bad(values):
            values["grants"]["b"] = {"status": "nonsense", "started_at": None, "baseline": None}

        with self.assertRaises(FleetError):
            self.state.update_keys(bad, "grants")
        self.assertEqual(list(self.state.read()["grants"]), ["a"])

    def test_the_schema_names_the_five_keys(self):
        self.assertEqual(set(owned_state.STATE_PROPERTIES), {"readings", "notional", "notes", "grants",
                                                             "notifications"})
        self.assertEqual(owned_state.empty_pool_readings()["recent"], [])


class GrantStateTests(unittest.TestCase):
    """The grant's stored status."""

    def record(self, name, until=None, supersedes=None):
        """Return a grant record."""
        found = {"id": name, "pool": "main", "type": "grant", "value": 10, "scope": {}}
        if until:
            found["until"] = instant(until)
        if supersedes:
            found["supersedes"] = supersedes
        return found

    def test_a_grant_starts_once_with_its_baseline(self):
        grants = {}
        self.assertTrue(grant_state.start(grants, "g", instant(START), 40))
        self.assertEqual(grants["g"], {"status": "started", "started_at": instant(START), "baseline": 40})
        self.assertFalse(grant_state.start(grants, "g", instant(START + timedelta(hours=1)), 50))
        self.assertEqual(grants["g"]["baseline"], 40)

    def test_an_ended_or_expired_grant_moves_to_its_final_status(self):
        grants = {}
        records = [self.record("a", START + timedelta(days=1)), self.record("b", START + timedelta(days=1)),
                   self.record("c", START + timedelta(hours=1)), {**self.record("x"), "type": "target"},
                   self.record("end-a", START, supersedes="a")]
        grant_state.start(grants, "b", instant(START), 1)
        self.assertEqual(grant_state.settle(grants, records, START + timedelta(hours=2)),
                         ["a", "c", "end-a"])
        self.assertEqual({key: value["status"] for key, value in grants.items()},
                         {"a": "revoked", "b": "started", "c": "expired", "end-a": "expired"})
        self.assertEqual(grant_state.settle(grants, records, START + timedelta(hours=2)), [])

    def test_a_started_grant_that_lapses_expires(self):
        grants = {}
        grant_state.start(grants, "b", instant(START), 1)
        records = [self.record("b", START + timedelta(hours=1))]
        self.assertEqual(grant_state.settle(grants, records, START + timedelta(hours=2)), ["b"])
        self.assertEqual(grants["b"]["status"], "expired")


class PoolTaskTests(unittest.TestCase):
    """Board tasks seen from a pool."""

    @staticmethod
    def task(status="in_progress", tags=("notional", "budget:main"), assignee="w1", **extra):
        """Return a board task."""
        tags = list(tags) if isinstance(tags, tuple) else tags
        return {"id": "t", "status": status, "tags": tags, "assignee": assignee, **extra}

    def test_tags_of(self):
        self.assertEqual(pool_tasks.tags_of({"tags": ["a"]}), (["a"], False))
        self.assertEqual(pool_tasks.tags_of({"tags": None}), ([], False))
        self.assertEqual(pool_tasks.tags_of({}), ([], False))
        self.assertEqual(pool_tasks.tags_of({"tags": "a"}), ([], True))
        self.assertEqual(pool_tasks.tags_of({"tags": ["a", 1]}), ([], True))

    def test_assignee_name_is_a_string_or_an_identity_record(self):
        self.assertEqual(pool_tasks.assignee_name({"assignee": "w1"}), "w1")
        self.assertEqual(pool_tasks.assignee_name({"assignee": {"name": "w2", "fleet": "demo"}}), "w2")
        for given in (None, "", {"fleet": "x"}, 5):
            self.assertIsNone(pool_tasks.assignee_name({"assignee": given}))
        self.assertIsNone(pool_tasks.assignee_name({}))

    def test_the_derived_state(self):
        cases = [("pending", None, "unstarted"), ("pending", "w1", "assigned"), ("in_progress", "w1", "started"),
                 ("in_review", "w1", "started"), ("blocked", "w1", "paused"), ("done", "w1", "closed"),
                 ("cancelled", None, "closed")]
        for status, assignee, expected in cases:
            with self.subTest(status=status, assignee=assignee):
                self.assertEqual(pool_tasks.state({"status": status, "assignee": assignee}), expected)
        with self.assertRaises(FleetError):
            pool_tasks.state({"status": "bogus"})

    def test_a_task_counts_on_its_own_pool_while_started_and_pauses_while_blocked(self):
        def local(_name):
            return False

        self.assertEqual(pool_tasks.share(self.task(), "main", local), "running")
        self.assertEqual(pool_tasks.share(self.task("in_review"), "main", local), "running")
        self.assertEqual(pool_tasks.share(self.task("blocked"), "main", local), "paused")
        self.assertIsNone(pool_tasks.share(self.task("done"), "main", local))
        self.assertIsNone(pool_tasks.share(self.task("pending"), "main", local))
        self.assertIsNone(pool_tasks.share(self.task(), "other", local))
        self.assertIsNone(pool_tasks.share(self.task(tags=("pool",)), "main", local))

    def test_a_notional_task_with_no_budget_tag_or_bad_tags_counts_unless_its_seat_is_local(self):
        def remote(_name):
            return False

        def near(name):
            return name is not None

        untagged, broken = self.task(tags=("notional",)), self.task(tags="oops")
        for task in (untagged, broken):
            self.assertEqual(pool_tasks.share(task, "any", remote), "running")
            self.assertIsNone(pool_tasks.share(task, "any", near))
        self.assertEqual(pool_tasks.share(self.task(tags=("notional",), assignee=None), "any", near), "running")
        self.assertEqual(pool_tasks.share({**broken, "status": "blocked"}, "any", remote), "paused")


class BudgetWatchFileTests(BudgetCase):
    """The watch file's format."""

    def test_a_missing_file_is_empty_and_update_creates_it(self):
        file = budget_watch.path(self.env)
        self.assertEqual(budget_watch.load(file), {})
        window = {"start": instant(START), "resets": instant(START + timedelta(days=7)), "read_at": instant(START),
                  "drift": "none", "early_reset": False}
        alert = {"day": "2026-12-27", "type": "stop", "pool": "main", "window": window, "scope": "workers",
                 "line": 66.0, "values": {"used": 70}, "text": "stop", "recipients": [{"recipient": "w1@demo"}],
                 "workers": [], "worker_text": "finish", "state": "partly_delivered", "steps_done": ["logged"],
                 "outcomes": [{"recipient": "w1@demo", "outcome": "blocked", "exit_code": 10}]}

        def change(pools):
            pool = pools.setdefault("main", budget_watch.empty_pool())
            pool["last_sample"] = {"used": 70, "read_at": instant(START), "window": window, "target": 100}
            pool["last_window"] = {"at": instant(START), "used": 90, "target": 100, "short": 10}
            pool["book"]["stop:1"] = alert
            pool["amount_markers"].append({"type": "amount", "window": window, "scope": "pool", "line": 50,
                                           "day": "2026-12-27"})

        budget_watch.update(file, change)
        loaded = budget_watch.load(file)
        self.assertEqual(loaded["main"]["book"]["stop:1"]["state"], "partly_delivered")
        self.assertEqual(budget_watch.empty_pool()["failures"], 0)

    def test_a_bad_alert_is_refused_before_it_is_written(self):
        file = budget_watch.path(self.env)
        budget_watch.update(file, lambda pools: pools.update(main=budget_watch.empty_pool()))

        def bad(pools):
            pools["main"]["down"] = "yes"

        with self.assertRaises(FleetError):
            budget_watch.update(file, bad)
        self.assertFalse(budget_watch.load(file)["main"]["down"])


class StoreLocationTests(BudgetCase):
    """The host-wide files sit in the quartermaster's state folder."""

    def test_paths(self):
        self.assertEqual(budget_records.store_path(self.env), self.dir / "state" / "quartermaster" /
                         "budget-records.yaml")
        self.assertEqual(budget_watch.path({"HOME": "/h", "XDG_STATE_HOME": " "}).as_posix(),
                         "/h/.local/state/quartermaster/budget-watch.yaml")
        self.assertEqual(reading()["used"], 40)


if __name__ == "__main__":
    unittest.main()
