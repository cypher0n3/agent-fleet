"""Tests of the config, work-root, inboxes, agent-homes, task-board, decision-log, work-log, daemon, and meta areas.

Cites R-SETUP-002, R-SETUP-011, R-SETUP-012, R-FLEET-193, R-PEER-010.
"""

import os
import unittest

from .setup_support import FakeHost, SetupCase, herdr_answer, ok
from .support import load

probe = load("setup_probe")


def status(found, item_id):
    """Return the status of one item."""
    return found[item_id]["status"]


class LayoutTests(SetupCase):
    """The configuration files, the work root, inboxes, and homes."""

    def test_no_configuration_file_asks_where_it_should_live(self):
        (self.dir / "agents" / "fleet-config.yaml").unlink()
        asked = self.items()["file"]
        self.assertEqual(asked["status"], "missing")
        self.assertEqual(len(asked["step"]["options"]), 2)

    def test_a_configuration_that_fails_its_rules_is_wrong_and_the_check_goes_on(self):
        self.write_config("schema: 1\nkind: agent-fleet-config\nfleet: demo\nbogus: 1\n")
        found = self.items(env={**self.env, "FLEET_MONITOR_FLEET": "Bad Name"})
        self.assertEqual(status(found, "file"), "wrong")
        self.assertIsNone(self.ctx.config.fleet)
        self.assertIn("work-root", [entry["area"] for entry in found.values()])
        self.assertEqual(status(self.items(fleet="demo"), "file"), "wrong")
        self.assertEqual(self.ctx.config.fleet, "demo")

    def test_both_file_names_in_one_folder_are_wrong(self):
        (self.dir / "agents" / "fleets.yaml").write_text("schema: 1\nkind: agent-fleet-config\nfleets: {}\n")
        found = self.items()
        self.assertEqual((status(found, "file"), status(found, "tracked-both")), ("wrong", "wrong"))
        folder = self.dir / "xdg" / "agent-fleet"
        folder.mkdir(parents=True)
        for name in ("fleet-config.yaml", "fleets.yaml"):
            (folder / name).write_text("x: 1\n")
        self.assertEqual(status(self.items(), "per-user-both"), "wrong")

    def test_a_per_user_file_wins_and_the_tracked_one_is_reported_ignored(self):
        folder = self.dir / "xdg" / "agent-fleet"
        folder.mkdir(parents=True)
        (folder / "fleet-config.yaml").write_text(self.config_text.replace("DEFS", str(self.defs)))
        found = self.items()
        self.assertEqual(status(found, "tracked-ignored"), "wrong")
        self.assertIn(str(folder), found["file"]["detail"])

    def test_a_file_at_an_old_place_is_wrong(self):
        (self.dir / "agent_files").mkdir()
        (self.dir / "agent_files" / "fleet-config.yaml").write_text("x: 1\n")
        (self.dir / "fleet-config.yaml").write_text("x: 1\n")
        found = self.items()
        self.assertEqual(status(found, "old-place.fleet-config.yaml"), "wrong")
        self.assertEqual(status(found, "old-place.agent_files/fleet-config.yaml"), "wrong")

    def test_a_fleet_name_that_differs_from_the_files_is_wrong(self):
        self.assertEqual(status(self.items(fleet="other"), "fleet-name"), "wrong")
        self.assertNotIn("fleet-name", self.items(fleet="DEMO"))

    def test_entry_rule_problems_are_config_items(self):
        broken = "worker1:\n    purpose: Builds.\n    tui: nokind\n    captain: Nobody"
        self.write_config(self.config_text.replace("worker1:\n    purpose: Builds.\n    tui: claude", broken))
        found = self.items()
        self.assertEqual(status(found, "unknown_tui.worker1"), "wrong")
        self.assertEqual(status(found, "unknown_captain.worker1"), "wrong")

    def test_an_unsafe_lane_is_wrong_and_the_entry_is_left_out_of_every_other_area(self):
        self.write_config(self.config_text.replace("lane: crew\n    role: builder\n  worker3",
                                                   "lane: Bad Lane\n    role: builder\n  worker3"))
        found = self.items()
        self.assertEqual(status(found, "lane.worker2"), "wrong")
        self.assertNotIn("home.worker2", found)
        self.assertNotIn("inbox.worker2", found)
        self.assertIn("home.worker3", found)

    def test_the_agent_root_and_its_data_folder_are_required(self):
        found = self.items()
        self.assertEqual((status(found, "agents"), status(found, "data")), ("present", "missing"))
        (self.dir / "agents" / "_data").mkdir()
        self.assertEqual(status(self.items(), "data"), "present")
        (self.dir / "agents" / "fleet-config.yaml").rename(self.dir / "fleet-config.yaml")

    def test_missing_homes_and_inboxes_are_created_in_order_with_a_note_each_and_the_gitignore_holds_a_star(self):
        found = self.items()
        self.assertEqual((status(found, "home.worker2"), status(found, "inbox.worker2")), ("present", "present"))
        inbox = self.dir / "agents" / "+crew" / "worker2" / "_inbox"
        self.assertEqual((inbox / ".gitignore").read_text(), "*\n")
        self.assertTrue((inbox / "read").is_dir())
        notes = [note["file"] for note in self.ctx.notes if "worker2" in note["file"]]
        self.assertEqual(notes, [str(inbox.parent), str(inbox), str(inbox / "read"), str(inbox / ".gitignore")])
        self.items()
        self.assertEqual(len([note for note in self.ctx.notes if note["code"] == "created"]), 0)

    def test_a_file_where_the_inbox_belongs_is_wrong_with_the_code_and_the_rest_goes_on(self):
        (self.dir / "agents" / "worker1").mkdir()
        (self.dir / "agents" / "worker1" / "_inbox").write_text("x")
        found = self.items()
        self.assertEqual(status(found, "inbox.worker1"), "wrong")
        self.assertEqual(found["inbox.worker1"]["code"], "inbox_unusable")
        self.assertEqual(status(found, "inbox.Captain"), "present")

    def test_a_dry_run_keeps_the_missing_findings(self):
        found = self.items(dry_run=True)
        self.assertEqual((status(found, "home.worker1"), status(found, "inbox.worker1")), ("missing", "missing"))
        self.assertFalse((self.dir / "agents" / "worker1").exists())
        (self.dir / "agents" / "worker1" / "_inbox" / "read").mkdir(parents=True)
        self.assertEqual(status(self.items(dry_run=True), "inbox.worker1"), "missing")
        self.assertIn(".gitignore", self.items(dry_run=True)["inbox.worker1"]["detail"])

    def test_folders_that_do_not_match_the_map_are_wrong(self):
        (self.dir / "agents" / "stray").mkdir()
        (self.dir / "agents" / "+other" / "worker1").mkdir(parents=True)
        found = self.items(dry_run=True)
        self.assertEqual(status(found, "unlisted.stray"), "wrong")
        self.assertEqual(status(found, "lane.worker1"), "wrong")
        self.assertEqual(status(found, "home.Captain"), "missing")

    def test_a_lane_that_is_an_agent_and_peers_with_different_captains_are_wrong(self):
        self.write_config(self.config_text.replace("lane: crew\n    role: builder\n  worker3",
                                                   "lane: worker1\n    role: builder\n  worker3"))
        self.assertEqual(status(self.items(), "lane_is_agent.worker2"), "wrong")
        self.write_config(self.config_text.replace("worker2:\n", "worker2:\n    captain: Captain\n"))
        self.assertEqual(status(self.items(), "lane_captains.lanes"), "wrong")

    def test_two_folders_that_differ_only_in_case_make_the_home_wrong(self):
        (self.dir / "agents" / "captain").mkdir()
        (self.dir / "agents" / "CAPTAIN").mkdir()
        found = self.items()
        self.assertEqual(status(found, "home.Captain"), "wrong")
        self.assertEqual(status(found, "inbox.Captain"), "wrong")


