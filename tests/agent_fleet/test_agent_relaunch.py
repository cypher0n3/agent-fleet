"""Tests of `fleet_agents.py agent relaunch`, `stop`, and `temp`.

Cites R-FLEET-124, R-FLEET-133 to R-FLEET-135, R-FLEET-221, R-FLEET-241 to R-FLEET-243, and the relaunch order of
docs/specs/fleet-config.md#agent-tool. A fake herdr says what herdr answers.
"""

import json
import unittest
from unittest import mock

from agent_fleet_lib import time_forms, yaml_subset

from .support import FakeHerdr, chooses, load, warns
from .test_agent_launch import LaunchCase

state_paths, monitor_state, trust_grant, temp_agents, tuis = (load(name) for name in (
    "state_paths", "monitor_state", "trust_grant", "temp_agents", "tuis"))


class RelaunchCase(LaunchCase):
    """A running agent `ada` of the verified TUI `pilot`, whose home the claude record trusts."""

    def setUp(self):
        super().setUp()
        self.home().mkdir()
        self.trust(self.home())

    def row(self, name="ada", pane="w1:p1", session="S1", **extra):
        """Return herdr's row of a running agent."""
        found = {"name": name, "pane_id": pane, "agent": "pilot", "cwd": str(self.home(name)),
                 "agent_status": "idle", **extra}
        return {**found, **({"agent_session": {"value": session}} if session else {})}

    def seat(self, session=None):
        """Write a monitor state file whose seat of `ada` holds this session record."""
        path = state_paths.state_file(self.env, "demo")

        def create(body):
            body["seats"].setdefault("ada@demo", {"state": "ready"})

        def record(body):
            body["seats"]["ada@demo"]["session"] = session

        at = time_forms.format_instant(self.now)
        monitor_state.update(path, "seat_watch", create, at)
        if session:
            monitor_state.update(path, "fleet_agents", record, at)

    def stored(self):
        """Return the stored session record of the seat of `ada`."""
        return monitor_state.load(state_paths.state_file(self.env, "demo"))["seats"]["ada@demo"].get("session")

    def go(self, *argv, rows=None, fake=None, **kwargs):
        """Run `agent ARGV` against a fake herdr with `ada` running (or these rows); return the run and the fake."""
        fake = fake or FakeHerdr([self.row()] if rows is None else rows)
        return self.agent(*argv, herdr=fake, **kwargs), fake


class StopTests(RelaunchCase):
    """`agent stop`."""

    def test_the_exit_line_is_sent_and_the_pane_is_left_open(self):
        self.seat()
        run, fake = self.go("stop", "ada")
        self.assertEqual(run.status, 0, run.out)
        result = run.doc["result"]
        self.assertEqual((result["outcome"], result["session"], result["pane"]), ("stopped", "S1", "w1:p1"))
        self.assertEqual(fake.calls, [("ready_to_exit", "ada"), ("send", "ada", "/quit", True, True, False),
                                      ("offline", "ada", "w1:p1")])
        self.assertEqual([(item[1], item[2]) for item in self.events()],
                         [("checked", "pending"), ("exit_sent", "pending"), ("stop", "ok")])
        self.assertEqual(self.stored(), {"state": "known", "id": "S1"})

    def test_a_dry_run_prints_the_command_and_changes_nothing(self):
        run, fake = self.go("stop", "ada", "--dry-run")
        self.assertEqual(run.doc["result"]["outcome"], "unchanged")
        self.assertEqual(run.doc["result"]["commands"][0]["argv"][:4], ["herdr_send.py", "prompt", "ada", "--text"])
        self.assertEqual(fake.calls, [("ready_to_exit", "ada")])
        self.assertEqual(self.events(), [])

    def test_the_refusals_close_nothing(self):
        absent, _ = self.go("stop", "ada", rows=[])
        self.assertEqual((absent.status, absent.error["code"]), (1, "target_missing"))
        busy, fake = self.go("stop", "ada", fake=FakeHerdr([self.row()], check="working"))
        self.assertEqual((busy.status, busy.error["code"], busy.error["result"]), (14, "not_ready", "working"))
        self.assertEqual([call[0] for call in fake.calls], ["ready_to_exit"])
        self.assertEqual(self.go("stop", "cy", rows=[self.row("cy")])[0].error["code"], "template_unconfirmed")

    def test_a_tui_with_no_quit_line_cannot_be_exited_by_the_tool(self):
        run, _ = self.go("stop", "bob", rows=[self.row("bob")])
        self.assertEqual((run.status, run.error["code"]), (10, "quit_unknown"))

    def test_a_refused_send_and_a_pane_that_never_clears(self):
        refused, _ = self.go("stop", "ada", fake=FakeHerdr([self.row()], sent="refused"))
        self.assertEqual((refused.status, refused.error["code"]), (14, "exit_failed"))
        again, fake = self.go("stop", "ada", fake=FakeHerdr([self.row()], offline=[False, True]))
        self.assertEqual(again.status, 0, again.out)
        self.assertEqual([call[4:] for call in fake.calls if call[0] == "send"], [(True, False), (True, True)])
        stuck, _ = self.go("stop", "ada", fake=FakeHerdr([self.row()], offline=False))
        self.assertEqual((stuck.status, stuck.error["code"]), (14, "ready_timeout"))
        self.assertEqual(self.events()[-1], ("agent_stop", "exit_sent", "failed"))

    def test_a_stop_without_a_herdr_session_keeps_the_record_and_names_the_caller_rule(self):
        self.seat({"state": "known", "id": "OLD"})
        run, _ = self.go("stop", "ada", rows=[self.row(session=None)])
        self.assertEqual(run.doc["result"]["session"], None)
        self.assertEqual(self.stored(), {"state": "known", "id": "OLD"})


