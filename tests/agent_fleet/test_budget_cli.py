"""Tests of the command line of `fleet_budget.py` and `meter_reader.py`.

Cites R-FLEET-059, R-FLEET-077 to R-FLEET-093, R-FLEET-099, R-FLEET-101 to R-FLEET-106, R-FLEET-151 to R-FLEET-156,
R-FLEET-188, R-FLEET-191, R-OUT-001, R-STATE-036, BR-02.
"""

import io
import os
import runpy
import sys
import unittest
from datetime import timedelta
from unittest import mock

from .budget_support import (GOOD_METER, START, BudgetCase, budget_cli as cli, budget_records, instant, meter_cli,
                             read_yaml, reading)
from .support import SCRIPTS_TOOL, Run, load

cli_run = load("cli_run")

HOUR = timedelta(hours=1)


class CliCase(BudgetCase):
    """A runner for both tools with the clock, environment, and seams of the test."""

    def setUp(self):
        super().setUp()
        self.events = []
        self.seats = {"bond": "w1:p1"}
        self.meter_output = (0, GOOD_METER)

    def process(self, env=None, stdin=""):
        """Return the process of one call."""
        seams = cli.Seams(live=lambda: self.seats, audit=lambda event, data: self.events.append((event, data)),
                          run=lambda argv, timeout: self.meter_output, kind_timeouts={"claude": 40})
        return cli.Process(environ={**self.env, **(env or {})}, clock=self.clock, stdin=io.StringIO(stdin), seams=seams)

    def fleet(self, *argv, env=None, stdin="", tool=cli):
        """Run a command of the tool and return what it printed."""
        out, err = io.StringIO(), io.StringIO()
        status = tool.main(list(argv), out, err, self.process(env, stdin))
        return Run(status, out.getvalue(), err.getvalue())

    def meter(self, *argv, **kwargs):
        """Run `meter_reader.py`."""
        return self.fleet(*argv, tool=meter_cli, **kwargs)