class DataTests(SetupCase):
    """The task board, the decision log, and the work log root."""

    def data(self):
        """Create and return the `_data` folder."""
        folder = self.dir / "agents" / "_data"
        folder.mkdir(exist_ok=True)
        return folder

    def test_the_task_board_is_missing_present_wrong_or_info(self):
        self.assertEqual(status(self.items(), "task-board"), "missing")
        board = self.data() / "todos.yaml"
        board.write_text("schema: 1\nkind: agent-fleet-todo\ntasks: []\n")
        self.assertEqual(status(self.items(), "task-board"), "present")
        board.write_text("schema: 1\nkind: other\n")
        self.assertEqual(status(self.items(), "task-board"), "wrong")
        board.write_text("schema: 1\nkind: agent-fleet-todo\nx: [unclosed\n")
        self.assertEqual(status(self.items(), "task-board"), "wrong")
        board.unlink()
        self.write_config("schema: 1\nkind: agent-fleet-config\nfleet: demo\nagent_types:\n  source: DEFS\nagents:\n"
                          "  Solo:\n    purpose: Alone.\n    tui: claude\n    role: captain\n")
        self.assertEqual(status(self.items(), "task-board"), "info")

    def test_the_decision_log_is_info_without_its_skill_and_checked_with_it(self):
        skills = self.dir / "skills"
        skills.mkdir()
        self.assertEqual(status(self.items(skills_root=skills), "decision-log"), "info")
        (skills / "decision-log").mkdir()
        (skills / "decision-log" / "SKILL.md").write_text("x")
        self.assertEqual(status(self.items(skills_root=skills), "decision-log"), "missing")
        (self.data() / "decisions.yaml").write_text("schema: 1\nkind: agent-fleet-decision-log\n")
        self.assertEqual(status(self.items(skills_root=skills), "decision-log"), "present")

    def test_a_work_log_root_with_no_day_files_or_no_folder_is_present(self):
        self.assertIn("first entry creates", self.items()["root"]["detail"])
        (self.data() / "worklog").mkdir()
        self.assertEqual(status(self.items(), "root"), "present")

    def test_day_files_and_no_root_file_ask_for_the_zone_recovered_from_the_newest_day_file(self):
        month = self.data() / "worklog" / "2026-12-est"
        month.mkdir(parents=True)
        (month / "2026-12-26.yaml").write_text("meta:\n  timezone: Europe/Paris\n")
        (month / "2026-12-27.yaml").write_text("meta:\n  timezone: Not/AZone\n")
        (month / "2026-12-25.yaml").write_text("meta:\n  timezone: 5\n")
        (month / "2026-12-24.yaml").write_text("x: [unclosed\n")
        (month / "2026-12-23.yaml").write_text("- list\n")
        found = self.items()
        self.assertEqual(status(found, "root"), "wrong")
        step = found["root"]["step"]
        self.assertEqual((step["zone"], step["source"].endswith("2026-12-26.yaml")), ("Europe/Paris", True))
        self.assertFalse((self.data() / "worklog" / "work-log.yaml").exists())

    def test_with_no_zone_in_any_day_file_the_user_is_asked_and_nothing_is_guessed(self):
        month = self.data() / "worklog" / "2026-12-est"
        month.mkdir(parents=True)
        (month / "2026-12-26.yaml").write_text("meta: {}\n")
        step = self.items()["root"]["step"]
        self.assertNotIn("zone", step)
        self.assertIn("never guesses", step["question"])

    def test_a_root_file_is_checked_for_its_header_and_its_zone(self):
        root = self.data() / "worklog"
        root.mkdir()
        file = root / "work-log.yaml"
        file.write_text("schema: 1\nkind: agent-fleet-work-log-root\ntimezone: America/Toronto\n")
        self.assertIn("America/Toronto", self.items()["root"]["detail"])
        file.write_text("schema: 1\nkind: agent-fleet-work-log-root\ntimezone: Not/AZone\n")
        unknown = self.items()["root"]
        self.assertIn("unknown time zone", unknown["detail"])
        self.assertNotIn("zone", unknown["step"])
        file.write_text("schema: 1\nkind: agent-fleet-work-log-root\n")
        self.assertIn("cannot be read", self.items()["root"]["detail"])
        file.write_text("not a root file\n")
        self.assertEqual(status(self.items(), "root"), "wrong")
        file.write_text("schema: 1\nkind: agent-fleet-work-log-root\ntimezone: 5\n")
        self.assertEqual(status(self.items(), "root"), "wrong")

    def test_the_configured_work_log_root_is_used(self):
        root = self.dir / "elsewhere"
        (root / "2026-12-est").mkdir(parents=True)
        (root / "2026-12-est" / "2026-12-27.yaml").write_text("meta: {}\n")
        self.write_config(self.config_text.replace("agents:", f"work_log:\n  root: {root}\nagents:"))
        self.assertEqual(status(self.items(), "root"), "wrong")


