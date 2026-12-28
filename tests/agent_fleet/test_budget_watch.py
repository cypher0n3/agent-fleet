"""Tests of one tick of the budget watch: alerts, the delivery book, the log lines, the dry run, and the check-in.

Cites R-FLEET-111, R-FLEET-190, R-FLEET-192, R-FLEET-204, R-FLEET-205, R-FLEET-216, R-FLEET-217,
docs/specs/fleet-budget.md#the-watch and #check-in.
"""

import io
import threading
import unittest
from datetime import timedelta

from agent_fleet_lib import locked_file, yaml_subset
from agent_fleet_lib.errors import FleetError

from .budget_support import (START, BudgetCase, budget_cli as cli, budget_watch, instant, meter_cli, owned_state,
                             read_yaml)
from .support import Run, load

watch_crew = load("watch_crew")
budget_tick = load("budget_tick")
watch_outside = load("watch_outside")
HOUR = timedelta(hours=1)
POLICY = """schema: 1
kind: agent-fleet-policy
quartermaster:
  name: Bond
  operator_inbox: {inbox}
  urgent_push: [push-it, --loud]
budget:
  pools:
    - name: main
      meter: {{command: [meter-main]}}
      window_hours: 168
      members:
        - tui: claude
      coordinators: [lead]
      spills_to: paid
      models: [big]
      allowance:
        cheap_models:
          - model: small
          - model: other
    - name: floor
      meter: {{command: [meter-floor]}}
      coordination_only: true
    - name: paid
      unit: amount
      money: true
      meter: {{command: [meter-paid]}}
      amount_alert_percents: [50]
"""
SEAT = watch_crew.Seat
SEATS = [SEAT("w1", "claude", "big", "working", "cap"), SEAT("w2", "claude", "small", "idle", "cap2"),
         SEAT("lead", "claude", None, "idle", None, True), SEAT("cap", "claude", None, "idle", None, True)]


def meter_text(used, start="2026-12-26T12:00:00-05:00", resets="2027-01-02T12:00:00-05:00", key="used_percent",
               extra=""):
    """Return the printed output of a meter."""
    return f"{key}: {used}\nwindow_start: {start}\nresets_at: {resets}\n{extra}"


def read_yaml_front(path):
    """Return the front matter of an inbox file."""
    text = path.read_text(encoding="utf-8")
    return yaml_subset.loads(text.split("---\n", 2)[1])


class WatchCase(BudgetCase):
    """A fleet with three pools, a roster, a sender that records what it sends, and an inbox folder."""

    def setUp(self):
        super().setUp()
        self.inbox = self.dir / "inbox"
        (self.dir / "config" / "agent-fleet" / "fleets" / "qm" / "policy.yaml").write_text(
            POLICY.format(inbox=self.inbox), encoding="utf-8")
        self.events, self.sent, self.pushed = [], [], []
        self.outputs = {"meter-main": (0, meter_text(10)), "meter-floor": (0, meter_text(10)),
                        "meter-paid": (0, meter_text(5, key="used_amount"))}
        self.outcome = {}
        self.seats = list(SEATS)

    def meter_run(self, argv, _timeout):
        """Run a fake meter or the push command."""
        if argv[0] == "push-it":
            self.pushed.append(argv)
            return self.outcome.get("push", 0), ""
        found = self.outputs[argv[0]]
        if isinstance(found, Exception):
            raise found
        return found

    def add_to_main(self, lines):
        """Add lines to the main pool of the policy."""
        path = self.dir / "config" / "agent-fleet" / "fleets" / "qm" / "policy.yaml"
        marker = "      models: [big]"
        path.write_text(path.read_text(encoding="utf-8").replace(marker, f"{marker}\n{lines}"), encoding="utf-8")

    def send(self, name, text):
        """Record a send and return the outcome the test set for the name."""
        self.sent.append((name, text))
        return self.outcome.get(name, "delivered")

    def process(self, env=None):
        """Return the process of one call."""
        seams = cli.Seams(audit=lambda event, data, detail=None: self.events.append((event, data)),
                          run=self.meter_run, roster=lambda fleet: self.seats, send=self.send)
        return cli.Process(environ={**self.env, **(env or {})}, clock=self.clock, stdin=io.StringIO(""), seams=seams)

    def run_tool(self, *argv, env=None):
        """Run `fleet_budget.py`."""
        out, err = io.StringIO(), io.StringIO()
        status = cli.main(list(argv), out, err, self.process(env))
        return Run(status, out.getvalue(), err.getvalue())

    def watch(self, *argv):
        """Run one tick."""
        return self.run_tool("watch", *argv)

    def types(self, run, pool=None):
        """Return the alert types of a tick."""
        return [item["type"] for item in run.doc["alerts"] if pool in (None, item["pool"])]

    def named(self, name):
        """Return the data of the events with the name."""
        return [data for event, data in self.events if event == name]

    def two_ticks(self, first=90, second=93):
        """Run a first tick and, five minutes later, a second one with another value of the main pool."""
        self.outputs["meter-main"] = (0, meter_text(first))
        self.watch()
        self.tick(minutes=5)
        self.outputs["meter-main"] = (0, meter_text(second))
        return self.watch()


