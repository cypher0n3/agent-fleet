"""Shared helpers of the budget and notes tests: a scratch state root, a fixed zone and clock, a policy."""

import os
import shutil
import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from agent_fleet_lib import envelope, time_forms, yaml_subset

from .support import load

monitor_state = load("monitor_state")
owned_state = load("owned_state")
state_access = load("state_access")
budget_policy = load("budget_policy")
budget_records = load("budget_records")
budget_readings = load("budget_readings")
budget_windows = load("budget_windows")
budget_cli = load("budget_cli")
budget_watch = load("budget_watch")
grant_state = load("grant_state")
meter = load("meter")
meter_cli = load("meter_cli")
notional_gate = load("notional_gate")
notify_notes = load("notify_notes")
pool_tasks = load("pool_tasks")

GOOD_METER = ("used_percent: 61\nwindow_start: 2026-12-26T12:00:00-05:00\n"
              "resets_at: 2027-01-02T12:00:00-05:00\n")
ZONE = timezone(timedelta(hours=-5))
START = datetime(2026, 12, 27, 10, 0, 0, tzinfo=ZONE)
POLICY = """schema: 1
kind: agent-fleet-policy
quartermaster:
  name: Bond
admiral:
  name: Rear
budget:
  over_pace_percent: 5
  small_adjustment_max_percent: 2
  pools:
    - name: main
      meter:
        command: [meter-main, --json]
        timeout_seconds: 5
      window_hours: 168
      allowance:
        reserve_percent: 10
        reset_eve_hours: 12
        burn_check_minutes: 15
        cheap_models:
          - model: small
          - model: tiny
            effort: low
    - name: paid
      money: true
      unit: amount
      meter:
        command: [meter-paid]
    - name: plain
      meter:
        command: [meter-plain]
"""


def instant(moment):
    """Return a datetime in the stored form."""
    return time_forms.format_instant(moment)


class BudgetCase(unittest.TestCase):
    """A scratch root with the environment of a host, a zone of -05:00, and a clock the test moves."""

    policy_text = POLICY

    def setUp(self):
        previous = os.environ.get("TZ")
        os.environ["TZ"] = "Etc/GMT+5"
        time.tzset()
        self.addCleanup(self._restore_zone, previous)
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp)
        self.dir = Path(tmp).resolve()
        self.env = {"HOME": str(self.dir), "XDG_CONFIG_HOME": str(self.dir / "config"),
                    "XDG_STATE_HOME": str(self.dir / "state"), "FLEET_MONITOR_FLEET": "qm"}
        folder = self.dir / "config" / "agent-fleet" / "fleets" / "qm"
        folder.mkdir(parents=True)
        (folder / "policy.yaml").write_text(self.policy_text, encoding="utf-8")
        self.now = START
        self.state_path = self.dir / "state" / "fleet-monitor" / "qm" / "state.yaml"
        self.state = state_access.StateAccess(self.state_path, self.clock)

    @staticmethod
    def _restore_zone(previous):
        if previous is None:
            os.environ.pop("TZ", None)
        else:
            os.environ["TZ"] = previous
        time.tzset()

    def clock(self):
        """Return the test's current time."""
        return self.now

    def tick(self, **delta):
        """Move the clock forward."""
        self.now += timedelta(**delta)

    def make_state(self, **keys):
        """Write a monitor state file holding the given keys (the others empty) and return its access."""
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        body = monitor_state.new_body(instant(self.now))
        body.update(keys)
        envelope.save(self.state_path, monitor_state.SCHEMA, body)
        return self.state

    def state_body(self):
        """Return the stored state keys."""
        return self.state.read()


def reading(used=40, start=None, resets=None, read_at=None, **fields):
    """Return an ok reading dict in the stored form."""
    start = start or START - timedelta(hours=24)
    return {"read_at": instant(read_at or START), "result": "ok", "dry_run": False, "type": "used_percent",
            "used": used, "start": instant(start), "resets": instant(resets or start + timedelta(hours=168)),
            "drift": "none", "early_reset": False, **fields}


def read_yaml(path):
    """Return the parsed text of a file."""
    return yaml_subset.loads(Path(path).read_text(encoding="utf-8"))
