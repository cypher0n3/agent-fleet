"""Tests of `fleet_setup_check.py`: the document, the exit status, and the herdr, names, and envoy areas.

Cites R-SETUP-001 to R-SETUP-004, R-SETUP-007, R-SETUP-010, R-FLEET-222, R-FLEET-223, Q-ROLES.
"""

import unittest
from datetime import datetime, timezone

from .setup_support import FakeHost, SetupCase, herdr_answer
from .support import load

probe, temp_agents = load("setup_probe"), load("temp_agents")
SPACES = ({"workspace_id": "w1", "label": "Demo"}, {"workspace_id": "w2", "label": "other"})
FIXED = "relays: []\nagents:"


def seat(name, kind="claude", workspace="w1", pane="1"):
    """Return a herdr agent row."""
    return {"name": name, "agent": kind, "cwd": "/x", "pane_id": f"{workspace}:{pane}", "workspace_id": workspace}


def status(found, item_id):
    """Return the status of one item."""
    return found[item_id]["status"]


class CommandLineTests(SetupCase):
    """The printed document, the error block, and the exit status."""

    def test_findings_exit_one_with_the_document_then_the_error_block_ending_in_the_summary(self):
        run = self.check()
        self.assertEqual(run.status, 1, run.out)
        problems = [found for found in run.items() if found["status"] in ("missing", "wrong")]
        self.assertEqual(len(problems), len([line for line in run.block if line.startswith("error: [")]))
        self.assertTrue(run.block[-1].startswith(f"Summary: {len(problems)} errors in "), run.block[-1])
        self.assertNotIn("error", run.doc)
        self.assertEqual(run.doc["fleet"], "demo")
        self.assertTrue(run.status_of("relays") == "missing" and "step" in run.one("relays"))
        self.assertEqual(sorted(run.doc["fine"]), ["present"])

    def test_a_clean_setup_exits_zero_and_ends_in_a_zero_summary(self):
        self.write_config(self.config_text.replace("agents:", "setup:\n  envoy: declined\n  fleet_monitor: declined\n"
                                                   + FIXED))
        (self.dir / "agents" / "_data").mkdir()
        (self.dir / "agents" / "_data" / "todos.yaml").write_text("schema: 1\nkind: agent-fleet-todo\n")
        (self.dir / "agents" / "_data" / "decisions.yaml").write_text("schema: 1\nkind: agent-fleet-decision-log\n")
        run = self.check()
        self.assertEqual((run.status, run.items()), (0, []), run.out)
        self.assertEqual(run.block, ["Summary: 0 errors in 0 checks; 0 error lines above"])
        self.assertIn("created", [note["code"] for note in run.doc["notes"]])
        listed = self.check("--full")
        self.assertGreater(len(listed.items()), 10)

    def test_a_dry_run_creates_nothing_and_notes_each_path_it_would_create(self):
        run = self.check("--dry-run")
        self.assertFalse((self.dir / "agents" / "captain").exists())
        self.assertEqual({note["code"] for note in run.doc["notes"]}, {"would_create"})
        self.assertEqual(run.status_of("home.Captain"), "missing")
        self.assertEqual(run.status_of("inbox.Captain"), "missing")

    def test_a_config_flag_names_the_file_and_help_prints_no_error_block(self):
        other = self.dir / "other.yaml"
        other.write_text(self.config_text.replace("DEFS", str(self.defs)).replace("demo", "second"))
        self.assertEqual(self.check("--config", str(other), "--dry-run").doc["fleet"], "second")
        helped = self.check("--help")
        self.assertEqual((helped.status, helped.block), (0, []))

    def test_a_work_root_that_cannot_be_found_is_an_error_record(self):
        run = self.check(env={"HOME": str(self.dir), "XDG_CONFIG_HOME": str(self.dir / "xdg")},
                         cwd=self.dir.parent)
        self.assertEqual(run.status, 10)
        self.assertIn("work_root_not_found", run.out)
        self.assertEqual(run.block, [])

    def test_a_configuration_that_cannot_be_parsed_is_an_error_record(self):
        self.write_config("schema: 1\nkind: agent-fleet-config\nagents: [unclosed\n")
        run = self.check()
        self.assertEqual(run.status, 16)
        self.assertIn("yaml_invalid", run.out)

    def test_a_role_free_map_is_refused_as_the_old_format(self):
        self.write_config(self.config_text.replace("    role: captain\n", "").replace("    role: builder\n", ""))
        run = self.check()
        self.assertEqual(run.status, 11, run.out)
        self.assertIn("old_format", run.out)