class StopTests(WatchCase):
    """Stops, breaches, and the book."""

    def test_the_first_tick_stores_a_sample_and_raises_nothing(self):
        run = self.watch()
        self.assertEqual((run.status, run.doc["alerts"]), (0, []))
        state = budget_watch.load(budget_watch.path(self.env))
        self.assertEqual(state["main"]["last_sample"]["used"], 10)
        self.assertEqual([item["status"] for item in run.doc["pools"]], ["ok", "ok", "ok"])

    def test_a_pool_past_its_line_stops_the_workers_and_breaches(self):
        run = self.two_ticks()
        self.assertEqual(self.types(run, "main"), ["stop", "breach"])
        stop = self.named("stop")[0]
        self.assertEqual((stop["pool"], stop["used"], stop["relays"]), ("main", 93, "bond@qm"))
        self.assertEqual(stop["prompted"], ["w1@qm", "cap@qm", "lead@qm"])
        sent = dict((name, text) for name, text in self.sent if text.startswith("STOP"))
        self.assertIn("Finish your current unit", sent["w1"])
        self.assertIn("workers and routine subagents only", sent["cap"])
        self.assertIn("workers and routine subagents only", sent["bond"])
        self.assertNotIn("w2", sent)
        files = list(self.inbox.glob("*.md"))
        self.assertEqual(len(files), 1)
        front = read_yaml_front(files[0])
        self.assertEqual((front["kind"], front["message_kind"], front["class"], front["state"]),
                         ("agent-fleet-message", "alert", "breach", "open"))
        self.assertRegex(front["key"], r"^budget:main:2026-12-27:")
        self.assertTrue(files[0].stem.endswith("-budget-watch-breach"))
        self.assertIn("BREACH", files[0].read_text(encoding="utf-8").split("\n---\n", 1)[1])
        self.assertEqual(self.pushed[0][:2], ["push-it", "--loud"])
        self.assertEqual(len(self.named("breach")), 1)
        self.assertEqual({item["outcome"] for item in self.named("delivery")}, {"delivered"})

    def test_a_settled_alert_is_not_sent_again(self):
        self.two_ticks()
        sent = len(self.sent)
        self.tick(minutes=5)
        run = self.watch()
        self.assertEqual((run.doc["alerts"], len(self.sent)), ([], sent))
        self.assertEqual(len(self.named("stop")), 1)

    def test_a_blocked_delivery_is_tried_again_and_one_event_marks_each_change(self):
        self.outcome["w1"] = "blocked"
        self.two_ticks()
        self.tick(minutes=5)
        self.outcome["w1"] = "blocked"
        self.watch()
        self.assertEqual([name for name, _ in self.sent].count("w1"), 2)
        self.outcome["w1"] = "delivered"
        self.tick(minutes=5)
        self.watch()
        outcomes = [item["outcome"] for item in self.named("delivery") if item["recipient"] == "w1@qm"]
        self.assertEqual(outcomes, ["blocked", "delivered"])
        self.tick(minutes=5)
        self.watch()
        self.assertEqual([name for name, _ in self.sent].count("w1"), 3)

    def test_a_line_that_moves_by_less_than_restop_points_arms_nothing_new(self):
        self.two_ticks()
        self.tick(hours=2)
        self.watch()
        self.assertEqual(len(self.named("stop")), 1)

    def test_a_day_that_began_past_the_line_is_carried_and_sends_nothing(self):
        self.outputs["meter-main"] = (0, meter_text(105))
        run = self.watch()
        self.assertEqual(self.types(run, "main"), ["carried", "spill"])
        self.assertEqual(([text for _, text in self.sent if text.startswith("STOP")], self.named("carried")[0]["used"]),
                         ([], 105))

    def test_a_new_line_of_the_day_arms_a_new_stop_and_an_old_blocked_alert_is_abandoned_at_midnight(self):
        self.outcome["w1"] = "blocked"
        self.two_ticks()
        self.run_tool("add", "day_target", "main", "95", "--source", "x")
        self.tick(minutes=5)
        self.outputs["meter-main"] = (0, meter_text(96))
        run = self.watch()
        self.assertEqual([item["type"] for item in run.doc["alerts"] if item["pool"] == "main"].count("stop"), 1)
        self.now = START + timedelta(days=1)
        self.outputs["meter-main"] = (0, meter_text(10))
        self.watch()
        states = {item["state"] for item in budget_watch.load(budget_watch.path(self.env))["main"]["book"].values()}
        self.assertIn("abandoned", states)
        self.now = START + timedelta(days=3)
        self.outputs["meter-main"] = (0, meter_text(12))
        self.watch()
        self.assertEqual(budget_watch.load(budget_watch.path(self.env))["main"]["book"], {})

    def test_the_default_sender_leaves_outcomes_unknown_and_the_check_in_shows_the_stop_as_pending(self):
        def process(env=None):
            seams = cli.Seams(audit=lambda event, data, detail=None: self.events.append((event, data)),
                              run=self.meter_run)
            return cli.Process(environ={**self.env, **(env or {})}, clock=self.clock, stdin=io.StringIO(""),
                               seams=seams)

        self.process = process
        self.seats = []
        self.two_ticks()
        run = self.run_tool("check-in")
        self.assertIn("stop_pending", run.doc["pools"][0]["flags"])
        found = {item["outcome"] for item in self.named("delivery") if item["recipient"] != "operator@qm"}
        self.assertEqual(found, {"unknown"})

    def test_a_hard_stop_mode_sends_every_recipient_the_stop_text(self):
        self.add_to_main("      stop_mode: hard")
        self.two_ticks()
        self.assertTrue(all("Finish your current unit" not in text for _, text in self.sent))

    def test_a_quiet_stop_scope_changes_the_text(self):
        self.add_to_main("      stop_scope: all\n      shared: true")
        self.two_ticks()
        sent = dict((name, text) for name, text in self.sent if text.startswith("STOP"))
        self.assertIn("only landings, failures, and operator items", sent["cap"])
        self.assertIn("includes use outside the fleet", sent["w1"])

    def test_the_floor_of_a_coordination_only_pool_goes_to_the_quartermaster_alone(self):
        self.outputs["meter-floor"] = (0, meter_text(90))
        self.watch()
        self.tick(minutes=5)
        self.outputs["meter-floor"] = (0, meter_text(93))
        run = self.watch()
        self.assertEqual(self.types(run, "floor"), ["floor"])
        floor = [item for item in run.doc["alerts"] if item["pool"] == "floor"][0]
        self.assertEqual(floor["recipients"], ["Bond"])
        self.assertIn("what coordination alone reaches", floor["text"])