class AddTests(CliCase):
    """`add`."""

    def test_add_a_target_records_it_with_the_operators_words(self):
        run = self.fleet("add", "target", "main", "98%", "--source", "go to 98")
        self.assertEqual(run.status, 0)
        item = run.doc["records"][0]
        self.assertEqual((item["type"], item["value"], item["source"]["text"]), ("target", 98, "go to 98"))
        self.assertEqual(run.doc["result"]["outcome"], "created")
        self.assertEqual([note["code"] for note in run.notes], ["defaulted", "normalized"])
        self.assertEqual(self.events[0][0], "budget_add")
        self.assertEqual(self.events[0][1]["name"], "operator")

    def test_the_fleet_comes_from_the_environment_or_a_switch(self):
        self.assertEqual(self.fleet("add", "hold", "main", "--source", "x", env={}).status, 0)
        run = self.fleet("add", "hold", "main", "--source", "x", "--fleet", "qm", env={"FLEET_MONITOR_FLEET": ""})
        self.assertEqual(run.status, 0)
        run = self.fleet("add", "hold", "main", env={"FLEET_MONITOR_FLEET": ""})
        self.assertEqual((run.status, run.error["code"]), (2, "usage"))
        self.assertIn("name the fleet", run.error["message"])

    def test_a_grant_is_recorded_and_its_state_started_when_the_state_file_exists(self):
        self.make_state()
        run = self.fleet("add", "grant", "main", "20", "--until", "24h", "--source", "ok")
        grant_id = run.doc["records"][0]["id"]
        self.assertEqual(self.state_body()["grants"][grant_id]["status"], "granted")
        self.assertEqual(run.doc["records"][0]["until"], instant(START + 24 * HOUR))

    def test_a_grant_leaves_a_missing_state_file_alone(self):
        self.fleet("add", "grant", "main", "20", "--until", "24h")
        self.assertFalse(self.state_path.exists())

    def test_a_dry_run_changes_nothing(self):
        run = self.fleet("add", "hold", "main", "--dry-run")
        self.assertEqual((run.status, run.doc["result"]["outcome"]), (0, "unchanged"))
        self.assertFalse(budget_records.store_path(self.env).exists())
        self.assertEqual(self.events, [])

    def test_the_quartermaster_call_marks_the_source_and_conflicts_with_words(self):
        run = self.fleet("add", "hold", "main", "--quartermaster-call")
        self.assertEqual(run.doc["records"][0]["source"]["text"], budget_records.QUARTERMASTER_CALL)
        run = self.fleet("add", "hold", "main", "--quartermaster-call", "--source", "x")
        self.assertEqual(run.error["code"], "usage")
        run = self.fleet("add", "hold", "main", "--quartermaster-call", "--source-date", "2026-12-01")
        self.assertEqual(run.status, 2)

    def test_a_pane_caller_must_give_words(self):
        run = self.fleet("add", "hold", "main", env={"HERDR_PANE_ID": "w1:p1"})
        self.assertEqual(run.status, 2)
        self.assertIn("give --source", run.error["message"])
        run = self.fleet("add", "hold", "main", "--source", "words", env={"HERDR_PANE_ID": "w1:p1"})
        self.assertEqual(run.status, 0)
        self.assertEqual(run.doc["records"][0]["set_by"]["role"], "quartermaster")

    def test_a_pane_that_is_not_the_quartermaster_is_refused_with_the_budget_exit(self):
        run = self.fleet("add", "hold", "main", "--source", "words", env={"HERDR_PANE_ID": "w9:p9"})
        self.assertEqual((run.status, run.error["code"]), (10, "budget_decision_refused"))

    def test_words_with_line_breaks_are_folded_and_noted(self):
        run = self.fleet("add", "hold", "main", "--source", "one\ntwo", "--source-date", "2026-12-27")
        self.assertEqual(run.doc["records"][0]["source"]["text"], "one / two")
        self.assertEqual([note["code"] for note in run.notes], ["folded_breaks"])
        run = self.fleet("add", "hold", "main", "--source", " \n ")
        self.assertEqual(run.status, 2)

    def test_numbers_and_times_that_are_not_readable_are_usage_errors(self):
        for argv in (["target", "main", "high"], ["target", "main", "90", "--until", "soon"],
                     ["target", "main", "90", "--until", "2026-12-30"], ["hold", "main", "--warn", "x"],
                     ["target", "main", "90", "--due", "later"], ["target", "nope", "90"],
                     ["target", "main", "90", "--due", "start+never"]):
            with self.subTest(argv=argv):
                run = self.fleet("add", *argv, "--source", "x")
                self.assertEqual(run.status, 2, run.out)
        self.assertEqual(self.fleet("add", "bogus", "main").error["code"], "input_unrecognized")

    def test_times_may_be_timestamps_with_or_without_a_zone(self):
        run = self.fleet("add", "hold", "main", "--until", "2026-12-30T08:00:00", "--source", "x")
        self.assertEqual(run.doc["records"][0]["until"], "2026-12-30T03:00:00-05:00")
        run = self.fleet("add", "hold", "main", "--until", "2026-12-30 08:00:00-05:00", "--source", "x")
        self.assertEqual(run.doc["records"][0]["until"], "2026-12-30T08:00:00-05:00")
        run = self.fleet("add", "hold", "main", "--until", "1h30m", "--source", "x")
        self.assertEqual(run.doc["records"][0]["until"], instant(START + 90 * timedelta(minutes=1)))

    def test_due_is_a_start_offset_or_a_time(self):
        run = self.fleet("add", "target", "main", "90", "--due", "start+95h", "--source", "x")
        self.assertEqual(run.doc["records"][0]["due"], "start+95h")
        run = self.fleet("add", "target", "main", "91", "--due", "2026-12-30T08:00:00-05:00", "--source", "x")
        self.assertEqual(run.doc["records"][0]["due"], "2026-12-30T08:00:00-05:00")

    def test_a_day_target_defaults_to_today_and_ends_with_its_day(self):
        run = self.fleet("add", "day_target", "main", "60", "--source", "x")
        item = run.doc["records"][0]
        self.assertEqual((item["day"], item["until"]), ("2026-12-27", "2026-12-28T00:00:00-05:00"))
        self.assertIn("defaulted", [note["code"] for note in run.notes])
        run = self.fleet("add", "day_target", "main", "61", "--day", "2026-12-28", "--source", "x")
        self.assertEqual(run.doc["records"][0]["day"], "2026-12-28")
        for extra in (["--day", "2026-12-01"], ["--day", "soon"], ["--until", "2h"]):
            self.assertEqual(self.fleet("add", "day_target", "main", "60", *extra, "--source", "x").status, 2)

    def test_the_scope_switches_and_cap_extras(self):
        run = self.fleet("add", "cost_hint", "main", "3", "--model", "small", "--effort", "low", "--source", "x")
        self.assertEqual(run.doc["records"][0]["scope"], {"model": ["small"], "effort": "low"})
        run = self.fleet("add", "cap", "paid", "30", "--warn", "25", "--stop-scope", "all", "--scope-fleet", "qm",
                         "--source", "x")
        self.assertEqual([item["type"] for item in run.doc["records"]], ["cap", "warn"])

    def test_a_batch_runs_each_operation(self):
        document = ("- add:\n    type: hold\n    pool: main\n    source: a\n"
                    "- add:\n    type: target\n    pool: main\n    value: 90\n    source: b\n")
        run = self.fleet("--input", "-", stdin=document)
        self.assertEqual(run.status, 0, run.out)
        self.assertEqual([entry["status"] for entry in run.doc["operations"]], ["done", "done"])

    def test_an_unknown_switch_is_refused(self):
        self.assertEqual(self.fleet("add", "hold", "main", "--surprise", "1").status, 2)


