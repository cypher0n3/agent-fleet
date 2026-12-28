"""Tests of `fleet_agents.py agent launch`.

Cites R-FLEET-124, R-FLEET-133, R-FLEET-135, R-FLEET-241, and the launch order of docs/specs/fleet-config.md#agent-tool.
"""

import json
import unittest
from unittest import mock

from agent_fleet_lib import yaml_subset
from agent_fleet_lib.errors import FleetError

from .support import FakeHerdr, FleetCase, chooses, load, warns

state_paths, launch_module = load("state_paths"), load("agent_launch")

PILOT = {"command": "pilot", "start_args": ["--fixed"], "session_args": ["--resume", "{session_uuid}"],
         "setting_args": {"model": ["--model", "{model}"], "backend": ["--backend", "{backend}"]},
         "ready": "^>", "title": "{name}",
         "naming": {"command": "/name {name}"}, "quit": "/quit",
         "trust": {"step": "prompt_per_folder", "record": "~/.claude.json", "form": "claude_json"}, "verified": True}
WSPACE = {"command": "ws", "verified": True, "ready": "^>", "title": "{name}",
          "trust": {"step": "trusted_workspaces", "record": "~/ws.json", "form": "trusted_list"}}
QUITTER = {"command": "q", "verified": True, "quit": "/bye", "trust": {"step": "none"},
           "session_args": ["--resume", "{session_uuid}"], "exit_prompt": "background tasks",
           "quit_line": {"session": "resume (?P<id>\\S+)"}}
CONFIG = {
    "schema": 1, "kind": "agent-fleet-config", "fleet": "demo", "agent_types": {"source": "DEFS"},
    "tuis": {"pilot": PILOT, "quitter": QUITTER,
             "solo": {**QUITTER, "quit_line": {"session": "resume (?P<id>\\S+)", "herdr": False}}, "wspace": WSPACE,
             "plain": {"command": "plain", "verified": True, "trust": {"step": "none"}},
             "calm": {"command": "calm", "verified": True, "quit": "/q", "trust": {"step": "none"}},
             "keeper": {"command": "keeper", "verified": True, "trust": {"step": "none"},
                        "session_scope": "start_folder", "session_files": {"transcripts": "~/.keeper/{folder}"}},
             "loose": {"command": "loose", "verified": True, "trust": {"step": "none"},
                       "session_scope": "start_folder"}},
    "agents": {name: {"purpose": "Works.", "tui": tui, "role": role, **extra} for name, tui, role, extra in (
        ("Captain", "pilot", "captain", {}),
        ("ada", "pilot", "builder", {"captain": "Captain", "model": "big", "args": ["--x"]}),
        ("bob", "plain", "builder", {"captain": "Captain"}),
        ("cy", "agy", "builder", {"captain": "Captain"}), ("dee", "calm", "builder", {"captain": "Captain"}),
        ("eve", "keeper", "builder", {"captain": "Captain"}), ("fay", "loose", "builder", {"captain": "Captain"}),
        ("gus", "wspace", "builder", {"captain": "Captain"}), ("hal", "quitter", "builder", {"captain": "Captain"}),
        ("ivy", "solo", "builder", {"captain": "Captain"}))}}


class LaunchCase(FleetCase):
    """A fleet with a verified project TUI `pilot` and an agent that runs it."""

    config_text = yaml_subset.dumps(CONFIG)

    def trust(self, folder):
        """Write a claude record that trusts `folder`."""
        record = {"projects": {str(folder): {"hasTrustDialogAccepted": True}}}
        (self.dir / ".claude.json").write_text(json.dumps(record), encoding="utf-8")

    def events(self):
        """Return the (event, step, outcome) triples of the event log."""
        path = state_paths.event_log_file(self.env, "demo")
        events = yaml_subset.loads(path.read_text(encoding="utf-8"))["events"] if path.exists() else []
        return [(item["event"], item["data"]["step"], item["data"]["outcome"]) for item in events]

    def home(self, name="ada"):
        """Return an agent's home folder."""
        return self.dir / "agents" / name

    def run_launch(self, *argv, herdr=None, **kwargs):
        """Run `agent launch ada W1:P1` against a fake herdr and return the run and the fake."""
        fake = herdr or FakeHerdr()
        return self.agent("launch", *(argv or ("ada", "w1:p1")), herdr=fake, **kwargs), fake