class HerdrAreaTests(SetupCase):
    """Installed, the agent list, registration of detected agents, and seat scope."""

    def seats(self, agents, spaces=SPACES, **kwargs):
        """Run the check against herdr rows."""
        return self.items(fake=FakeHost(answers=herdr_answer(agents, spaces)), **kwargs)

    def test_herdr_missing_is_a_step_and_skips_the_list(self):
        found = self.items(fake=FakeHost(found=()))
        self.assertEqual(status(found, "installed"), "missing")
        self.assertNotIn("agent-list", found)
        self.assertIn("step", found["installed"])

    def test_a_failed_or_unreadable_list_is_wrong(self):
        for answer in (probe.Outcome(None, "did not finish within 30 seconds"), probe.Outcome(1, ""),
                       probe.Outcome(0, "not json"), probe.Outcome(0, "[]"), probe.Outcome(0, '{"result": 3}')):
            found = self.items(fake=FakeHost(answers={"herdr agent list": answer}))
            self.assertEqual(status(found, "agent-list"), "wrong", answer)
        self.assertEqual(self.fake.calls[0][1], 30.0)

    def temp_rows(self):
        """Return the rows of temp-agents.yaml, or none when it does not exist."""
        return temp_agents.load(temp_agents.path(self.env))

    def test_a_detected_agent_is_recorded_as_a_temporary_agent_and_never_written_to_the_map(self):
        before = (self.dir / "agents" / "fleet-config.yaml").read_text()
        found = self.seats([seat("Scout", "codex", pane="7"), seat("codex-u12", "codex"), seat("", "claude"),
                            seat("worker1")])
        self.assertEqual((self.dir / "agents" / "fleet-config.yaml").read_text(), before)
        self.assertNotIn("Scout", self.ctx.config.agents)
        self.assertFalse((self.dir / "agents" / "scout").exists())
        rows = self.temp_rows()
        self.assertEqual([(row["fleet"], row["agent"], row["pane"]) for row in rows], [("demo", "Scout", "w1:7")])
        self.assertRegex(rows[0]["started_at"], r"^\d{4}-\d\d-\d\dT")
        self.assertEqual(status(found, "seat.Scout"), "info")
        self.assertEqual(found["seat.Scout"]["step"]["command"], "entry add Scout --role ROLE --purpose TEXT --tui TUI")
        self.assertIn({"code": "created", "file": str(temp_agents.path(self.env)), "agent": "Scout"}, self.ctx.notes)
        self.assertEqual(status(found, "seat.codex-u12"), "info")
        self.assertIn("ephemeral", found["seat.codex-u12"]["detail"])
        self.assertNotIn("step", found["seat.codex-u12"])

    def test_a_recorded_row_is_kept_and_a_row_whose_seat_is_gone_is_pruned(self):
        self.seats([seat("Scout", "codex", pane="7"), seat("Gone", "codex", pane="8")])
        started = {row["agent"]: row["started_at"] for row in self.temp_rows()}
        later = FakeHost(answers=herdr_answer([seat("Scout", "codex", pane="7")], SPACES))
        later.now = datetime(2030, 1, 1, tzinfo=timezone.utc)
        self.items(fake=later)
        self.assertEqual({row["agent"]: row["started_at"] for row in self.temp_rows()},
                         {"Scout": started["Scout"]})
        self.assertIn({"code": "returned_existing", "file": str(temp_agents.path(self.env)), "agent": "Scout"},
                      self.ctx.notes)
        self.assertNotIn({"code": "created", "file": str(temp_agents.path(self.env)), "agent": "Scout"},
                         self.ctx.notes)

    def test_a_dry_run_reports_would_create_and_writes_nothing(self):
        found = self.seats([seat("Scout", "codex")], dry_run=True)
        self.assertFalse(temp_agents.path(self.env).exists())
        self.assertIn({"code": "would_create", "file": str(temp_agents.path(self.env)), "agent": "Scout"},
                      self.ctx.notes)
        self.assertEqual(status(found, "seat.Scout"), "info")

    def test_a_name_that_cannot_be_recorded_is_wrong_and_the_rest_are_recorded(self):
        found = self.seats([seat("Bad Name"), seat("Dup"), seat("dup"), seat("odd", ""), seat("Fine", "codex")])
        self.assertEqual(status(found, "register.Bad Name"), "wrong")
        self.assertIn("differ only in case", found["register.Dup"]["detail"])
        self.assertIn("no herdr kind", found["register.odd"]["detail"])
        self.assertEqual([row["agent"] for row in self.temp_rows()], ["Fine"])

    def test_no_row_is_recorded_without_a_fleet_name_and_no_file_is_made_for_no_seat(self):
        self.write_config(self.config_text.replace("fleet: demo\n", ""))
        self.seats([seat("Scout", "codex", workspace="w2")], env={**self.env, "HERDR_WORKSPACE_ID": "w2"})
        self.assertFalse(temp_agents.path(self.env).exists())
        self.seats([seat("worker1")])
        self.assertFalse(temp_agents.path(self.env).exists())

    def test_seats_in_other_workspaces_are_counted_in_one_line_and_not_registered(self):
        found = self.seats([seat("Far", workspace="w2"), seat("Farther", workspace="w2")])
        self.assertEqual(found["other-workspaces"]["detail"],
                         "2 seats in other workspaces (w2) are not this fleet's")
        self.assertNotIn("Far", self.ctx.config.agents)

    def test_with_no_workspace_every_seat_is_listed_and_the_user_is_asked(self):
        found = self.seats([seat("Far", workspace="w2"), seat("Near", workspace="w1")], spaces=[])
        self.assertIn("fleet unresolved", found["seat.Far"]["detail"])
        self.assertEqual(status(found, "fleet-workspace"), "missing")
        options = found["fleet-workspace"]["step"]["options"]
        self.assertEqual(list(options.values()), ["w1: Near", "w2: Far", "None of them"])
        self.assertNotIn("Near", self.ctx.config.agents)

    def test_no_selected_file_means_no_registration_and_no_workspace(self):
        (self.dir / "agents" / "fleet-config.yaml").unlink()
        found = self.seats([seat("Near")])
        self.assertEqual(status(found, "fleet-workspace"), "missing")
        self.assertFalse((self.dir / "agents" / "fleet-config.yaml").exists())

    def test_without_a_fleet_name_the_callers_workspace_is_the_scope(self):
        self.write_config(self.config_text.replace("fleet: demo\n", ""))
        env = {**self.env, "HERDR_WORKSPACE_ID": "w2"}
        found = self.seats([seat("Mine", workspace="w2"), seat("Not", workspace="w1")], env=env)
        self.assertEqual(status(found, "other-workspaces"), "info")
        none = self.seats([seat("Other", workspace="w2")], env=self.env)
        self.assertEqual(status(none, "fleet-workspace"), "missing")

    def test_a_captains_worker_workspace_adds_to_the_fleets_workspaces(self):
        policy = self.dir / "xdg" / "agent-fleet" / "fleets" / "demo" / "policy.yaml"
        policy.parent.mkdir(parents=True)
        policy.write_text(f"captains:\n  - name: Captain\n    work_area: {self.dir}\n    worker_workspace_id: w2\n")
        found = self.seats([seat("Far", workspace="w2"), seat("Gone", workspace="w3")], spaces=[])
        self.assertNotIn("fleet-workspace", found)
        self.assertIn("fleet demo", found["seat.Far"]["detail"])
        self.assertIn("other-workspaces", found)

    def test_a_seat_row_without_a_workspace_id_uses_its_pane_and_a_bare_row_is_unset(self):
        row = {"name": "Pane", "agent": "codex", "pane_id": "w1:3"}
        found = self.seats([row])
        self.assertIn("Pane", found["seat.Pane"]["detail"])
        bare = self.seats([{"name": "Bare", "agent": "codex"}], spaces=[])
        self.assertIn("(no workspace)", bare["seat.Bare"]["detail"])

    def test_an_unreadable_workspace_list_leaves_the_scope_unresolved(self):
        answers = herdr_answer([seat("Near")])
        answers["herdr workspace list"] = probe.Outcome(1, "no server")
        found = self.items(fake=FakeHost(answers=answers))
        self.assertEqual(status(found, "fleet-workspace"), "missing")

    def test_the_agent_clis_must_be_on_the_path_by_command_or_kind(self):
        self.write_config(self.config_text.replace("agents:", "tuis:\n  claude:\n    command: claudex\nagents:"))
        found = self.items(fake=FakeHost(found=("herdr", "claudex")))
        self.assertEqual(status(found, "Captain"), "present")
        self.assertIn("claudex", found["Captain"]["detail"])
        found = self.items(fake=FakeHost(found=("herdr",)))
        self.assertEqual(status(found, "worker1"), "missing")
        self.assertIn("step", found["worker1"])