class RelaunchTests(RelaunchCase):
    """`agent relaunch` of an agent that is running."""

    def test_the_exit_runs_and_the_agent_starts_again_resuming_the_live_session(self):
        run, fake = self.go("relaunch", "ada")
        self.assertEqual(run.status, 0, run.out)
        result = run.doc["result"]
        self.assertEqual((result["outcome"], result["session"], result["session_kind"]),
                         ("relaunched", "S1", "resumed"))
        self.assertEqual([call[0] for call in fake.calls],
                         ["ready_to_exit", "send", "offline", "enter_home", "start", "send"])
        self.assertEqual(fake.calls[3], ("enter_home", "w1:p1", str(self.home())))
        self.assertEqual(fake.calls[4][4], ["--fixed", "--resume", "S1", "--model", "big", "--x"])
        self.assertEqual([(item[0], item[1]) for item in self.events()],
                         [("agent_relaunch", "checked"), ("agent_relaunch", "exit_sent"), ("agent_relaunch", "stop"),
                          ("agent_relaunch", "start")])

    def test_the_chosen_backend_is_passed_to_the_start_and_recorded_but_not_on_a_dry_run(self):
        chosen = chooses("gpu-a")
        seats = load("backend_seats").seats_path(self.env)
        self.go("relaunch", "ada", "--dry-run", seat_start=chosen)
        self.assertFalse(seats.exists())
        _, fake = self.go("relaunch", "ada", seat_start=chosen)
        self.assertEqual(fake.calls[4][4], ["--fixed", "--resume", "S1", "--model", "big", "--backend", "gpu-a", "--x"])
        self.assertEqual([row["backend"] for row in yaml_subset.loads(seats.read_text(encoding="utf-8"))["seats"]],
                         ["gpu-a"])

    def test_the_backend_is_recorded_when_the_restarted_agent_does_not_show_ready(self):
        seats = load("backend_seats").seats_path(self.env)
        run, _ = self.go("relaunch", "ada", fake=FakeHerdr([self.row()], ready=False), seat_start=chooses("gpu-a"))
        self.assertEqual(run.error["code"], "ready_timeout")
        self.assertEqual([row["backend"] for row in yaml_subset.loads(seats.read_text(encoding="utf-8"))["seats"]],
                         ["gpu-a"])

    def test_the_override_warnings_of_the_seat_start_are_in_the_document(self):
        warn = [{"code": "budget_override", "subject": "main", "message": "hold h1"}]
        for argv in (("relaunch", "ada"), ("relaunch", "ada", "--dry-run")):
            run, _ = self.go(*argv, seat_start=warns(warn))
            self.assertEqual((run.status, run.doc["warnings"]), (0, warn), argv)
        self.assertNotIn("warnings", self.go("relaunch", "ada")[0].doc)

    def test_clean_session_and_the_stored_record_choose_the_session(self):
        self.assertEqual(self.go("relaunch", "ada", "--clean")[0].doc["result"]["session"], None)
        run, fake = self.go("relaunch", "ada", "--session", "GIVEN")
        self.assertEqual(run.doc["result"]["session"], "GIVEN")
        self.assertIn("GIVEN", next(call for call in fake.calls if call[0] == "start")[4])
        self.seat({"state": "known", "id": "STORED"})
        run, fake = self.go("relaunch", "ada", rows=[self.row(session=None)])
        self.assertEqual(run.doc["result"]["session"], "STORED")
        self.assertEqual(self.stored(), {"state": "known", "id": "STORED"})

    def test_a_clean_start_records_unknown_and_a_resume_records_known_after_it_succeeds(self):
        self.seat({"state": "known", "id": "OLD"})
        self.go("relaunch", "ada", "--clean")
        self.assertEqual(self.stored(), {"state": "unknown", "id": None})
        self.go("relaunch", "ada", "--session", "NEW")
        self.assertEqual(self.stored(), {"state": "known", "id": "NEW"})
        self.go("relaunch", "ada", "--session", "LOST", fake=FakeHerdr([self.row()], ready=False))
        self.assertEqual(self.stored(), {"state": "known", "id": "NEW"})

    def test_an_unknown_or_missing_record_starts_clean_with_the_clean_fallback_note(self):
        run, _ = self.go("relaunch", "ada", rows=[self.row(session=None)])
        self.assertEqual((run.doc["result"]["session"], run.doc["result"]["session_kind"]), (None, "clean"))
        self.assertEqual(run.notes[0]["code"], "clean_fallback")
        self.seat({"state": "unknown", "id": None})
        self.assertEqual(self.go("relaunch", "ada", rows=[self.row(session=None)])[0].notes[0]["code"],
                         "clean_fallback")

    def test_a_pending_record_is_refused_before_anything_closes(self):
        self.seat({"state": "pending", "id": None})
        run, fake = self.go("relaunch", "ada", rows=[self.row(session=None)])
        self.assertEqual((run.status, run.error["code"]), (10, "session_pending"))
        self.assertEqual(fake.calls, [])
        self.assertEqual(self.go("relaunch", "ada", "--clean", rows=[self.row(session=None)])[0].status, 0)

    def test_a_tui_with_no_trust_step_needs_no_record_check(self):
        self.home("dee").mkdir()
        run, _ = self.go("relaunch", "dee", "--dry-run", rows=[self.row("dee")])
        self.assertEqual(run.doc["result"]["trust"], "trusted")

    def test_a_dry_run_shows_the_exit_the_start_and_the_trust_and_changes_nothing(self):
        run, fake = self.go("relaunch", "ada", "--dry-run")
        result = run.doc["result"]
        self.assertEqual((result["outcome"], result["trust"]), ("unchanged", "trusted"))
        self.assertEqual([item["argv"][0] for item in result["commands"]], ["herdr_send.py", "herdr", "herdr_send.py"])
        self.assertEqual(fake.calls, [("ready_to_exit", "ada")])
        self.assertEqual(self.events(), [])

    def test_the_pre_exit_checks_refuse_and_close_nothing(self):
        busy, fake = self.go("relaunch", "ada", fake=FakeHerdr([self.row()], check="typed_text"))
        self.assertEqual((busy.status, busy.error["code"]), (14, "not_ready"))
        self.assertEqual([call[0] for call in fake.calls], ["ready_to_exit"])
        self.assertEqual(self.go("relaunch", "bob", rows=[self.row("bob")])[0].error["code"], "quit_unknown")
        refused, _ = self.go("relaunch", "ada", seat_start=self.refuse)
        self.assertEqual(refused.error["code"], "budget_refused")

    @staticmethod
    def refuse(_config, _environ, key, _overrides):
        """A seat-start check that refuses."""
        raise load("agent_launch").FleetError("budget_refused", "no room", subject=key)

    def test_a_failed_exit_stops_before_the_start(self):
        run, fake = self.go("relaunch", "ada", fake=FakeHerdr([self.row()], offline=False))
        self.assertEqual((run.status, run.error["code"]), (14, "ready_timeout"))
        self.assertNotIn("start", [call[0] for call in fake.calls])