class LaunchTests(LaunchCase):
    """The order of the launch."""

    def test_a_trusted_home_starts_with_the_generated_arguments_and_names_the_session(self):
        self.home().mkdir()
        self.trust(self.home())
        run, fake = self.run_launch()
        self.assertEqual(run.status, 0, run.out)
        result = run.doc["result"]
        self.assertEqual((result["outcome"], result["trusted"]), ("started", True))
        self.assertEqual(fake.calls, [("at_prompt", "w1:p1"), ("enter_home", "w1:p1", str(self.home())),
                                      ("start", "ada", "pilot", "w1:p1", ["--fixed", "--model", "big", "--x"], 60000),
                                      ("send", "ada", "/name ada", True)])
        self.assertEqual(self.events(), [("agent_launch", "checked", "pending"), ("agent_launch", "start", "ok")])

    def test_a_trust_record_for_an_ancestor_counts_up_to_the_git_root_only(self):
        self.home().mkdir()
        (self.dir / ".git").mkdir()
        self.trust(self.dir)
        self.assertTrue(self.run_launch()[0].doc["result"]["trusted"])
        (self.dir / "agents" / ".git").mkdir()
        self.assertFalse(self.run_launch()[0].doc["result"]["trusted"])

    def test_a_tui_with_no_trust_step_needs_no_record_and_no_naming_sends_nothing(self):
        self.home("bob").mkdir()
        run, fake = self.run_launch("bob", "w1:p1")
        self.assertEqual((run.status, run.doc["result"]["trusted"]), (0, True))
        self.assertEqual([call[0] for call in fake.calls], ["at_prompt", "enter_home", "start", "rename"])
        self.assertEqual(run.doc["result"]["commands"][1]["argv"], ["herdr", "agent", "rename", "bob", "bob"])
        failed, _ = self.run_launch("bob", "w1:p1", herdr=FakeHerdr(renamed="failed"))
        self.assertEqual((failed.status, failed.error["code"]), (14, "naming_failed"))

    def test_an_unverified_tui_is_refused_first_with_the_remedy(self):
        run, fake = self.run_launch("cy", "w1:p1")
        self.assertEqual((run.status, run.error["code"], run.error["subject"]), (10, "template_unconfirmed", "agy"))
        self.assertEqual(fake.calls, [])
        self.assertEqual(self.events(), [])

    def test_a_dry_run_shows_the_commands_and_the_refusals_and_changes_nothing(self):
        self.home().mkdir()
        run, fake = self.run_launch("ada", "w1:p1", "--dry-run")
        result = run.doc["result"]
        self.assertEqual((run.status, result["outcome"], result["trusted"]), (0, "unchanged", False))
        self.assertEqual(result["commands"][0]["argv"][:8],
                         ["herdr", "agent", "start", "ada", "--kind", "pilot", "--pane", "w1:p1"])
        self.assertEqual(result["commands"][1]["argv"], ["herdr_send.py", "prompt", "ada", "--text", "/name ada"])
        self.assertEqual([call[0] for call in fake.calls], ["at_prompt"])
        self.assertEqual(self.events(), [])
        self.assertEqual(self.run_launch("cy", "w1:p1", "--dry-run")[0].status, 10)

    def test_refusals_before_the_start(self):
        self.home().mkdir()
        self.assertEqual(self.run_launch("ghost", "w1:p1")[0].error["code"], "agent_not_found")
        self.assertEqual(self.run_launch("ada")[0].status, 2)
        self.assertEqual(self.agent("launch").status, 2)
        running, fake = self.run_launch(herdr=FakeHerdr([{"name": "ADA", "agent": "pilot"}]))
        self.assertEqual((running.status, running.error["code"]), (1, "agent_already_running"))
        away, _ = self.run_launch(herdr=FakeHerdr(prompt=False))
        self.assertEqual((away.status, away.error["code"]), (14, "pane_not_at_prompt"))
        busy, _ = self.run_launch(herdr=FakeHerdr(prompt=None))
        self.assertEqual(busy.status, 14)
        self.assertEqual(fake.calls, [])

    def test_the_seat_start_checks_can_refuse_and_the_overrides_reach_them(self):
        seen = []

        def refuse(_config, _environ, key, overrides):
            seen.append((key, overrides))
            raise FleetError("budget_refused", "no room", subject=key)

        run, fake = self.run_launch("ada", "w1:p1", "--over-allocation", seat_start=refuse)
        self.assertEqual((run.status, run.error["code"]), (15, "budget_refused"))
        self.assertEqual(seen, [("ada", {"over_allocation": True, "budget_override": False, "dry_run": False})])
        self.assertEqual(fake.calls, [])

    def test_a_dialog_the_screen_shows_stops_at_needs_trust_and_leaves_the_agent_up(self):
        self.home().mkdir()
        run, fake = self.run_launch(herdr=FakeHerdr(ready=False, check="blocked"))
        self.assertEqual((run.status, run.error["code"]), (14, "needs_trust"))
        self.assertEqual(run.error["remaining"], [{"argv": ["herdr_send.py", "prompt", "ada", "--text", "/name ada"]}])
        self.assertEqual([call[0] for call in fake.calls], ["at_prompt", "enter_home", "start", "ready_to_exit"])
        self.assertEqual(self.events()[-1], ("agent_launch", "start", "failed"))

    def test_no_dialog_is_claimed_when_the_screen_shows_none(self):
        self.home().mkdir()
        run, _ = self.run_launch(herdr=FakeHerdr(ready=False, check="working"))
        self.assertEqual((run.status, run.error["code"]), (14, "ready_timeout"))
        self.assertNotIn("dialog", run.error["message"])
        self.assertEqual(run.error["remaining"][0]["argv"][0], "herdr_send.py")

    def test_without_a_pane_the_agent_starts_in_a_new_tab_made_in_the_home(self):
        self.home().mkdir()
        self.trust(self.home())
        env = {**self.env, "HERDR_WORKSPACE_ID": "w3"}
        fake = FakeHerdr()
        run = self.agent("launch", "ada", herdr=fake, env=env)
        self.assertEqual(run.status, 0, run.out)
        self.assertEqual((run.doc["result"]["pane"], run.doc["result"]["tab"]), ("w1:p9", "w1:t9"))
        self.assertEqual(fake.calls[0], ("tab_create", "w3", str(self.home()), "ada"))
        self.assertNotIn("at_prompt", [call[0] for call in fake.calls])
        dry = self.agent("launch", "ada", "--dry-run", herdr=FakeHerdr())
        self.assertEqual((dry.status, dry.doc["result"]["pane"]), (0, "<new tab>"))

    def test_a_launch_in_a_new_tab_never_closes_it_and_the_error_names_it(self):
        self.home().mkdir()
        env = {**self.env, "HERDR_WORKSPACE_ID": "w3"}
        failed = FakeHerdr(home=False)
        run = self.agent("launch", "ada", herdr=failed, env=env)
        self.assertEqual(run.error["code"], "target_not_ready")
        self.assertEqual(run.error["tab"], "w1:t9")
        self.assertIn("w1:t9", run.error["message"])
        self.assertNotIn("tab_close", [call[0] for call in failed.calls])
        up = FakeHerdr(ready=False)
        self.assertEqual(self.agent("launch", "ada", herdr=up, env=env).error["code"], "ready_timeout")
        self.assertNotIn("tab_close", [call[0] for call in up.calls])
        lost = FakeHerdr(start_error=FleetError("lock_timeout", "event log busy"))
        late = self.agent("launch", "ada", herdr=lost, env=env)
        self.assertEqual((late.error["code"], late.error["tab"]), ("lock_timeout", "w1:t9"))
        self.assertEqual(late.error["remaining"][0]["argv"][0], "herdr_send.py")
        self.assertEqual(self.events()[-1], ("agent_launch", "start", "failed"))
        self.assertEqual(self.agent("launch", "ada", herdr=FakeHerdr()).status, 2)
        pane = self.agent("launch", "ada", "w1:p1", herdr=FakeHerdr(home=False))
        self.assertEqual(pane.error["code"], "target_not_ready")

    def test_a_missing_home_is_refused_before_anything_starts_and_in_a_dry_run(self):
        for extra in ((), ("--dry-run",)):
            run, fake = self.run_launch("ada", "w1:p1", *extra)
            self.assertEqual((run.status, run.error["code"]), (1, "target_missing"))
            self.assertEqual(run.error["subject"], str(self.home()))
            self.assertEqual(fake.calls, [])
        self.assertEqual(self.events(), [])

    def test_a_pane_that_cannot_be_moved_into_the_home_refuses_with_the_remaining_commands(self):
        self.home().mkdir()
        run, fake = self.run_launch(herdr=FakeHerdr(home=False))
        self.assertEqual((run.status, run.error["code"]), (14, "target_not_ready"))
        self.assertEqual(len(run.error["remaining"]), 2)
        self.assertEqual([call[0] for call in fake.calls], ["at_prompt", "enter_home"])
        self.assertEqual(self.events()[-1], ("agent_launch", "start", "failed"))

    def test_a_trusted_workspaces_tui_is_refused_when_its_record_does_not_list_the_home(self):
        self.home("gus").mkdir()
        record = self.dir / "ws.json"
        record.write_text(json.dumps({"trustedWorkspaces": ["/elsewhere"]}), encoding="utf-8")
        run, fake = self.run_launch("gus", "w1:p1")
        self.assertEqual((run.status, run.error["code"], run.error["trust_step"]),
                         (10, "trust_refused", "trusted_workspaces"))
        self.assertEqual((run.error["subject"], run.error["record"]), (str(self.home("gus")), str(record)))
        self.assertEqual(self.events(), [])
        self.assertEqual(fake.calls, [])
        record.write_text(json.dumps({"trustedWorkspaces": [str(self.home("gus"))]}), encoding="utf-8")
        self.assertEqual(self.run_launch("gus", "w1:p1")[0].status, 0)
        record.write_text("{", encoding="utf-8")
        self.assertEqual(self.run_launch("gus", "w1:p1")[0].error["code"], "trust_refused")
        record.write_text('{"trustedWorkspaces": "x"}', encoding="utf-8")
        self.assertEqual(self.run_launch("gus", "w1:p1")[0].error["code"], "trust_refused")
        record.unlink()
        self.assertEqual(self.run_launch("gus", "w1:p1")[0].error["code"], "trust_refused")

    def test_a_trusted_home_that_never_shows_ready_is_a_ready_timeout(self):
        self.home().mkdir()
        self.trust(self.home())
        run, _ = self.run_launch(herdr=FakeHerdr(ready=False))
        self.assertEqual((run.status, run.error["code"]), (14, "ready_timeout"))

    def test_a_naming_send_that_does_not_land_fails_the_step_and_prints_the_command(self):
        self.home().mkdir()
        self.trust(self.home())
        run, _ = self.run_launch(herdr=FakeHerdr(sent="queued"))
        self.assertEqual((run.status, run.error["code"]), (14, "naming_failed"))
        self.assertEqual(run.error["remaining"][0]["argv"][0], "herdr_send.py")
        self.assertEqual(self.events()[-1], ("agent_launch", "start", "failed"))

    def test_an_unreadable_trust_record_is_no_proof(self):
        self.home().mkdir()
        (self.dir / ".claude.json").write_text("{", encoding="utf-8")
        self.assertFalse(self.run_launch()[0].doc["result"]["trusted"])
        (self.dir / ".claude.json").write_text("[]", encoding="utf-8")
        self.assertFalse(self.run_launch()[0].doc["result"]["trusted"])
        (self.dir / ".claude.json").unlink()
        self.assertFalse(self.run_launch()[0].doc["result"]["trusted"])

    def test_a_trust_form_that_is_not_read_is_no_proof(self):
        codex = {"trust": {"step": "prompt_per_folder", "record": "~/x", "form": "codex_toml"}}
        self.assertFalse(launch_module.trusted(codex, self.home(), self.env))
        self.assertFalse(launch_module.trusted({"trust": {"step": "trusted_workspaces"}}, self.home(), self.env))


