"""Tests of the meter command allowlist and who may set a meter command.

Cites docs/specs/fleet-budget.md#meter-commands.
"""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from agent_fleet_lib.errors import FleetError, UsageError

from .budget_support import BudgetCase, budget_records, read_yaml
from .support import load

allowlist = load("meter_allowlist")
event_audit = load("event_audit")
ALLOWED = {"meter-x": {"--pool": "pool", "--step": "number", "--mode": ["fast", "slow"], "--json": "none"}}
POOLS = ["main", "paid"]
ROLES = budget_records.Roles("qm", "Bond")


class CheckTests(unittest.TestCase):
    """The command against the entries."""

    def check(self, *command):
        """Check a command."""
        allowlist.check(list(command), ALLOWED, POOLS)

    def test_allowed_commands(self):
        self.check("meter-x")
        self.check("meter-x", "--json", "--pool", "main", "--step", "0.5", "--mode", "fast")
        self.check("meter-x", "--step", "-2")

    def test_the_first_word_that_fails_is_named(self):
        cases = [(("other",), "other"), (("/usr/bin/meter-x",), "/usr/bin/meter-x"), ((), ""),
                 (("meter-x", "--surprise"), "--surprise"), (("meter-x", "--pool", "nope"), "nope"),
                 (("meter-x", "--step", "fast"), "fast"), (("meter-x", "--mode", "turbo"), "turbo"),
                 (("meter-x", "--pool"), "--pool"), (("meter-x", "--js"), "--js"),
                 (("meter-x", "--json", "extra"), "extra")]
        for command, word in cases:
            with self.subTest(command=command), self.assertRaises(UsageError) as caught:
                self.check(*command)
            self.assertEqual(caught.exception.message,
                             f"the meter command {word} is not on the allowlist; the operator sets it")

    def test_the_shipped_list_has_no_entries(self):
        self.assertEqual(allowlist.entries(), {})

    def test_entries_are_read_by_base_name(self):
        with TemporaryDirectory() as folder:
            file = Path(folder) / "list.yaml"
            text = "entries:\n  - executable: meter-x\n    switches:\n      --json: none\n  - executable: bare\n"
            file.write_text(text, encoding="utf-8")
            self.assertEqual(allowlist.entries(file), {"meter-x": {"--json": "none"}, "bare": {}})


class AuthorizeTests(BudgetCase):
    """Who may set a command."""

    def authorize(self, command, env=None, seats=None, allowed="listed"):
        """Authorize a caller."""
        live = (lambda: seats) if seats is not None else None
        return allowlist.authorize({**self.env, **(env or {})}, ROLES, live, command, POOLS,
                                   ALLOWED if allowed == "listed" else allowed)

    def test_the_operator_may_set_any_command(self):
        self.assertEqual(self.authorize(["anything", "--at", "all"])["role"], "operator")

    def test_the_quartermaster_may_set_an_allowed_command_only(self):
        pane, seats = {"HERDR_PANE_ID": "w1:p1"}, {"bond": "w1:p1"}
        self.assertEqual(self.authorize(["meter-x", "--json"], pane, seats)["role"], "quartermaster")
        with self.assertRaises(UsageError):
            self.authorize(["curl", "x"], pane, seats)

    def test_every_other_caller_gets_the_guards_message(self):
        with self.assertRaises(FleetError) as caught:
            self.authorize(["meter-x"], {"HERDR_PANE_ID": "w9:p9"}, {"bond": "w1:p1"})
        self.assertIn("budget decisions belong to the admiral or configured quartermaster (Bond)",
                      caught.exception.message)

    def test_the_default_allowlist_is_the_shipped_one(self):
        pane, seats = {"HERDR_PANE_ID": "w1:p1"}, {"bond": "w1:p1"}
        with self.assertRaises(UsageError):
            self.authorize(["meter-x"], pane, seats, None)


class RecordTests(BudgetCase):
    """The change event."""

    def test_the_event_names_the_pool_and_the_caller_and_shows_each_word_on_one_line(self):
        audit = event_audit.writer(self.env, "qm", self.clock)
        allowlist.record_change(audit, "main", {"address": "operator@qm"}, ["meter-x", "a\nb", "--json"])
        entry = read_yaml(self.dir / "state" / "fleet-monitor" / "qm" / "event_log.yaml")["events"][0]
        self.assertEqual((entry["event"], entry["data"], entry["detail"]),
                         ("meter_command", {"pool": "main", "name": "operator"}, "meter-x a\\nb --json"))
        self.assertEqual(allowlist.single_line("plain"), "plain")