class TrustBeforeExitTests(RelaunchCase):
    """The trust record before an up relaunch (docs/specs/fleet-config.md#trust-before-the-exit)."""

    def distrust(self):
        """Write a record that does not cover the home."""
        (self.dir / ".claude.json").write_text(json.dumps({"projects": {}}), encoding="utf-8")

    def test_an_untrusted_home_is_refused_in_a_dry_run_too_and_nothing_closes(self):
        self.distrust()
        for argv in (("relaunch", "ada"), ("relaunch", "ada", "--dry-run")):
            run, fake = self.go(*argv)
            self.assertEqual((run.status, run.error["code"]), (10, "trust_refused"))
            self.assertEqual([call[0] for call in fake.calls], ["ready_to_exit"])
        self.assertEqual(self.events(), [])

    def test_another_seat_in_the_home_or_an_unreadable_record_lets_it_go_on(self):
        self.distrust()
        other = {**self.row("other"), "cwd": str(self.home())}
        run, _ = self.go("relaunch", "ada", "--dry-run", rows=[self.row(), other])
        self.assertEqual(run.doc["result"]["trust"], "running in the home")
        (self.dir / ".claude.json").unlink()
        run, _ = self.go("relaunch", "ada", "--dry-run")
        self.assertEqual(run.doc["result"]["trust"], "not checked")

    def test_the_trust_switch_writes_the_record_after_the_checks_and_before_the_start(self):
        self.distrust()
        main = self.dir / "main"
        (self.dir / ".claude.json").write_text(json.dumps({"projects": {str(main): {"hasTrustDialogAccepted": True}}}),
                                               encoding="utf-8")
        with mock.patch.object(trust_grant.trust_repo, "main_checkout", return_value=main):
            dry, _ = self.go("relaunch", "ada", "--trust", "--dry-run")
            self.assertEqual(dry.doc["result"]["trust_grant"]["action"], "write")
            self.assertNotIn(str(self.home()), (self.dir / ".claude.json").read_text(encoding="utf-8"))
            run, _ = self.go("relaunch", "ada", "--trust")
        self.assertEqual(run.status, 0, run.out)
        self.assertEqual(run.doc["result"]["trust_grant"]["main_checkout"], str(main))
        projects = json.loads((self.dir / ".claude.json").read_text(encoding="utf-8"))["projects"]
        self.assertTrue(projects[str(self.home())]["hasTrustDialogAccepted"])
        log = yaml_subset.loads(state_paths.event_log_file(self.env, "demo").read_text(encoding="utf-8"))["events"]
        self.assertEqual([item["event"] for item in log][:3], ["agent_trust", "agent_relaunch", "agent_relaunch"])
        self.assertEqual(log[0]["data"]["home"], str(self.home()))

    def test_an_unproven_switch_refuses_before_the_exit(self):
        self.distrust()
        with mock.patch.object(trust_grant.trust_repo, "main_checkout", return_value=None):
            run, fake = self.go("relaunch", "ada", "--trust")
        self.assertEqual((run.status, run.error["code"]), (10, "trust_refused"))
        self.assertEqual([call[0] for call in fake.calls], ["ready_to_exit"])