class BackendTests(LaunchCase):
    """The backend the allocation chose: passed to the start and recorded."""

    def test_the_chosen_backend_is_passed_through_the_template_and_recorded_after_the_start(self):
        self.home().mkdir()
        self.trust(self.home())
        chosen = chooses("gpu-a")
        seats = load("backend_seats").seats_path(self.env)
        run, fake = self.run_launch("ada", "w1:p1", "--dry-run", seat_start=chosen)
        self.assertIn("--backend", run.doc["result"]["commands"][0]["argv"])
        self.assertFalse(seats.exists())
        run, fake = self.run_launch(seat_start=chosen)
        self.assertEqual(fake.calls[2][4], ["--fixed", "--model", "big", "--backend", "gpu-a", "--x"])
        rows = yaml_subset.loads(seats.read_text(encoding="utf-8"))["seats"]
        self.assertEqual([(row["agent"], row["backend"]) for row in rows], [("ada", "gpu-a")])

    def test_the_backend_is_recorded_once_herdr_started_the_agent_whatever_happens_after(self):
        self.home().mkdir()
        seats = load("backend_seats").seats_path(self.env)
        for says, code in (({"ready": False}, "ready_timeout"), ({"ready": False, "check": "blocked"}, "needs_trust"),
                           ({"sent": "queued"}, "naming_failed")):
            with self.subTest(code=code):
                seats.unlink(missing_ok=True)
                run, _ = self.run_launch(herdr=FakeHerdr(**says), seat_start=chooses("gpu-a"))
                self.assertEqual(run.error["code"], code)
                rows = yaml_subset.loads(seats.read_text(encoding="utf-8"))["seats"]
                self.assertEqual([(row["agent"], row["backend"]) for row in rows], [("ada", "gpu-a")])

    def test_a_start_herdr_refused_records_no_backend(self):
        self.home().mkdir()
        self.trust(self.home())
        fake = FakeHerdr(start_error=FleetError("herdr_error", "herdr said no"))
        run, _ = self.run_launch(herdr=fake, seat_start=chooses("gpu-a"))
        self.assertEqual(run.error["code"], "herdr_error")
        self.assertFalse(load("backend_seats").seats_path(self.env).exists())