class UntilResetTests(CliCase):
    """`--until reset` and the quartermaster's `day_target` call."""

    def store_reading(self, pool="main", used=30):
        """Store a readable reading so a pool has a window."""
        self.meter_output = (0, GOOD_METER.replace("61", str(used)))
        self.make_state()
        self.assertEqual(self.meter(pool).status, 0)

    def test_reset_is_the_end_of_the_pools_window(self):
        self.store_reading()
        run = self.fleet("add", "hold", "main", "--until", "reset", "--source", "x")
        self.assertEqual(run.doc["records"][0]["until"], "2027-01-02T12:00:00-05:00")
        run = self.fleet("add", "hold", "paid", "--until", "reset:main", "--source", "x")
        self.assertEqual(run.doc["records"][0]["until"], "2027-01-02T12:00:00-05:00")

    def test_reset_with_no_reading_or_an_unknown_pool_is_refused(self):
        self.make_state()
        run = self.fleet("add", "hold", "main", "--until", "reset", "--source", "x")
        self.assertEqual((run.status, run.error["code"]), (2, "usage"))
        self.assertEqual(run.error["remedies"][0]["command"][0], "meter_reader.py")
        self.assertEqual(self.fleet("add", "hold", "main", "--until", "reset:nope", "--source", "x").status, 2)

    def day_call(self, value):
        """Record a day_target on the quartermaster's call."""
        return self.fleet("add", "day_target", "main", str(value), "--quartermaster-call")

    def test_a_day_target_call_within_the_points_of_the_computed_line_is_allowed(self):
        self.store_reading(used=30)
        computed = cli.budget_pool.view(
            self.process_pool(), cli.budget_pool.Inputs(self.loaded_budget(), [], self.state.read()["readings"]["main"],
                                                        None, "qm"), self.now).line.target
        self.assertEqual(self.day_call(round(computed + 1, 2)).status, 0)
        run = self.day_call(round(computed + 5, 2))
        self.assertEqual(run.status, 2, run.out)
        self.assertIn("needs the operator's words", run.error["message"])

    def test_a_day_target_call_for_a_pool_with_no_line_is_refused(self):
        self.make_state()
        self.assertEqual(self.day_call(50).status, 2)

    def process_pool(self):
        """Return the declared pool main."""
        return self.loaded_budget().pool("main")

    def loaded_budget(self):
        """Return the policy's budget."""
        return cli.load_policy({}, self.process()).budget