class NamesTests(SetupCase):
    """The captain, roles, relays, policy captains, and envoy."""

    def policy(self, text, fleet="demo"):
        """Write the fleet's policy."""
        file = self.dir / "xdg" / "agent-fleet" / "fleets" / fleet / "policy.yaml"
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(text.replace("DIR", str(self.dir)), encoding="utf-8")

    def test_the_captain_is_found_by_role_and_an_admiral_acts_when_there_is_none(self):
        self.assertEqual(self.items()["captain"]["detail"], "the captain is Captain")
        self.write_config(self.config_text.replace("role: captain", "role: admiral"))
        self.assertIn("the admiral Captain acts as captain", self.items()["captain"]["detail"])

    def test_with_neither_the_user_is_asked_with_a_suggested_default_and_the_why(self):
        self.write_config(self.config_text.replace("role: captain", "role: builder"))
        found = self.items()
        asked = found["captain"]
        self.assertEqual(asked["status"], "missing")
        self.assertIn("admiral", asked["detail"])
        self.assertIn("fun", asked["step"]["why"])
        self.assertEqual(asked["step"]["suggested_name"], "captain")
        self.assertIn("your choice", asked["step"]["name_question"])

    def test_a_role_step_lists_every_merged_role_and_carries_the_next_name_question(self):
        self.write_config(self.config_text.replace("    lane: crew\n    role: builder\n", "    lane: crew\n", 1))
        found = self.items()
        self.assertEqual(status(found, "role.worker2"), "missing")
        step = found["role.worker2"]["step"]
        self.assertEqual(len(step["options"]), len(self.ctx.config.agents) and len(
            load("roles").merged(self.ctx.config)))
        self.assertEqual(step["suggested_name"], "Envoy")
        self.write_config(self.config_text.replace("    lane: crew\n    role: builder\n", "    lane: crew\n", 1)
                          .replace("agents:", "setup:\n  envoy: declined\nagents:"))
        self.assertNotIn("suggested_name", self.items()["role.worker2"]["step"])

    def test_the_role_step_asks_the_captain_name_first_when_there_is_no_captain(self):
        self.write_config(self.config_text.replace("role: captain", "").replace("    \n", ""))
        self.assertEqual(self.items()["role.Captain"]["step"]["suggested_name"], "captain")

    def test_an_unreadable_configuration_of_another_work_area_is_info(self):
        other = self.dir / "other"
        (other / "agents").mkdir(parents=True)
        (other / "agents" / "fleet-config.yaml").write_text("schema: 1\nkind: agent-fleet-config\nbogus: 1\n")
        self.policy(f"captains:\n  - name: Boss\n    work_area: {other}\n")
        self.assertEqual(status(self.items(), "policy-captains.0.name"), "info")

    def test_an_unknown_role_is_wrong_and_peers_of_a_lane_must_share_a_role(self):
        self.write_config(self.config_text.replace("    lane: crew\n    role: builder\n  worker3",
                                                   "    lane: crew\n    role: wizard\n  worker3"))
        found = self.items()
        self.assertEqual(status(found, "role.worker2"), "wrong")
        self.assertEqual(status(found, "lane-roles.crew"), "wrong")

    def test_bad_role_definitions_are_one_wrong_item(self):
        self.write_config(self.config_text.replace("agents:", "roles:\n  odd: 3\nagents:"))
        self.assertEqual(status(self.items(), "roles"), "wrong")

    def test_relays_are_missing_until_the_key_is_set(self):
        self.assertEqual(status(self.items(), "relays"), "missing")
        self.write_config(self.config_text.replace("agents:", FIXED))
        self.assertEqual(status(self.items(), "relays"), "present")

    def test_the_envoy_is_found_declined_or_asked_for(self):
        self.assertEqual(status(self.items(), "envoy-agent"), "missing")
        self.assertEqual(self.items()["envoy-agent"]["step"]["suggested_name"], "Envoy")
        self.write_config(self.config_text.replace("agents:", "setup:\n  envoy: declined\nagents:"))
        self.assertIn("declined", self.items()["envoy-agent"]["detail"])
        self.write_config(self.config_text.replace("lane: crew\n    role: builder\n  worker3",
                                                   "lane: crew\n    role: envoy\n  worker3"))
        self.assertIn("the envoy is worker2", self.items()["envoy-agent"]["detail"])

    def test_a_standalone_captain_needs_no_envoy(self):
        self.write_config("schema: 1\nkind: agent-fleet-config\nfleet: demo\nagent_types:\n  source: DEFS\nagents:\n"
                          "  Solo:\n    purpose: Alone.\n    tui: claude\n    role: captain\n")
        self.assertEqual(status(self.items(), "envoy-agent"), "info")

    def test_a_policy_captain_missing_from_the_map_is_wrong_with_the_fix_and_the_placeholder_note(self):
        self.policy("captains:\n  - name: captain2\n    work_area: DIR\n  - work_area: DIR\n  - name: CAPTAIN\n"
                    "    work_area: DIR\n")
        found = self.items()
        wrong = found["policy-captains.0.name"]
        self.assertEqual(wrong["status"], "wrong")
        self.assertIn("seeded placeholder", wrong["detail"])
        self.assertIn("set captains.0.name Captain", wrong["detail"])
        self.assertEqual(status(found, "policy-captains.1.name"), "present")
        self.assertEqual(status(found, "policy-captains.2.name"), "present")

    def test_the_fix_names_a_placeholder_seat_when_the_map_has_no_captain(self):
        self.write_config(self.config_text.replace("role: captain", "role: builder"))
        self.policy("captains:\n  - name: Boss\n    work_area: DIR\n")
        self.assertIn("set captains.0.name SEAT", self.items()["policy-captains.0.name"]["detail"])

    def test_an_acting_admiral_is_compared_the_same_way(self):
        self.policy("admiral:\n  name: Nelson\n  work_area: DIR\n  workspace_id: w1\n  worker_workspace_id: w2\n")
        self.assertIn("set admiral.name", self.items()["policy-admiral.name"]["detail"])
        self.policy("admiral:\n  work_area: DIR\n  workspace_id: w1\n  worker_workspace_id: w2\n")
        self.assertEqual(status(self.items(), "policy-admiral.name"), "wrong")

    def test_with_no_agents_map_only_a_placeholder_is_info(self):
        (self.dir / "agents" / "fleet-config.yaml").unlink()
        self.policy("captains:\n  - name: captain\n    work_area: DIR\n  - name: Boss\n    work_area: DIR\n")
        found = self.items(env={**self.env, "FLEET_MONITOR_FLEET": "demo"})
        self.assertEqual(status(found, "policy-captains.0.name"), "info")
        self.assertEqual(status(found, "policy-captains.1.name"), "present")

    def test_another_work_area_is_compared_with_its_own_configuration(self):
        other = self.dir / "other"
        (other / "agents").mkdir(parents=True)
        (other / "agents" / "fleet-config.yaml").write_text(
            "schema: 1\nkind: agent-fleet-config\nagents:\n  Boss:\n    purpose: x\n    tui: claude\n"
            "    role: captain\n")
        self.policy(f"captains:\n  - name: boss\n    work_area: {other}\n  - name: Nobody\n    work_area: {other}\n"
                    f"  - name: Lost\n    work_area: {self.dir / 'missing'}\n  - name: NoArea\n  - name: Bad\n"
                    "    work_area: 5\n")
        found = self.items()
        self.assertEqual(status(found, "policy-captains.0.name"), "present")
        self.assertEqual(status(found, "policy-captains.1.name"), "wrong")
        for number in (2, 3, 4):
            self.assertEqual(status(found, f"policy-captains.{number}.name"), "info")

    def test_an_unreadable_policy_is_info_and_an_absent_one_is_silent(self):
        self.assertFalse([entry for entry in self.items() if entry.startswith("policy")])
        self.policy("a: [unclosed\n")
        self.assertEqual(status(self.items(), "policy"), "info")


if __name__ == "__main__":
    unittest.main()
