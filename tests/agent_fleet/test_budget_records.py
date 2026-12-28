"""Tests of the budget record store: activity, scope, supersession, the guard, and the quartermaster-call limits.

Cites R-FLEET-101 to R-FLEET-105, R-FLEET-188, R-FLEET-191, R-FLEET-099, R-FMT-024, R-FMT-032.
"""

from datetime import datetime, timedelta

from agent_fleet_lib.errors import FleetError, UsageError

from .budget_support import START, BudgetCase, budget_policy, budget_records as store, instant

HOUR = timedelta(hours=1)
WORDS = {"text": "the operator said so", "date": "2026-12-27"}
CALL = {"text": store.QUARTERMASTER_CALL, "date": "2026-12-27"}


class RecordCase(BudgetCase):
    """A store, a policy, and a writer for the operator outside herdr."""

    def setUp(self):
        super().setUp()
        self.budget, _ = budget_policy.load(self.dir / "config" / "agent-fleet" / "fleets" / "qm" / "policy.yaml")
        self.roles = store.Roles("qm", "Bond", "Rear")
        self.path = self.dir / "state" / "quartermaster" / "budget-records.yaml"
        self.live = {"bond": "w1:p1"}

    def writer(self, environ=None, live=True, roles=None):
        """Return a writer for a caller in the given environment."""
        seats = (lambda: self.live) if live is True else live
        return store.Writer(self.path, roles or self.roles, self.budget, environ or {}, seats)

    def pane(self, name="p1"):
        """Return the environment of a pane caller."""
        return {"HERDR_PANE_ID": name}

    def request(self, kind="target", pool="main", value=90, scope=None, until=None, source=None, **extra):
        """Return a request; a hold takes no value, so its default is none."""
        value = None if kind == "hold" and value == 90 else value
        return store.Request(kind, self.budget.pool(pool), value, scope or {}, until, source or WORDS,
                             store.Extra(**extra))

    def add(self, *args, now=None, notes=None, writer=None, dry_run=False, **kwargs):
        """Add a record and return what was written."""
        return store.add(writer or self.writer(), self.request(*args, **kwargs), now or self.now,
                         [] if notes is None else notes, dry_run)


class ActivityTests(RecordCase):
    """Which records are in force."""

    def test_expiry_and_supersession_are_computed_from_the_clock(self):
        first = self.add("target", value=90, until=START + HOUR)[0]
        second = self.add("target", value=95)[0]
        records = store.load(self.path)
        self.assertEqual(second["supersedes"], first["id"])
        self.assertEqual([item["id"] for item in store.active(records, START)], [second["id"]])
        self.assertTrue(store.is_active(second, records, START + 10 * HOUR))
        timed = self.add("hold", until=START + HOUR)[0]
        records = store.load(self.path)
        self.assertTrue(store.is_active(timed, records, START))
        self.assertFalse(store.is_active(timed, records, START + HOUR))

    def test_scope_matching(self):
        record = {"scope": {"agent": "Worker1", "model": ["a", "b"], "effort": "low", "fleet": "demo"}}
        seat = {"agent": "worker1", "model": "a", "effort": "low", "fleet": "demo"}
        self.assertTrue(store.scope_matches(record, **seat))
        for field, wrong in (("agent", "other"), ("model", "c"), ("effort", "high"), ("fleet", "x"), ("agent", None)):
            self.assertFalse(store.scope_matches(record, **{**seat, field: wrong}))
        self.assertTrue(store.scope_matches({"scope": {}}))

    def test_a_record_of_the_fleet_beats_an_unscoped_one(self):
        self.add("target", value=90)
        own = self.add("target", value=80, scope={"fleet": "demo"})[0]
        records = store.load(self.path)
        self.assertEqual(store.pick(records, "main", "target", START, "demo")["id"], own["id"])
        self.assertEqual(store.pick(records, "main", "target", START, "other")["value"], 90)
        self.assertIsNone(store.pick(records, "main", "cap", START))

    def test_effective_target_is_ceiling_then_target_then_100_for_percent_only(self):
        main, paid = self.budget.pool("main"), self.budget.pool("paid")
        self.assertEqual(store.effective_target([], main, None, START), (100, None))
        self.assertEqual(store.effective_target([], paid, None, START), (None, None))
        target = self.add("target", value=95)[0]
        self.assertEqual(store.effective_target(store.load(self.path), main, None, START), (95, target))
        ceiling = self.add("ceiling", value=100.5)[0]
        self.assertEqual(store.effective_target(store.load(self.path), main, None, START), (100.5, ceiling))

    def test_grants_are_the_active_matching_ones_oldest_first(self):
        old = self.add("grant", value=10, until=START + 5 * HOUR, now=START)[0]
        new = self.add("grant", value=20, until=START + 5 * HOUR, now=START + HOUR)[0]
        self.add("grant", value=30, until=START + 5 * HOUR, scope={"model": ["other"]}, now=START + HOUR)
        self.assertEqual([item["id"] for item in store.grants(store.load(self.path), "main", START + 2 * HOUR,
                                                              model="small")], [old["id"], new["id"]])

    def test_status_of_a_grant(self):
        grant = self.add("grant", value=10, until=START + 5 * HOUR)[0]
        records = store.load(self.path)
        self.assertEqual(store.status_of(grant, None, records, START), "granted")
        self.assertEqual(store.status_of(grant, {"status": "started"}, records, START), "started")
        self.assertEqual(store.status_of(grant, {"status": "started"}, records, START + 6 * HOUR), "expired")
        self.assertEqual(store.status_of(grant, {"status": "started"}, [*records, {"supersedes": grant["id"]}],
                                         START), "revoked")