class EndAndListTests(CliCase):
    """`end` and `list`."""

    def test_end_by_id_and_by_pool_and_type(self):
        first = self.fleet("add", "target", "main", "90", "--source", "x").doc["records"][0]["id"]
        run = self.fleet("end", first, "--source", "stop")
        self.assertEqual((run.status, run.doc["result"]["outcome"]), (0, "updated"))
        self.assertEqual(run.doc["result"]["changes"][0]["field"], "until")
        self.assertEqual(self.events[-1], ("budget_end", {"id": first, "name": "operator"}))
        self.fleet("add", "target", "main", "92", "--source", "x")
        self.assertEqual(self.fleet("end", "main", "target").status, 0)
        self.assertEqual(self.fleet("end", "main", "target").error["code"], "record_not_found")

    def test_end_dry_run_and_a_grant_end_settles_the_state(self):
        self.make_state()
        grant = self.fleet("add", "grant", "main", "20", "--until", "24h").doc["records"][0]["id"]
        run = self.fleet("end", grant, "--dry-run")
        self.assertEqual(run.doc["result"]["outcome"], "unchanged")
        self.assertEqual(self.state_body()["grants"][grant]["status"], "granted")
        self.assertEqual(self.fleet("end", grant).status, 0)
        self.assertEqual(self.state_body()["grants"][grant]["status"], "revoked")

    def test_list_shows_active_records_and_grant_status(self):
        self.make_state()
        self.fleet("add", "target", "main", "90", "--source", "x")
        self.fleet("add", "grant", "main", "20", "--until", "1h")
        run = self.fleet("list")
        self.assertEqual(run.doc["summary"]["text"], "2 active records")
        grant = [item for item in run.doc["records"] if item["type"] == "grant"][0]
        self.assertEqual(grant["status"], "granted")
        self.tick(hours=2)
        run = self.fleet("list")
        self.assertEqual(run.doc["summary"]["counts"], {"records": 1})
        everything = self.fleet("list", "--all")
        self.assertEqual(everything.doc["summary"]["text"], "2 records")
        self.assertEqual([item["status"] for item in everything.doc["records"] if item["type"] == "grant"],
                         ["expired"])
        self.assertEqual(self.fleet("list", "--full").doc["summary"]["counts"], {"records": 2})

    def test_list_without_a_state_file_and_with_none_stored(self):
        self.assertEqual(self.fleet("list").doc["summary"]["text"], "0 active records")
        self.fleet("add", "grant", "main", "20", "--until", "1h")
        self.assertEqual(self.fleet("list").doc["records"][0]["status"], "granted")

    def test_a_long_list_is_cut_with_the_way_to_see_the_rest(self):
        for number in range(cli.LIST_CAP + 3):
            added = self.fleet("add", "hold", "main", "--scope-fleet", f"f{number}", "--source", "x")
            self.assertEqual(added.status, 0, added.out)
        document, status, _ = cli_run.run(cli.CLI, cli.handle, ["list"], self.process())
        self.assertEqual((status, len(document["records"]), document["left_out"]), (0, cli.LIST_CAP, 3))
        self.assertEqual(document["remedies"][0]["command"], ["fleet_budget.py", "list", "--all"])