class DaemonTests(SetupCase):
    """The fleet monitor unit, the boot order, and the budget watch timer."""

    UNIT = "fleet-monitor@demo.service"

    def answers(self, enabled=True, active=True, cycle=None):
        """Return answers for the systemd queries."""
        answers = herdr_answer()
        answers[f"systemctl --user is-enabled {self.UNIT}"] = probe.Outcome(0 if enabled else 1, "")
        answers[f"systemctl --user is-active {self.UNIT}"] = probe.Outcome(0 if active else 3, "")
        answers[f"systemd-analyze --user verify default.target {self.UNIT}"] = ok(cycle or "")
        return answers

    def test_an_installed_enabled_running_unit_is_present(self):
        found = self.items(fake=FakeHost(answers=self.answers()))
        self.assertEqual((status(found, "fleet-monitor"), status(found, "boot-order")), ("present", "present"))

    def test_a_unit_that_is_not_all_three_is_a_step_that_names_the_template_and_enables_nothing(self):
        for enabled, active in ((False, True), (True, False)):
            fake = FakeHost(answers=self.answers(enabled, active))
            found = self.items(fake=fake)
            self.assertEqual(status(found, "fleet-monitor"), "missing")
        self.assertIn("fleet-monitor@.service", found["fleet-monitor"]["step"]["why"])
        read_only = (["herdr", "agent", "list"], ["herdr", "workspace", "list"], ["systemctl", "--user", "is-enabled"],
                     ["systemctl", "--user", "is-active"], ["systemd-analyze", "--user", "verify"])
        self.assertTrue(all(call[0][:3] in read_only for call in fake.calls))

    def test_a_standalone_captain_only_gets_info(self):
        self.write_config("schema: 1\nkind: agent-fleet-config\nfleet: demo\nagent_types:\n  source: DEFS\nagents:\n"
                          "  Solo:\n    purpose: Alone.\n    tui: claude\n    role: captain\n")
        self.assertEqual(status(self.items(fake=FakeHost(answers=self.answers(False, False))), "fleet-monitor"),
                         "info")

    def test_declined_is_present_and_nothing_is_looked_up(self):
        self.write_config(self.config_text.replace("agents:", "setup:\n  fleet_monitor: declined\nagents:"))
        fake = FakeHost(answers=self.answers(False, False))
        found = self.items(fake=fake)
        self.assertEqual(status(found, "fleet-monitor"), "present")
        self.assertEqual(status(found, "boot-order"), "info")
        self.assertFalse([call for call in fake.calls if call[0][0] in ("systemctl", "systemd-analyze")])

    def test_with_no_fleet_name_nothing_is_looked_up(self):
        self.write_config(self.config_text.replace("fleet: demo\n", ""))
        found = self.items()
        self.assertEqual((status(found, "fleet-monitor"), status(found, "boot-order")), ("info", "info"))

    def test_an_ordering_cycle_is_wrong_and_names_the_units(self):
        cycle = "default.target: Found ordering cycle on herdr.service/start\nJob herdr.service/start deleted to break"
        found = self.items(fake=FakeHost(answers=self.answers(cycle=cycle)))
        self.assertEqual(status(found, "boot-order"), "wrong")
        self.assertIn("herdr.service", found["boot-order"]["detail"])
        self.assertIn("Before=", found["boot-order"]["detail"])
        self.assertIn("daemon-reload", found["boot-order"]["step"]["question"])

    def test_boot_order_is_not_applicable_without_linux_or_systemd_analyze(self):
        for fake in (FakeHost(found=("herdr", "systemctl"), answers=self.answers()),
                     FakeHost(system="Plan9", answers=self.answers())):
            self.assertIn("not applicable", self.items(fake=fake)["boot-order"]["detail"])

    def test_launchd_reads_the_printed_state(self):
        label = f"gui/{os.getuid()}/fleet-monitor.demo"
        for printed, expected in ((ok("state = running"), "present"), (ok("state = waiting"), "missing"),
                                  (probe.Outcome(113, "no such"), "missing")):
            fake = FakeHost(found=("herdr", "launchctl"), system="Darwin",
                            answers={**herdr_answer(), f"launchctl print {label}": printed})
            self.assertEqual(status(self.items(fake=fake), "fleet-monitor"), expected)

    def test_a_system_with_no_supported_query_is_info(self):
        for fake in (FakeHost(found=("herdr",)), FakeHost(found=("herdr",), system="Darwin"),
                     FakeHost(system="Plan9")):
            self.assertEqual(status(self.items(fake=fake), "fleet-monitor"), "info")

    def policy(self, text):
        """Write the fleet's policy."""
        file = self.dir / "xdg" / "agent-fleet" / "fleets" / "demo" / "policy.yaml"
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(text)

    TIMER = "systemctl --user is-active quartermaster-budget-watch@demo.timer"

    def test_pools_with_no_active_watch_timer_are_reported_and_an_active_timer_is_present(self):
        self.policy("budget:\n  pools:\n    - name: claude-max\n")
        missing = self.items(fake=FakeHost(answers=self.answers()))
        self.assertEqual(status(missing, "budget-watch"), "missing")
        self.assertIn("quartermaster-budget-watch@.timer", missing["budget-watch"]["step"]["why"])
        active = {**self.answers(), self.TIMER: ok("active")}
        self.assertEqual(status(self.items(fake=FakeHost(answers=active)), "budget-watch"), "present")
        self.assertIn(("is-active", "quartermaster-budget-watch@demo.timer"),
                      [(call[0][2], call[0][3]) for call in self.fake.calls if call[0][0] == "systemctl"])

    def test_launchd_lists_the_watch_job_by_label(self):
        self.policy("budget:\n  pools:\n    - name: p\n")
        listing = "PID\tStatus\tLabel\n-\t0\tquartermaster-budget-watch.demo\n"
        for text, expected in ((listing, "present"), ("PID\tStatus\tLabel\n-\t0\tother\n\n", "missing")):
            fake = FakeHost(found=("herdr", "launchctl"), system="Darwin",
                            answers={**herdr_answer(), "launchctl list": ok(text)})
            self.assertEqual(status(self.items(fake=fake), "budget-watch"), expected)

    def test_pools_on_a_system_with_no_timer_query_are_info_and_no_pools_is_silent(self):
        self.policy("budget:\n  pools:\n    - name: p\n")
        self.assertEqual(status(self.items(fake=FakeHost(system="Plan9")), "budget-watch"), "info")
        self.policy("budget:\n  pools: []\n")
        self.assertNotIn("budget-watch", self.items())


class MetaTests(SetupCase):
    """The meta area."""

    def test_a_meta_repository_is_skipped_with_a_reason_and_none_is_silent(self):
        self.assertNotIn("check", self.items())
        (self.dir / ".gitmodules").write_text("")
        self.assertEqual(status(self.items(), "check"), "info")
        (self.dir / ".gitmodules").unlink()
        self.write_config(self.config_text.replace("agents:", "meta:\n  path: .\nagents:"))
        self.assertEqual(status(self.items(), "check"), "info")


if __name__ == "__main__":
    unittest.main()