class WriteTests(RecordCase):
    """Appending a record."""

    def test_ids_are_unique_in_one_second(self):
        first, second = self.add("hold")[0], self.add("hold")[0]
        self.assertEqual(second["id"], first["id"] + "-2")
        self.assertTrue(first["id"].startswith("main-hold-2026"))

    def test_the_record_is_complete_and_checked(self):
        written = self.add("cap", pool="paid", value=30, until=START + 24 * HOUR, stop_scope="all", warn=25)
        self.assertEqual([item["type"] for item in written], ["cap", "warn"])
        self.assertEqual(written[0]["stop_scope"], "all")
        self.assertEqual(written[1]["value"], 25)
        self.assertEqual(written[0]["set_by"], {"address": "operator@qm", "role": "operator", "pane": None})
        self.assertEqual(len(store.load(self.path)), 2)

    def test_a_warn_record_keeps_the_fleet_scope_only(self):
        written = self.add("cap", pool="paid", value=30, scope={"fleet": "demo"}, warn=20)
        self.assertEqual(written[1]["scope"], {"fleet": "demo"})

    def test_a_replaced_record_is_noted(self):
        self.add("target", value=90)
        notes = []
        self.add("target", value=92, notes=notes)
        self.assertEqual(notes[0]["code"], "dropped")

    def test_a_day_target_supersedes_only_its_own_day(self):
        one = self.add("day_target", value=60, day="2026-12-27", until=START + 12 * HOUR)[0]
        two = self.add("day_target", value=70, day="2026-12-28", until=START + 36 * HOUR)[0]
        three = self.add("day_target", value=65, day="2026-12-27", until=START + 12 * HOUR)[0]
        self.assertNotIn("supersedes", two)
        self.assertEqual(three["supersedes"], one["id"])

    def test_a_dry_run_writes_nothing(self):
        written = self.add("hold", dry_run=True)
        self.assertEqual(len(written), 1)
        self.assertFalse(self.path.exists())
        self.add("hold")
        self.add("hold", dry_run=True)
        self.assertEqual(len(store.load(self.path)), 1)

    def test_shapes_that_are_refused(self):
        cases = [
            ("hold", {"value": 5}), ("target", {"value": None}), ("target", {"value": -1}),
            ("grant", {"value": 10}), ("grant", {"value": 10, "until": START}),
            ("hold", {"until": START - HOUR}), ("grant", {"value": 0, "until": START + HOUR}),
            ("grant", {"value": 101, "until": START + HOUR}),
            ("target", {"scope": {"agent": "w"}}), ("cost_hint", {"value": 3, "scope": {}}),
            ("cost_hint", {"value": 3, "scope": {"model": ["a", "b"]}}),
            ("warn", {"value": 3}), ("target", {"due": "start+5h", "pool": "paid"}),
            ("hold", {"due": "start+5h"}), ("target", {"stop_scope": "all"}), ("target", {"warn": 3}),
            ("cap", {"value": 3, "warn": 2}), ("target", {"day": "2026-12-27"}),
            ("day_target", {"value": 3, "pool": "paid", "day": "2026-12-27"}),
        ]
        for kind, fields in cases:
            with self.subTest(kind=kind, fields=fields), self.assertRaises(UsageError):
                self.add(kind, **{"value": None if kind == "hold" else 5, **fields})
        self.assertFalse(self.path.exists())

    def test_shapes_that_are_allowed(self):
        self.add("grant", pool="paid", value=500, until=START + HOUR, now=START,
                 writer=self.writer())
        self.add("cost_hint", value=3, scope={"model": ["a"], "effort": "low"})
        self.add("warn", pool="paid", value=20)
        self.add("target", value=90, due="start+95h")
        self.add("hold", scope={"agent": "w1"})