class FailureTests(RelaunchCase):
    """What a relaunch does when a step fails: nothing closes early, and the live session is kept."""

    def test_an_unreadable_event_log_refuses_before_the_exit_is_sent(self):
        path = state_paths.event_log_file(self.env, "demo")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("not: [valid", encoding="utf-8")
        run, fake = self.go("relaunch", "ada")
        self.assertNotEqual(run.status, 0)
        self.assertEqual([call[0] for call in fake.calls], ["ready_to_exit"])
        stop, fake = self.go("stop", "ada")
        self.assertNotEqual(stop.status, 0)
        self.assertEqual([call[0] for call in fake.calls], ["ready_to_exit"])

    def test_the_pending_event_names_the_pane_and_comes_before_the_exit(self):
        self.go("relaunch", "ada")
        log = yaml_subset.loads(state_paths.event_log_file(self.env, "demo").read_text(encoding="utf-8"))["events"]
        self.assertEqual((log[0]["event"], log[0]["data"]["step"], log[0]["data"]["outcome"], log[0]["data"]["pane"]),
                         ("agent_relaunch", "checked", "pending", "w1:p1"))

    def test_a_record_that_is_not_strict_json_refuses_the_trust_switch_before_anything_closes(self):
        main = self.dir / "main"
        text = '{"projects": {"%s": {"hasTrustDialogAccepted": true}}, "projects": {}}' % main
        (self.dir / ".claude.json").write_text(text, encoding="utf-8")
        with mock.patch.object(trust_grant.trust_repo, "main_checkout", return_value=main):
            for argv in (("relaunch", "ada", "--trust"), ("relaunch", "ada", "--trust", "--dry-run")):
                run, fake = self.go(*argv)
                self.assertEqual((run.status, run.error["code"]), (10, "trust_refused"), argv)
                self.assertEqual([call[0] for call in fake.calls], ["ready_to_exit"])
        self.assertEqual(self.events(), [])
        self.assertEqual((self.dir / ".claude.json").read_text(encoding="utf-8"), text)
        (self.dir / ".claude.json").unlink()
        with mock.patch.object(trust_grant.trust_repo, "main_checkout", return_value=main):
            self.assertEqual(self.go("relaunch", "ada", "--trust", "--dry-run")[0].error["code"], "trust_refused")

    def test_a_failed_start_keeps_the_live_session_and_lists_only_the_naming_command(self):
        run, _ = self.go("relaunch", "ada", fake=FakeHerdr([self.row()], ready=False))
        self.assertEqual((run.status, run.error["code"]), (14, "ready_timeout"))
        self.assertEqual([item["argv"][0] for item in run.error["remaining"]], ["herdr_send.py"])
        self.assertEqual(run.error["remedies"][0]["command"][:3], ["herdr_send.py", "prompt", "ada"])
        self.assertEqual(run.error["session"], "S1")
        self.assertEqual(self.stored(), {"state": "known", "id": "S1"})

    def test_a_start_that_herdr_rejects_after_the_exit_carries_the_session_and_logs_the_failure(self):
        error = load("agent_launch").FleetError("herdr_error", "no such pane")
        run, _ = self.go("relaunch", "ada", fake=FakeHerdr([self.row()], start_error=error))
        self.assertEqual((run.status, run.error["code"], run.error["session"]), (1, "herdr_error", "S1"))
        self.assertEqual(run.error["remaining"][0]["argv"][0], "herdr_send.py")
        self.assertEqual(self.events()[-1], ("agent_relaunch", "start", "failed"))
        self.assertEqual(self.stored(), {"state": "known", "id": "S1"})

    def test_an_exit_that_never_clears_prints_the_start_commands_with_the_session(self):
        run, _ = self.go("relaunch", "ada", fake=FakeHerdr([self.row()], offline=False))
        self.assertEqual(run.error["code"], "ready_timeout")
        self.assertEqual(run.error["session"], "S1")
        start = run.error["remaining"][0]["argv"]
        self.assertEqual(start[:3], ["herdr", "agent", "start"])
        self.assertEqual(start[start.index("--resume") + 1], "S1")
        self.assertEqual(self.stored(), {"state": "known", "id": "S1"})