class OtherAlertTests(WatchCase):
    """Jumps, spills, resets, drift, and the log lines."""

    def test_a_jump_goes_to_the_quartermaster_and_the_captains_of_the_working_seats(self):
        run = self.two_ticks(10, 17)
        self.assertIn("jump", self.types(run, "main"))
        jump = [item for item in run.doc["alerts"] if item["type"] == "jump"][0]
        self.assertEqual(jump["recipients"], ["Bond", "cap"])
        self.assertEqual(self.named("jump")[0], {"pool": "main", "from": 10, "to": 17, "minutes": 5})

    def test_a_jump_with_no_working_seat_goes_to_every_member_captain_but_never_on_a_shared_pool(self):
        self.seats = [watch_crew.Seat("w2", "claude", "small", "idle", "cap2"), SEATS[2]]
        run = self.two_ticks(10, 17)
        jump = [item for item in run.doc["alerts"] if item["type"] == "jump"][0]
        self.assertEqual(jump["recipients"], ["Bond", "cap2"])

    def test_the_first_jump_is_judged_against_the_last_live_reading_when_no_sample_exists(self):
        out = io.StringIO()
        self.assertEqual(meter_cli.main(["main"], out, io.StringIO(), self.process()), 0)
        self.tick(minutes=5)
        self.outputs["meter-main"] = (0, meter_text(20))
        run = self.watch()
        self.assertEqual(self.named("jump")[0]["from"], 10)
        self.assertIn("jump", self.types(run, "main"))

    def test_a_pool_at_100_spills_to_its_paid_pool(self):
        run = self.two_ticks(10, 100)
        spill = [item for item in run.doc["alerts"] if item["type"] == "spill"][0]
        self.assertEqual(spill["recipients"], ["Bond", "cap"])
        self.assertEqual(self.named("spill")[0]["spills_to"], "paid")

    def test_an_amount_pool_alerts_at_its_shares_and_stops_at_its_cap(self):
        self.run_tool("add", "cap", "paid", "10", "--source", "x")
        self.run_tool("add", "warn", "paid", "8", "--source", "x")
        self.outputs["meter-paid"] = (0, meter_text(3, key="used_amount"))
        self.assertEqual(self.types(self.watch(), "paid"), [])
        self.tick(minutes=5)
        self.outputs["meter-paid"] = (0, meter_text(5, key="used_amount"))
        run = self.watch()
        self.assertEqual(self.types(run, "paid"), ["amount"])
        self.tick(minutes=5)
        self.outputs["meter-paid"] = (0, meter_text(9, key="used_amount"))
        run = self.watch()
        self.assertEqual(self.types(run, "paid"), ["amount_warn"])
        self.tick(minutes=5)
        self.outputs["meter-paid"] = (0, meter_text(10, key="used_amount"))
        run = self.watch()
        self.assertEqual(self.types(run, "paid"), ["amount_stop"])
        self.assertEqual(self.named("amount_stop")[0]["cap"], 10)
        self.assertEqual(len(list(self.inbox.glob("*.md"))), 1)

    def test_an_early_reset_with_usage_is_reported_and_one_at_zero_is_not(self):
        self.outputs["meter-main"] = (0, meter_text(40))
        self.watch()
        self.tick(minutes=5)
        later = meter_text(2, start="2026-12-27T10:00:00-05:00", resets="2027-01-03T10:00:00-05:00")
        self.outputs["meter-main"] = (0, later)
        run = self.watch()
        self.assertIn("early_reset", self.types(run, "main"))
        self.assertEqual(self.named("early_reset")[0]["used_before"], 40)
        self.assertEqual(self.named("window_end")[0]["used"], 40)
        self.assertEqual(budget_watch.load(budget_watch.path(self.env))["main"]["last_window"]["used"], 40)

    def test_free_resets_that_can_be_used_or_are_expiring_are_reported(self):
        extra = f"resets_available: 1\nresets_applicable: true\nresets_expire_at: {instant(START + 24 * HOUR)}\n"
        self.outputs["meter-main"] = (0, meter_text(97, extra=extra))
        run = self.watch()
        self.assertIn("reset_usable", self.types(run, "main"))
        self.assertIn("reset_expiring", self.types(run, "main"))
        self.assertEqual(self.named("reset_expiring")[0]["available"], 1)

    def test_a_drifting_window_is_reported_once(self):
        self.outputs["meter-main"] = (0, meter_text(10, resets="2027-01-01T12:00:00-05:00"))
        self.assertIn("window_drift", self.types(self.watch(), "main"))
        self.tick(minutes=5)
        self.assertNotIn("window_drift", self.types(self.watch(), "main"))

    def test_a_new_day_logs_the_day_end_of_the_day_before(self):
        self.watch()
        self.now = START + timedelta(days=1)
        self.outputs["meter-main"] = (0, meter_text(30))
        self.watch()
        self.assertEqual(self.named("day_end")[0]["used"], 10)
        self.assertEqual(self.named("window_end"), [])