class GuardTests(RecordCase):
    """Who may write."""

    def test_the_operator_outside_herdr_may_write_anything(self):
        for kind, pool in (("cap", "paid"), ("grant", "paid"), ("target", "main")):
            written = self.add(kind, pool=pool, value=10, until=START + HOUR, writer=self.writer({}))[0]
            self.assertEqual(written["set_by"]["role"], "operator")

    def test_an_empty_pane_id_is_outside_herdr(self):
        self.assertEqual(self.add("hold", writer=self.writer({"HERDR_PANE_ID": ""}), value=None)[0]
                         ["set_by"]["pane"], None)

    def test_the_quartermaster_seat_may_write_but_not_a_cap_or_a_money_raise(self):
        writer = self.writer(self.pane("w1:p1"))
        written = self.add("target", value=91, writer=writer)[0]
        self.assertEqual(written["set_by"], {"address": "bond@qm", "role": "quartermaster", "pane": "w1:p1"})
        self.add("hold", pool="paid", value=None, writer=writer)
        for kind, pool in (("cap", "paid"), ("grant", "paid"), ("target", "paid")):
            with self.subTest(kind=kind), self.assertRaises(FleetError) as caught:
                self.add(kind, pool=pool, value=10, until=START + HOUR, writer=writer)
            self.assertEqual(caught.exception.code, "budget_decision_refused")
            self.assertIn("(Bond)", caught.exception.message)

    def test_every_other_pane_is_refused(self):
        cases = {"other pane": (self.pane("w9:p9"), self.live, self.roles),
                 "herdr down": (self.pane("w1:p1"), None, self.roles),
                 "no holder": (self.pane("w1:p1"), self.live, store.Roles("qm")),
                 "not live": (self.pane("w1:p1"), {"someone": "w1:p1"}, self.roles)}
        for name, (environ, seats, roles) in cases.items():
            with self.subTest(name=name), self.assertRaises(FleetError) as caught:
                self.add("hold", value=None, writer=self.writer(environ, (lambda seats=seats: seats), roles))
            self.assertEqual(caught.exception.code, "budget_decision_refused")
        with self.assertRaises(FleetError):
            self.add("hold", value=None, writer=self.writer(self.pane("w1:p1"), None))

    def test_the_message_names_the_operator_when_there_is_no_holder(self):
        with self.assertRaises(FleetError) as caught:
            self.add("hold", value=None, writer=self.writer(self.pane(), roles=store.Roles("qm")))
        self.assertIn("(the operator)", caught.exception.message)

    def test_the_admiral_holds_the_duty_when_no_quartermaster_is_named(self):
        roles = store.Roles("qm", None, "Rear")
        writer = self.writer(self.pane("w2:p1"), lambda: {"REAR": "w2:p1"}, roles)
        self.assertEqual(self.add("hold", value=None, writer=writer)[0]["set_by"]["role"], "admiral")

    def test_two_spellings_of_the_holder_are_refused_by_name(self):
        seats = {"Bond": "w1:p1", "BOND": "w1:p2"}
        with self.assertRaises(FleetError) as caught:
            self.add("hold", value=None, writer=self.writer(self.pane("w1:p1"), lambda: seats))
        self.assertEqual(caught.exception.candidates, ["BOND", "Bond"])