class QuitLineCase(RelaunchCase):
    """A TUI that prints its session on exit: the herdr start echo, the screens, and the agent homes; no tests."""

    OLD = ["old output"]
    ECHO = "herdr agent start hal --kind quitter --pane w1:p1 --timeout 60000"
    RESUME = ECHO + " -- --resume ID1"

    def setUp(self):
        super().setUp()
        for name in ("hal", "ivy"):
            self.home(name).mkdir()

    def screens(self, *later, **says):
        """Return a fake herdr with `hal` up and these screen reads: the first two show the old output."""
        row = self.row("hal", session=says.pop("session", None), **says)
        return FakeHerdr([row], screen=[self.OLD, self.OLD, *later])

    def seat_of(self, name, session):
        """Write a seat record of `name` with this session record."""
        path = state_paths.state_file(self.env, "demo")
        at = time_forms.format_instant(self.now)

        def create(body):
            body["seats"].setdefault(f"{name}@demo", {"state": "ready"})

        def record(body):
            body["seats"][f"{name}@demo"]["session"] = session

        monitor_state.update(path, "seat_watch", create, at)
        monitor_state.update(path, "fleet_agents", record, at)

    def stored_of(self, name):
        """Return the stored session record of a seat."""
        return monitor_state.load(state_paths.state_file(self.env, "demo"))["seats"][f"{name}@demo"]["session"]