class AuthorizationTests(LaunchCase):
    """Who may launch (R-FLEET-135): the caller is the agent herdr lists in the pane `HERDR_PANE_ID` names."""

    def setUp(self):
        super().setUp()
        self.home().mkdir()
        self.home("Captain").mkdir()

    def as_agent(self, name, *argv, target="ada", rows=None):
        """Run `agent launch TARGET W1:P1` from the pane of agent `name`."""
        found = [{"name": name, "pane_id": "w9:p1"}] if rows is None else rows
        return self.agent("launch", target, "w1:p1", *argv, herdr=FakeHerdr(found),
                          env={**self.env, "HERDR_PANE_ID": "w9:p1"})

    def test_a_caller_with_no_pane_is_the_operator(self):
        self.assertEqual(self.agent("launch", "ada", "w1:p1", herdr=FakeHerdr()).status, 0)

    def test_the_captain_of_the_agent_may_launch_it_whatever_the_working_folder(self):
        self.assertEqual(self.as_agent("Captain").status, 0)
        folder = self.dir / "agents" / "bob"
        folder.mkdir()
        run = self.agent("launch", "ada", "w1:p1", herdr=FakeHerdr([{"name": "Captain", "pane_id": "w9:p1"}]),
                         cwd=folder, env={**self.env, "HERDR_PANE_ID": "w9:p1"})
        self.assertEqual(run.status, 0, run.out)

    def test_the_agent_itself_and_a_peer_may_not_and_the_refusal_names_who_may(self):
        for who in ("ada", "bob"):
            run = self.as_agent(who)
            self.assertEqual((run.status, run.error["code"]), (17, "caller_not_allowed"), who)
        self.assertEqual(run.error["may"], ["Captain", "operator"])
        self.assertEqual(run.error["remedies"][0]["command"], ["fleet_agents.py", "agent", "launch", "ada"])
        self.assertIn("Captain, operator", run.error["message"])

    def test_a_pane_that_herdr_does_not_list_as_a_listed_agent_is_unknown(self):
        for rows in ([], [{"name": "ghost", "pane_id": "w9:p1"}], [{"pane_id": "w9:p1"}]):
            run = self.as_agent("x", rows=rows)
            self.assertEqual((run.status, run.error["code"]), (10, "caller_unknown"), rows)

    def test_only_senior_roles_may_launch_a_captain_and_they_may_launch_anyone(self):
        path = self.dir / "agents" / "fleet-config.yaml"
        extra = "  qm: {purpose: Budget., tui: pilot, role: quartermaster}\n"
        path.write_text(path.read_text(encoding="utf-8") + extra, encoding="utf-8")
        self.assertEqual(self.as_agent("qm", target="Captain").status, 0)
        self.assertEqual(self.as_agent("qm").status, 0)
        run = self.as_agent("Captain", target="Captain")
        self.assertEqual((run.error["code"], run.error["may"]), ("caller_not_allowed", ["qm", "operator"]))
        self.assertEqual(self.as_agent("ada", target="Captain").error["code"], "caller_not_allowed")