class QuartermasterCallTests(RecordCase):
    """What the quartermaster may record on its own call."""

    def call(self, kind, **kwargs):
        """Add a record whose source is the quartermaster's call."""
        return self.add(kind, source=CALL, writer=self.writer({}), **kwargs)

    def test_hold_cost_hint_warn_and_a_grant_on_a_plain_pool_are_allowed(self):
        self.call("hold", value=None)
        self.call("cost_hint", value=2, scope={"model": ["a"]})
        self.call("warn", pool="paid", value=5)
        self.call("grant", value=10, until=START + HOUR)

    def test_a_grant_on_a_money_pool_and_a_cap_are_not(self):
        for kind, pool in (("grant", "paid"), ("cap", "paid")):
            with self.subTest(kind=kind), self.assertRaises(UsageError):
                self.call(kind, pool=pool, value=5, until=START + HOUR)

    def test_a_small_target_change_with_the_same_due_time_is_allowed(self):
        self.add("target", value=90, due="start+100h")
        self.call("target", value=91, due="start+100h")
        self.call("target", value=93, due="start+100h")
        for fields in ({"value": 96, "due": "start+100h"}, {"value": 93, "due": "start+50h"}):
            with self.subTest(fields=fields), self.assertRaises(UsageError):
                self.call("target", **fields)

    def test_a_target_change_on_a_pool_with_no_target_is_not_allowed(self):
        with self.assertRaises(UsageError):
            self.call("target", pool="paid", value=5)

    def test_a_ceiling_follows_the_same_rule_and_a_day_target_is_refused(self):
        self.call("ceiling", value=99)
        with self.assertRaises(UsageError):
            self.call("day_target", value=50, day="2026-12-27", until=START + 12 * HOUR)

    def test_the_source_marks_the_request(self):
        self.assertTrue(self.request(source=CALL).quartermaster_call)
        self.assertFalse(self.request().quartermaster_call)


class EndTests(RecordCase):
    """Ending a record."""

    def end(self, selector, writer=None, dry_run=False):
        """End by selector."""
        return store.end(writer or self.writer(), selector, WORDS, self.now, dry_run)

    def test_end_by_id_makes_the_record_history_at_once(self):
        target = self.add("target", value=90)[0]
        ended = self.end([target["id"]])
        self.assertEqual((ended["supersedes"], ended["until"], ended["value"]), (target["id"], instant(START),
                                                                                 90))
        self.assertEqual(store.active(store.load(self.path), START), [])

    def test_end_by_pool_and_type_needs_exactly_one_match(self):
        self.add("target", value=90)
        self.add("hold", scope={"agent": "a"})
        self.add("hold", scope={"agent": "b"})
        self.end(["main", "target"])
        with self.assertRaises(FleetError) as caught:
            self.end(["main", "hold"])
        self.assertEqual((caught.exception.code, len(caught.exception.candidates)), ("record_not_found", 2))
        with self.assertRaises(FleetError):
            self.end(["main", "cap"])
        with self.assertRaises(FleetError):
            self.end(["nope-id"])

    def test_a_day_target_keeps_its_day_and_a_dry_run_changes_nothing(self):
        day = self.add("day_target", value=60, day="2026-12-27", until=START + 12 * HOUR)[0]
        self.end([day["id"]], dry_run=True)
        self.assertEqual(len(store.load(self.path)), 1)
        self.assertEqual(self.end([day["id"]])["day"], "2026-12-27")

    def test_the_guard_applies_to_end(self):
        cap = self.add("cap", pool="paid", value=30)[0]
        with self.assertRaises(FleetError):
            self.end([cap["id"]], self.writer(self.pane("w1:p1")))
        hold = self.add("hold", pool="paid", value=None)[0]
        self.assertEqual(self.end([hold["id"]], self.writer(self.pane("w1:p1")))["set_by"]["role"], "quartermaster")
        grant = self.add("grant", pool="paid", value=5, until=START + HOUR)[0]
        with self.assertRaises(FleetError):
            self.end([grant["id"]], self.writer(self.pane("w1:p1")))

    def test_the_store_is_checked_on_load(self):
        self.path.parent.mkdir(parents=True)
        self.path.write_text("schema: 1\nkind: agent-fleet-budget-records\nrecords:\n  - id: x\n", encoding="utf-8")
        with self.assertRaises(FleetError) as caught:
            store.load(self.path)
        self.assertEqual(caught.exception.code, "file_invalid")
        self.assertIsInstance(datetime.now(), datetime)