class QuitLineTests(QuitLineCase):
    """A TUI whose exit prints its session (`quit_line`), the prompt an exit opens (`exit_prompt`), and `--wait`."""

    def test_the_session_is_read_from_the_lines_the_exit_added_and_resumed(self):
        run, fake = self.go("relaunch", "hal", fake=self.screens([*self.OLD, self.ECHO, "resume QID"]))
        self.assertEqual(run.status, 0, run.out)
        result = run.doc["result"]
        self.assertEqual((result["session"], result["session_kind"]), ("QID", "resumed"))
        start = next(call for call in fake.calls if call[0] == "start")
        self.assertEqual(start[4], ["--resume", "QID"])
        self.assertEqual(result["commands"][0]["argv"][0], "herdr_send.py")
        self.assertEqual(result["commands"][1]["argv"][:3], ["herdr", "agent", "start"])
        self.assertIn("QID", result["commands"][1]["argv"])
        self.assertEqual(monitor_state.load(state_paths.state_file(self.env, "demo"))["seats"]["hal@demo"]["session"],
                         {"state": "known", "id": "QID"})

    def test_a_refused_exit_clears_the_pending_session_it_set(self):
        row = self.row("hal", session=None)
        run, _ = self.go("relaunch", "hal", fake=FakeHerdr([row], sent="refused", screen=[self.OLD]))
        self.assertEqual(run.error["code"], "exit_failed")
        self.assertEqual(self.stored_of("hal"), {"state": "unknown", "id": None})
        self.seat_of("hal", {"state": "known", "id": "ID9"})
        self.assertEqual(self.go("relaunch", "hal", fake=FakeHerdr([row], sent="refused"))[0].error["code"],
                         "exit_failed")
        self.assertEqual(self.stored_of("hal"), {"state": "known", "id": "ID9"})

    def test_the_session_the_exit_printed_is_known_before_the_start_so_a_timeout_leaves_it(self):
        fake = FakeHerdr([self.row("hal", session=None)], ready=False,
                         screen=[self.OLD, self.OLD, [self.ECHO, "resume QID"]])
        run, _ = self.go("relaunch", "hal", fake=fake)
        self.assertEqual(run.error["code"], "ready_timeout")
        self.assertEqual(self.stored_of("hal"), {"state": "known", "id": "QID"})

    def test_a_dry_run_shows_the_session_as_from_the_exit_line(self):
        run, _ = self.go("relaunch", "hal", "--dry-run", fake=self.screens())
        self.assertEqual(run.doc["result"]["session"], "from the exit line")

    def test_an_exit_with_no_session_line_starts_clean_and_the_note_names_the_pane_and_its_last_lines(self):
        run, _ = self.go("relaunch", "hal", fake=self.screens([*self.OLD, self.ECHO, "bye"]))
        result = run.doc["result"]
        self.assertEqual((result["session"], result["session_kind"]), (None, "clean"))
        self.assertEqual((run.notes[0]["code"], run.notes[0]["pane"], run.notes[0]["lines"]),
                         ("clean_fallback", "w1:p1", [*self.OLD, self.ECHO, "bye"]))
        self.assertIn("--session ID", run.notes[0]["detail"])
        self.assertEqual(self.stored_of("hal"), {"state": "unknown", "id": None})

    def test_herdr_false_ignores_herdrs_session_and_a_given_or_stored_one_still_wins(self):
        row = self.row("ivy", session="HERDR")
        echo = self.ECHO.replace("hal", "ivy").replace("quitter", "solo")
        fake = FakeHerdr([row], screen=[self.OLD, self.OLD, [echo, "resume QID"]])
        run, _ = self.go("relaunch", "ivy", fake=fake)
        self.assertEqual(run.doc["result"]["session"], "QID")
        given, _ = self.go("relaunch", "ivy", "--session", "G", fake=FakeHerdr([row]))
        self.assertEqual(given.doc["result"]["session"], "G")

    def test_a_herdr_session_is_used_before_the_quit_line_for_a_tui_that_allows_it(self):
        run, fake = self.go("relaunch", "hal", fake=FakeHerdr([self.row("hal", session="HS")]))
        self.assertEqual(run.doc["result"]["session"], "HS")
        self.assertNotIn(("screen", "w1:p1", "recent-unwrapped"), fake.calls)

    def test_a_stop_logs_the_session_the_exit_printed_when_herdr_has_none(self):
        fake = self.screens([*self.OLD, self.ECHO, "resume QID"])
        run, _ = self.go("stop", "hal", fake=fake)
        self.assertEqual((run.status, run.doc["result"]["session"]), (0, "QID"))
        self.assertEqual(self.stored_of("hal"), {"state": "known", "id": "QID"})
        none, _ = self.go("stop", "hal", fake=self.screens([*self.OLD, self.ECHO, "bye"]))
        self.assertEqual(none.doc["result"]["session"], None)

    def test_a_new_line_that_matches_exit_prompt_stops_the_exit_and_types_nothing_more(self):
        fake = FakeHerdr([self.row("hal", session="HS")], screen=[self.OLD, ["2 background tasks running"]])
        run, _ = self.go("relaunch", "hal", fake=fake)
        self.assertEqual((run.status, run.error["code"]), (14, "blocked"))
        self.assertIn("2 background tasks running", run.error["message"])
        self.assertIn("w1:p1", run.error["message"])
        self.assertEqual(run.error["remaining"][0]["argv"][:3], ["herdr", "agent", "start"])
        self.assertEqual([call[0] for call in fake.calls if call[0] in ("send", "start")], ["send"])
        self.assertEqual(self.events()[-1], ("agent_relaunch", "exit_sent", "failed"))

    def test_a_line_that_was_already_on_the_screen_is_not_the_prompt_and_a_blocked_seat_is(self):
        old = FakeHerdr([self.row("hal", session="HS")], screen=[["background tasks"]])
        self.assertEqual(self.go("relaunch", "hal", fake=old)[0].status, 0)
        blocked = FakeHerdr([self.row("hal", session="HS", agent_status="blocked")], screen=[self.OLD])
        run, _ = self.go("stop", "hal", fake=blocked)
        self.assertEqual((run.error["code"], run.error["message"].endswith("herdr reports the seat as blocked")),
                         ("blocked", True))

    def test_the_prompt_is_also_looked_for_before_the_resend(self):
        fake = FakeHerdr([self.row("hal", session="HS")], screen=[self.OLD], offline=[False, True])
        self.assertEqual(self.go("stop", "hal", fake=fake)[0].status, 0)
        self.assertEqual([call[0] for call in fake.calls].count("screen"), 4)

    def test_wait_gives_a_working_agent_time_to_end_its_turn(self):
        run, fake = self.go("relaunch", "ada", "--wait", "5")
        self.assertEqual(run.status, 0, run.out)
        self.assertEqual(fake.calls[0], ("ready_to_exit", "ada", 5))
        self.assertEqual(self.go("stop", "ada", "--wait", "7")[1].calls[0], ("ready_to_exit", "ada", 7))
        for bad in ("x", "-1"):
            self.assertEqual(self.go("stop", "ada", "--wait", bad)[0].status, 2)