class OutageTests(WatchCase):
    """An unreadable meter, the lock, the dry run, and a failing pool."""

    def test_the_meter_goes_down_after_three_failed_reads_and_comes_back_once(self):
        self.outputs["meter-main"] = (1, "")
        for _ in range(4):
            self.tick(minutes=5)
            run = self.watch()
        self.assertEqual(len(self.named("meter_down")), 1)
        self.assertEqual(run.status, 1)
        self.outputs["meter-main"] = (0, meter_text(10))
        self.tick(minutes=5)
        run = self.watch()
        self.assertEqual((len(self.named("meter_up")), run.status), (1, 0))
        self.tick(minutes=5)
        self.watch()
        self.assertEqual(len(self.named("meter_up")), 1)

    def test_a_held_lock_skips_the_tick_with_a_note(self):
        budget_watch.path(self.env).parent.mkdir(parents=True)
        held, done = threading.Event(), threading.Event()

        def hold():
            with locked_file.locked(budget_watch.path(self.env).with_name("budget-watch"), timeout=0):
                held.set()
                done.wait(5)

        thread = threading.Thread(target=hold)
        thread.start()
        held.wait(5)
        run = self.watch()
        done.set()
        thread.join()
        self.assertEqual((run.status, [note["code"] for note in run.notes]), (0, ["skipped_locked"]))
        self.assertFalse(budget_watch.path(self.env).exists())

    def test_a_pool_that_raises_is_shown_as_an_error_and_a_broken_record_store_fails_the_run(self):
        self.outputs["meter-floor"] = OSError("gone")
        run = self.watch()
        self.assertEqual(run.doc["pools"][1]["status"], "unknown")
        self.outputs["meter-floor"] = FleetError("meter_unreadable", "no")
        run = self.watch()
        self.assertEqual([item["status"] for item in run.doc["pools"]][1], "error")
        self.assertEqual(run.status, 1)
        store = self.dir / "state" / "quartermaster" / "budget-records.yaml"
        store.write_text("schema: 1\nkind: agent-fleet-budget-records\nrecords: 4\n", encoding="utf-8")
        self.assertNotEqual(self.watch().status, 0)

    def test_a_failing_push_is_a_blocked_outcome_of_the_operator(self):
        self.outcome["push"] = 1
        self.two_ticks()
        outcomes = [item["outcome"] for item in self.named("delivery") if item["recipient"] == "operator@qm"]
        self.assertEqual(outcomes, ["blocked"])

    def test_a_dry_run_sends_and_writes_nothing_but_the_readings(self):
        self.outputs["meter-main"] = (0, meter_text(90))
        self.watch()
        self.tick(minutes=5)
        self.outputs["meter-main"] = (0, meter_text(93))
        before = budget_watch.path(self.env).read_text(encoding="utf-8")
        run = self.watch("--dry-run")
        self.assertEqual(self.types(run, "main"), ["stop", "breach"])
        self.assertEqual((self.sent, self.pushed, self.named("stop")), ([], [], []))
        self.assertEqual(budget_watch.path(self.env).read_text(encoding="utf-8"), before)
        self.assertTrue(run.doc["dry_run"])
        self.assertTrue(self.state_body()["readings"]["main"]["latest"]["dry_run"])
        self.watch()
        again = self.watch("--dry-run")
        self.assertTrue(all(item.get("already_sent") for item in again.doc["alerts"]))

    def test_a_pool_whose_tick_fails_is_shown_and_the_others_run(self):
        self.outputs["meter-main"] = (0, meter_text(10, resets="2026-12-20T00:00:00-05:00"))
        run = self.watch()
        statuses = {item["pool"]: item["status"] for item in run.doc["pools"]}
        self.assertEqual((statuses["floor"], statuses["paid"], run.status), ("ok", "ok", 1))
        self.assertNotEqual(statuses["main"], "ok")