class SeatStartTests(LaunchCase):
    """The default seat-start check is the budget module's, whose override warnings become `warnings` records."""

    def test_a_fleet_with_no_quartermaster_and_an_entry_with_no_backend_checks_nothing(self):
        self.assertEqual(load("seat_start").check(self.config, self.env, "ada", {}), load("backend_start").Start())

    def test_the_default_is_the_budget_and_allocation_check_and_its_warnings_are_records(self):
        seat_start = load("seat_start")
        found = [{"pool": "main", "reason": "hold h1 on main until standing"},
                 {"code": "registry_unreadable", "reason": "no registry"}, {"code": "backend_unknown", "backend": "b1"},
                 {}]
        chosen = load("backend_start").Start("gpu-a", tuple(found), True)
        with mock.patch.object(load("budget_seat_start"), "check", return_value=chosen) as budget:
            checked = seat_start.check(self.config, self.env, "ada", {"budget_override": True})
        budget.assert_called_once_with(self.config, self.env, "ada", {"budget_override": True})
        self.assertEqual((checked.backend, checked.over_allocation), ("gpu-a", True))
        self.assertEqual(list(checked.warnings), [
            {"code": "budget_override", "subject": "main", "message": "hold h1 on main until standing"},
            {"code": "registry_unreadable", "subject": "ada", "message": "no registry"},
            {"code": "backend_unknown", "subject": "b1", "message": "backend_unknown"},
            {"code": "budget_override", "subject": "ada", "message": ""}])
        self.assertIs(load("cli_run").Tools().seat_start, seat_start.check)

    def test_the_override_warnings_are_in_the_launch_document_and_a_dry_run(self):
        warn = [{"code": "budget_override", "subject": "main", "message": "hold h1"}]
        self.home().mkdir()
        self.trust(self.home())
        run, _ = self.run_launch("ada", "w1:p1", seat_start=warns(warn))
        self.assertEqual((run.status, run.doc["warnings"]), (0, warn))
        run, _ = self.run_launch("ada", "w1:p1", "--dry-run", seat_start=warns(warn))
        self.assertEqual((run.status, run.doc["warnings"]), (0, warn))
        run, _ = self.run_launch("ada", "w1:p1")
        self.assertNotIn("warnings", run.doc)


if __name__ == "__main__":
    unittest.main()