class EchoTests(QuitLineCase):
    """The start-echo anchor of the quit-line session."""

    def read(self, lines, stored=None, name="hal"):
        """Return the session `agent_relaunch.quit_session` reads from these pane lines."""
        definition = tuis.merged(self.config)["quitter"]
        return load("agent_relaunch").quit_session(self.config, name, definition, "w1:p1", (lines, stored))

    def test_the_anchor_is_the_last_echo_of_the_start_and_only_what_follows_it_counts(self):
        quit_line = "resume QID"
        self.assertEqual(self.read(["resume OLD", self.ECHO, quit_line]), "QID")
        self.assertEqual(self.read([self.ECHO, "resume OLD", self.ECHO, quit_line, "resume LAST"]), "LAST")
        self.assertEqual(self.read([quit_line]), None)
        self.assertEqual(self.read([quit_line, self.ECHO, "bye"]), None)
        self.assertEqual(self.read([self.ECHO + "  ", "resume SAME"]), "SAME")
        self.assertEqual(self.read(["resume SAME on " + self.ECHO]), None)

    def test_a_prompt_in_front_of_the_echo_is_allowed_a_sentence_and_a_second_command_are_not(self):
        self.assertEqual(self.read(["\u279c  home git:(main) " + self.ECHO, "resume A"]), "A")
        self.assertEqual(self.read(["$ " + self.ECHO, "resume A"]), "A")
        self.assertEqual(self.read(["To continue, run " + self.ECHO, "resume A"]), None)
        self.assertEqual(self.read(["$ man " + self.ECHO, "resume A"]), None)
        self.assertEqual(self.read([self.ECHO + " --more", "resume A"]), None)

    def test_a_stored_resume_is_the_session_unless_a_later_quit_line_names_another(self):
        self.assertEqual(self.read([self.RESUME, "bye"], "ID1"), "ID1")
        self.assertEqual(self.read([self.RESUME, "resume NEW"], "ID1"), "NEW")
        self.assertEqual(self.read([self.ECHO, "bye"], "ID1"), None)
        self.assertEqual(self.read([self.RESUME.replace("ID1", "ID2"), "bye"], "ID1"), None)
        self.assertEqual(self.read([self.RESUME.replace("ID1", "ID2"), "bye"]), "ID2")
        self.assertEqual(self.read(["bye"], "ID1"), None)

    def test_a_stop_reads_the_stored_resume_when_the_exit_prints_nothing(self):
        self.seat_of("hal", {"state": "known", "id": "ID1"})
        fake = FakeHerdr([self.row("hal", session=None)], screen=[self.OLD, self.OLD, [self.RESUME, "bye"]])
        run, _ = self.go("stop", "hal", fake=fake)
        self.assertEqual(run.doc["result"]["session"], "ID1")


class DownRelaunchTests(RelaunchCase):
    """`agent relaunch` of an agent that is not running."""

    def test_it_starts_in_the_given_pane_after_the_pane_clears(self):
        self.seat({"state": "known", "id": "LAST"})
        run, fake = self.go("relaunch", "ada", "w2:p2", rows=[])
        self.assertEqual(run.status, 0, run.out)
        self.assertEqual([call[0] for call in fake.calls], ["at_prompt", "offline", "enter_home", "start", "send"])
        self.assertEqual(fake.calls[3][3:5], ("w2:p2", ["--fixed", "--resume", "LAST", "--model", "big", "--x"]))

    def test_it_needs_a_pane_that_is_at_a_prompt_and_free_of_the_old_name(self):
        self.assertEqual(self.go("relaunch", "ada", rows=[])[0].status, 2)
        away, _ = self.go("relaunch", "ada", "w2:p2", fake=FakeHerdr(prompt=False))
        self.assertEqual((away.status, away.error["code"]), (14, "pane_not_at_prompt"))
        held, _ = self.go("relaunch", "ada", "w2:p2", fake=FakeHerdr(offline=False))
        self.assertEqual((held.status, held.error["code"]), (14, "not_offline"))