class WindowTests(CliCase):
    """`window` and `meter_reader.py`."""

    def test_window_needs_a_stored_reading(self):
        self.make_state()
        run = self.fleet("window", "main")
        self.assertEqual((run.status, run.error["code"]), (14, "meter_unreadable"))
        self.assertEqual(run.error["remedies"][0]["command"][0], "meter_reader.py")

    def test_the_meter_reader_stores_and_window_prints(self):
        self.make_state()
        run = self.meter("main")
        self.assertEqual((run.status, run.doc["result"]["used"], run.doc["result"]["pool"]), (0, 61, "main"))
        window = self.fleet("window", "main").doc
        self.assertEqual((window["pool"], window["state"], window["expected_hours"]), ("main", "started", 168))
        self.assertEqual(self.events[0][0], "meter")

    def test_the_dry_run_reading_is_marked(self):
        self.make_state()
        run = self.meter("main", "--dry-run")
        self.assertIs(run.doc["result"]["dry_run"], True)

    def test_an_unreadable_meter_is_exit_14_with_its_cause(self):
        self.make_state()
        self.meter_output = (1, "")
        run = self.meter("main")
        self.assertEqual((run.status, run.error["code"], run.error["meter_error"]),
                         (14, "meter_unreadable", "command_failed"))
        self.assertIn("exited 1", run.error["message"])

    def test_the_meter_reader_refuses_a_missing_pool_and_a_note_is_printed(self):
        self.make_state()
        self.assertEqual(self.meter("nope").error["code"], "pool_unknown")
        self.assertEqual(self.meter().error["code"], "input_unrecognized")

    def test_the_state_seam_replaces_the_default_file(self):
        self.make_state()
        seen = []
        seams = cli.Seams(state=lambda environ, fleet: seen.append(fleet) or self.state, run=lambda *_: (0, GOOD_METER))
        process = cli.Process(environ=dict(self.env), clock=self.clock, stdin=io.StringIO(), seams=seams)
        out = io.StringIO()
        self.assertEqual(meter_cli.main(["main"], out, io.StringIO(), process), 0)
        self.assertEqual(seen, ["qm"])


class HelpTests(CliCase):
    """The help documents."""

    def test_help_and_exit_code_help(self):
        for tool in (cli, meter_cli):
            with self.subTest(tool=tool.__name__):
                self.assertEqual(self.fleet("--help", tool=tool).status, 0)
                run = self.fleet("help", "exit-codes", tool=tool)
                self.assertEqual(run.status, 0)
                self.assertIn("15", run.out)
        self.assertEqual(self.fleet("help", "exit-codes", "14").status, 0)

    def test_the_default_process_reads_the_real_one_and_the_default_state_path(self):
        process = cli.Process()
        self.assertIs(process.environ, os.environ)
        self.assertIsNone(process.seams.live)
        self.assertEqual(cli.state_access(cli.Process(environ={"HOME": "/h"}), "f").path.as_posix(),
                         "/h/.local/state/fleet-monitor/f/state.yaml")
        process = cli.Process(environ={"XDG_STATE_HOME": "/s", "HOME": "/h"})
        self.assertEqual(cli.state_access(process, "f").path.as_posix(), "/s/fleet-monitor/f/state.yaml")

    def test_the_default_audit_appends_to_the_event_log(self):
        out = io.StringIO()
        process = cli.Process(environ=dict(self.env), clock=self.clock, stdin=io.StringIO())
        self.assertEqual(cli.main(["add", "hold", "main", "--source", "x"], out, io.StringIO(), process), 0)
        log = self.dir / "state" / "fleet-monitor" / "qm" / "event_log.yaml"
        entry = read_yaml(log)["events"][0]
        self.assertEqual((entry["event"], entry["subject"], entry["data"]["type"]), ("budget_add", "main", "hold"))
        self.assertEqual(entry["data"]["value"], "none")

    def test_main_reads_argv_and_the_real_streams(self):
        out = io.StringIO()
        for tool in (cli, meter_cli):
            with mock.patch.object(sys, "argv", ["tool", "--help"]), mock.patch.object(sys, "stdout", out), \
                    mock.patch.object(sys, "stdin", io.StringIO()):
                self.assertEqual(tool.main(), 0)
        self.assertIn("commands", out.getvalue())

    def test_the_tools_run_as_scripts(self):
        for name in ("fleet_budget.py", "meter_reader.py"):
            out = io.StringIO()
            with mock.patch.object(sys, "argv", [name, "--help"]), mock.patch.object(sys, "stdout", out), \
                    mock.patch.object(sys, "stdin", io.StringIO()):
                with self.assertRaises(SystemExit) as caught:
                    runpy.run_path(str(SCRIPTS_TOOL / name), run_name="__main__")
            self.assertEqual(caught.exception.code, 0)
            self.assertIn("main", runpy.run_path(str(SCRIPTS_TOOL / name)))
        self.assertEqual(reading()["used"], 40)


if __name__ == "__main__":
    unittest.main()