class CheckInTests(WatchCase):
    """`check-in` and `hints`."""

    def test_the_check_in_lists_every_pool_the_records_and_the_alerts_of_today(self):
        self.run_tool("add", "cap", "paid", "10", "--source", "x")
        self.two_ticks()
        run = self.run_tool("check-in")
        self.assertEqual(run.status, 0)
        doc = run.doc
        self.assertEqual([item["pool"] for item in doc["pools"]], ["main", "floor", "paid"])
        self.assertEqual(doc["records"][0]["type"], "cap")
        self.assertEqual({item["type"] for item in doc["alerts_today"]}, {"stop", "breach", "amount"})
        main = doc["pools"][0]
        for key in ("day_target", "mark", "pace", "projection", "flags", "last_window"):
            self.assertIn(key, main)
        paid = doc["pools"][2]
        self.assertEqual((paid["unit"], paid["budget"], paid["thresholds"]["cap"]), ("amount", 10, 10))
        pace = read_yaml(self.dir / "state" / "quartermaster" / "pace.yaml")
        self.assertEqual((pace["kind"], pace["generated_at"]), ("agent-fleet-pace", doc["generated_at"]))

    def test_a_pool_under_its_line_has_no_pending_stop(self):
        self.watch()
        self.assertNotIn("stop_pending", self.run_tool("check-in").doc["pools"][0]["flags"])

    def test_a_stop_not_yet_delivered_shows_as_pending_and_a_stale_pool_exits_1(self):
        self.outcome["w1"] = "blocked"
        self.two_ticks()
        self.assertIn("stop_pending", self.run_tool("check-in").doc["pools"][0]["flags"])
        self.assertEqual(self.run_tool("check-in").doc["pools"][1]["flags"], [])
        self.outcome["w1"] = "delivered"
        self.tick(minutes=5)
        self.watch()
        self.assertNotIn("stop_pending", self.run_tool("check-in").doc["pools"][0]["flags"])
        self.tick(hours=3)
        run = self.run_tool("check-in")
        self.assertEqual((run.status, run.doc["pools"][0]["status"]), (1, "stale"))

    def test_hints_show_the_record_else_the_learned_value_else_nothing(self):
        self.make_state()
        self.state.update("notional", lambda values: values.update(
            main={**owned_state.empty_pool_notional(), "burn": {"small": {"": [2.0, 4.0, 3.0]}}}))
        self.run_tool("add", "cost_hint", "main", "5", "--model", "tiny", "--effort", "low", "--source", "x")
        run = self.run_tool("hints", "main")
        shown = {(item["model"], item["effort"]): item for item in run.doc["hints"]}
        self.assertEqual(shown[("tiny", "low")]["source"], "record")
        small = shown[("small", None)]
        self.assertEqual((small["points_per_hour"], small["source"]), (3.0, "learned"))
        self.assertEqual(shown[("other", None)]["note"], "no record and no measurement, so no hint")
        self.assertNotIn("note", run.doc)
        self.add_to_main("      shared: true")
        self.assertIn("shared pool has no learned value", self.run_tool("hints", "main").doc["note"])


class OutsideTests(unittest.TestCase):
    """The default inbox writer and push command."""

    def test_no_folder_and_no_command_mean_no_inbox_and_no_push(self):
        self.assertIsNone(watch_outside.file_inbox(None, "qm", None))
        self.assertIsNone(watch_outside.command_push(()))

    def test_a_push_that_cannot_run_is_blocked(self):
        def fail(argv, timeout):
            raise OSError(f"{argv} {timeout}")

        self.assertEqual(watch_outside.command_push(("x",), fail)("text"), "blocked")
        self.assertEqual(watch_outside.command_push(("x",), lambda argv, timeout: (0, ""))("text"), "delivered")