class TempTests(RelaunchCase):
    """`agent temp`."""

    def rows(self):
        """Return the stored temporary rows."""
        return temp_agents.load(temp_agents.path(self.env))

    def test_a_live_seat_with_no_entry_is_recorded_and_the_row_is_printed(self):
        run, _ = self.go("temp", "Scratch", rows=[self.row("scratch", "w9:p1")])
        self.assertEqual(run.status, 0, run.out)
        row = run.doc["result"]["row"]
        self.assertEqual((row["fleet"], row["agent"], row["pane"]), ("demo", "scratch", "w9:p1"))
        self.assertEqual(self.rows(), [row])
        self.assertEqual(temp_agents.path(self.env).parent.name, "quartermaster")

    def test_recording_again_replaces_the_row_and_rows_with_no_live_seat_are_dropped(self):
        self.go("temp", "scratch", rows=[self.row("scratch", "w9:p1"), self.row("gone", "w9:p2")])
        self.go("temp", "gone", rows=[self.row("scratch", "w9:p1"), self.row("gone", "w9:p2")])
        self.go("temp", "scratch", rows=[self.row("scratch", "w9:p3")])
        self.assertEqual([(item["agent"], item["pane"]) for item in self.rows()], [("scratch", "w9:p3")])

    def test_a_row_the_setup_check_recorded_in_the_herdr_spelling_is_kept_while_its_seat_lives_and_replaced(self):
        detected = {"fleet": "demo", "agent": "Scratch", "pane": "w9:p1", "started_at": "2026-12-27T10:00:00-05:00"}
        temp_agents.update(temp_agents.path(self.env), lambda found: found.append(detected))
        self.go("temp", "other", rows=[self.row("Scratch", "w9:p1"), self.row("other", "w9:p2")])
        self.assertEqual([item["agent"] for item in self.rows()], ["Scratch", "other"])
        self.go("temp", "scratch", rows=[self.row("Scratch", "w9:p1")])
        self.assertEqual([item["agent"] for item in self.rows()], ["scratch"])

    def test_a_row_of_another_fleet_moves_only_for_the_operator_or_quartermaster(self):
        path = temp_agents.path(self.env)
        other = {"fleet": "elsewhere", "agent": "scratch", "pane": "w9:p1", "started_at": "2026-12-27T10:00:00-05:00"}
        temp_agents.update(path, lambda found: found.append(other))
        run, _ = self.go("temp", "scratch", rows=[self.row("scratch", "w9:p1"), self.row("Captain", "w8:p1")],
                         env={**self.env, "HERDR_PANE_ID": "w8:p1"})
        self.assertEqual((run.status, run.error["code"]), (17, "caller_not_allowed"))
        self.assertEqual(self.rows(), [other])
        self.assertEqual(self.go("temp", "scratch", rows=[self.row("scratch", "w9:p1")])[0].status, 0)
        self.assertEqual(self.rows()[0]["fleet"], "demo")

    def test_the_refusals(self):
        self.assertEqual(self.go("temp", "ada")[0].error["code"], "invalid_input")
        self.assertEqual(self.go("temp", "scratch", rows=[])[0].error["code"], "target_missing")
        run, _ = self.go("temp", "scratch", rows=[self.row("scratch", "w9:p1"), self.row("bob", "w8:p1")],
                         env={**self.env, "HERDR_PANE_ID": "w8:p1"})
        self.assertEqual((run.status, run.error["code"]), (17, "caller_not_allowed"))
        self.assertEqual(self.rows(), [])


class LaunchAdditionsTests(RelaunchCase):
    """What the launch gained: `--trust`, the seat's session record."""

    def test_launch_records_an_unknown_session_when_the_seat_exists_and_none_when_it_does_not(self):
        run, _ = self.run_launch()
        self.assertEqual(run.status, 0)
        self.seat({"state": "known", "id": "OLD"})
        self.run_launch()
        self.assertEqual(self.stored(), {"state": "unknown", "id": None})

    def test_a_seat_the_watch_has_not_recorded_is_started_as_unknown_with_its_session(self):
        path = state_paths.state_file(self.env, "demo")
        self.assertEqual(self.run_launch()[0].status, 0)
        self.assertEqual(monitor_state.load(path)["seats"],
                         {"ada@demo": {"state": "unknown", "session": {"state": "unknown", "id": None}}})

    def test_the_trust_switch_on_a_launch_refuses_what_it_cannot_prove(self):
        (self.dir / ".claude.json").write_text(json.dumps({"projects": {}}), encoding="utf-8")
        run, fake = self.run_launch("ada", "w1:p1", "--trust")
        self.assertEqual((run.status, run.error["code"]), (10, "trust_refused"))
        self.assertEqual(fake.calls, [])


if __name__ == "__main__":
    unittest.main()
