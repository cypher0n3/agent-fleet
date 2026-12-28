"""Tests of the budget part of a seat start.

Cites docs/specs/fleet-budget.md#seat-start, R-FLEET-202, the `SeatStart` protocol of `seat_start.py`.
"""

from agent_fleet_lib import fleet_config
from agent_fleet_lib.errors import FleetError

from .budget_support import START, BudgetCase, budget_policy, budget_records, read_yaml
from .support import load

seat_start = load("budget_seat_start")
WORDS = {"text": "x", "date": "2026-12-27"}
POLICY = """schema: 1
kind: agent-fleet-policy
quartermaster:
  name: Bond
budget:
  pools:
    - name: main
      meter: {command: [m]}
      members:
        - name_pattern: "worker.*"
          tui: claude
        - tui: grok
      coordinators: [worker9]
      allowed_models:
        - model: small
          efforts: [high]
        - model: tiny
"""


class SeatCase(BudgetCase):
    """A fleet configuration with agents, a policy with one pool, and a record writer."""

    policy_text = POLICY

    def setUp(self):
        super().setUp()
        agents = {"worker1": {"tui": "claude", "model": "small", "effort": "high"},
                  "worker2": {"tui": "claude", "model": "big", "effort": "high"},
                  "worker3": {"tui": "claude"},
                  "worker9": {"tui": "claude", "model": "big"},
                  "other": {"tui": "claude", "model": "big"},
                  "scout": {"tui": "GROK", "model": "big"},
                  "lone": {"tui": "claude", "model": "tiny", "effort": "low"}}
        self.config = fleet_config.FleetConfig(self.dir, None, "qm", {"agents": agents})
        self.budget, _ = budget_policy.load(self.dir / "config" / "agent-fleet" / "fleets" / "qm" / "policy.yaml")
        path = self.dir / "state" / "quartermaster" / "budget-records.yaml"
        self.writer = budget_records.Writer(path, budget_records.Roles("qm"), self.budget, {}, None)

    def hold(self, **scope):
        """Add a standing hold."""
        request = budget_records.Request("hold", self.budget.pool("main"), None, scope, None, WORDS)
        return budget_records.add(self.writer, request, self.now, [])[0]

    def check(self, key, override=False, env=None):
        """Run the check as a caller with the given environment."""
        return list(seat_start.check(self.config, {**self.env, **(env or {})}, key, {"budget_override": override},
                                     self.clock).warnings)


class MemberTests(SeatCase):
    """Which seats spend the pool."""

    def test_members_by_name_tui_or_both_and_coordinators_are_left_out(self):
        pool = self.budget.pool("main")
        self.assertTrue(seat_start.is_member(pool, "worker1", "claude"))
        self.assertFalse(seat_start.is_member(pool, "worker1", "grok2"))
        self.assertTrue(seat_start.is_member(pool, "scout", "grok"))
        self.assertFalse(seat_start.is_member(pool, "scout", None))
        self.assertFalse(seat_start.is_member(pool, "other", "claude"))
        self.assertFalse(seat_start.is_member(pool, "worker9", "claude"))


class CheckTests(SeatCase):
    """The refusals and the override."""

    def test_an_allowed_seat_starts(self):
        self.assertEqual(self.check("worker1"), [])
        self.assertEqual(self.check("other"), [])

    def test_a_model_or_effort_outside_the_list_is_refused_with_exit_15(self):
        for key in ("worker2", "worker3"):
            with self.subTest(key=key), self.assertRaises(FleetError) as caught:
                self.check(key)
            self.assertEqual(caught.exception.code, "budget_refused")
            self.assertEqual(caught.exception.details["problems"][0]["rule"], "allowed_models")
            self.assertEqual(caught.exception.exit_code, 15)

    def test_a_hold_refuses_and_names_its_id(self):
        record = self.hold(agent="worker1")
        with self.assertRaises(FleetError) as caught:
            self.check("worker1")
        self.assertIn(record["id"], caught.exception.message)
        self.assertIn("standing", caught.exception.message)

    def test_the_operator_may_override_and_it_is_recorded(self):
        self.hold(agent="worker1")
        warnings = self.check("worker2", override=True)
        self.assertEqual([item["pool"] for item in warnings], ["main"])
        with self.assertRaises(FleetError):
            self.check("worker1")
        found = self.check("worker1", override=True)
        self.assertEqual(len(found), 1)
        log = read_yaml(self.dir / "state" / "fleet-monitor" / "qm" / "event_log.yaml")["events"]
        self.assertEqual([item["event"] for item in log], ["budget_override", "budget_override"])
        self.assertEqual(log[0]["data"]["agent"], "worker2")
        self.assertEqual(START, self.now)

    def test_a_dry_run_records_no_override_event(self):
        self.hold(agent="worker1")
        found = list(seat_start.check(self.config, self.env, "worker1", {"budget_override": True, "dry_run": True},
                                      self.clock).warnings)
        self.assertEqual(len(found), 1)
        self.assertFalse((self.dir / "state" / "fleet-monitor" / "qm" / "event_log.yaml").exists())

    def test_a_pane_caller_may_not_override(self):
        with self.assertRaises(FleetError) as caught:
            self.check("worker2", override=True, env={"HERDR_PANE_ID": "w1:p1"})
        self.assertIn("operator", caught.exception.message)
        self.assertFalse((self.dir / "state" / "fleet-monitor" / "qm" / "event_log.yaml").exists())

    def test_nothing_is_checked_without_a_quartermaster_or_without_a_policy(self):
        file = self.dir / "config" / "agent-fleet" / "fleets" / "qm" / "policy.yaml"
        file.write_text(POLICY.replace("quartermaster:\n  name: Bond\n", ""), encoding="utf-8")
        self.assertEqual(self.check("worker2"), [])
        file.unlink()
        self.assertEqual(self.check("worker2"), [])

    def test_a_policy_or_a_record_store_that_cannot_be_read_refuses(self):
        file = self.dir / "config" / "agent-fleet" / "fleets" / "qm" / "policy.yaml"
        file.write_text("schema: 1\nkind: agent-fleet-policy\nbudget:\n  surprise: 1\n", encoding="utf-8")
        with self.assertRaises(FleetError) as caught:
            self.check("worker1")
        self.assertEqual(caught.exception.code, "budget_refused")
        file.write_text(POLICY, encoding="utf-8")
        store = self.dir / "state" / "quartermaster" / "budget-records.yaml"
        store.parent.mkdir(parents=True, exist_ok=True)
        store.write_text("schema: 1\nkind: agent-fleet-budget-records\nrecords:\n  - id: x\n", encoding="utf-8")
        with self.assertRaises(FleetError) as caught:
            self.check("worker1")
        self.assertIn("cannot be read", caught.exception.message)
