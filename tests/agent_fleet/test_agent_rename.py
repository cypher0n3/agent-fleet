"""Tests of `fleet_agents.py entry rename` and the tool runner it uses.

Cites R-FLEET-210 to R-FLEET-212 and docs/specs/fleet-config.md#renaming-an-agent. The policy and todos tools are fakes
that record their command lines; the real runner has its own tests against small scripts.
"""

import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from agent_fleet_lib import fleet_config, yaml_subset
from agent_fleet_lib.errors import FleetError

from .support import FakeHerdr, load
from .test_agent_launch import LaunchCase

state_paths, delegate, agent_rename, entries = (load(name) for name in (
    "state_paths", "delegate", "agent_rename", "entries"))


ADA = {"name": "ada", "fleet": "demo", "type": "coder"}


class RenameCase(LaunchCase):
    """The fleet of the launch tests, with `ada` at home."""

    def setUp(self):
        super().setUp()
        self.home().mkdir()
        (self.home() / "AGENTS.md").write_text("rules", encoding="utf-8")
        (self.home() / "_inbox").mkdir()
        (self.home() / "_inbox" / "m.md").write_text("mail", encoding="utf-8")

    def fleet_file(self, name, body):
        """Write a file of the fleet's configuration folder (policy, hang watch list)."""
        folder = fleet_config.config_folder(self.env) / "fleets" / "demo"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / name).write_text(yaml_subset.dumps(body), encoding="utf-8")

    def rename(self, *argv, **kwargs):
        """Run `entry rename ADA ZED` with these extras."""
        return self.entry("rename", *(argv or ("ada", "zed")), herdr=FakeHerdr(), **kwargs)

    def events(self):
        """Return the (event, step) pairs of the event log."""
        path = state_paths.event_log_file(self.env, "demo")
        found = yaml_subset.loads(path.read_text(encoding="utf-8"))["events"] if path.exists() else []
        return [(item["event"], item["data"]["step"]) for item in found]

    def board(self, tasks):
        """Write the default board with these tasks."""
        folder = self.dir / "agents" / "_data"
        folder.mkdir(exist_ok=True)
        (folder / "todos.yaml").write_text(yaml_subset.dumps({"todos": tasks}), encoding="utf-8")
        return folder / "todos.yaml"


class RenameTests(RenameCase):
    """The plan and its steps."""

    def test_the_home_the_map_and_the_inbox_move_and_the_captain_values_follow(self):
        run = self.rename()
        self.assertEqual(run.status, 0, run.out)
        doc = run.doc
        self.assertEqual((doc["agent"], doc["new_name"], doc["dry_run"], doc["relaunch"]),
                         ("ada", "zed", False, "fleet_agents.py agent launch zed"))
        self.assertEqual(len(doc["steps"]), 3)
        self.assertFalse(self.home().exists())
        self.assertEqual((self.home("zed") / "_inbox" / "m.md").read_text(encoding="utf-8"), "mail")
        self.assertTrue((self.home("zed") / "_inbox" / "read").is_dir())
        names = fleet_config.load(None, self.env, self.dir).agents
        self.assertIn("zed", names)
        self.assertNotIn("ada", names)
        self.assertEqual(list(names)[:2], ["Captain", "zed"])
        self.assertEqual(self.events(), [("agent_rename_move", "home"), ("agent_rename_map", "map"),
                                         ("agent_rename_move", "inbox")])
        self.assertEqual(self.tool_calls, [])

    def test_captains_named_in_other_entries_are_renamed_too_and_an_agent_actor_is_logged(self):
        self.assertEqual(self.entry("rename", "Captain", "Boss", herdr=FakeHerdr()).status, 0)
        agents = fleet_config.load(None, self.env, self.dir).agents
        self.assertEqual({agents[name]["captain"] for name in ("ada", "bob")}, {"Boss"})
        folder = self.dir / "agents" / "bob"
        folder.mkdir()
        run = self.entry("rename", "bob", "rob", herdr=FakeHerdr(), cwd=folder, env={**self.env, "HERDR_ENV": "1"})
        self.assertEqual(run.status, 0, run.out)
        log = yaml_subset.loads(state_paths.event_log_file(self.env, "demo").read_text(encoding="utf-8"))["events"]
        self.assertEqual(log[-1]["actor"], "bob@demo")

    def test_a_dry_run_lists_the_steps_and_changes_nothing(self):
        run = self.rename("ada", "zed", "--dry-run")
        self.assertEqual((run.status, run.doc["dry_run"], len(run.doc["steps"])), (0, True, 3))
        self.assertTrue(self.home().exists())
        self.assertEqual(self.events(), [])
        self.assertIn("ada", fleet_config.load(None, self.env, self.dir).agents)

    def test_the_checks_refuse_before_anything_is_written(self):
        for argv, code in ((("ghost", "zed"), "agent_not_found"), (("ada", "bob"), "config_conflict"),
                           (("ada", "BOB"), "config_conflict"), (("ada", "Bad Name"), "identity_invalid"),
                           (("ada", "ada"), "invalid_input")):
            run = self.rename(*argv)
            self.assertEqual((run.status, run.error["code"]), (run.status, code), run.out)
            self.assertNotEqual(run.status, 0)
        self.assertEqual(self.rename("ada").status, 2)
        self.assertTrue(self.home().exists())
        self.assertEqual(self.events(), [])

    def test_an_existing_new_home_a_running_agent_and_a_lane_name_are_refused(self):
        self.home("zed").mkdir()
        self.assertEqual(self.rename().error["code"], "config_conflict")
        self.home("zed").rmdir()
        run = self.entry("rename", "ada", "zed", herdr=FakeHerdr([{"name": "ADA", "pane_id": "w1:p1"}]))
        self.assertEqual(run.error["code"], "agent_already_running")
        self.assertEqual(run.error["remedies"][0]["command"][-2:], ["stop", "ada"])
        lane = self.entry("set", "ada", "lane", "crew")
        self.assertEqual(lane.status, 0, lane.out)
        self.assertEqual(self.rename("bob", "crew").error["code"], "config_conflict")

    def test_a_task_in_progress_claimed_by_the_agent_is_refused_and_an_open_one_is_reassigned(self):
        self.board([{"id": "t1", "status": "in_progress", "claim": {"by": ADA},
                     "assignee": {"name": "ada", "type": "coder"}}])
        run = self.rename()
        self.assertEqual((run.status, run.error["code"], run.error["tasks"]), (10, "rename_refused", ["t1"]))
        self.assertTrue(self.home().exists())
        board = self.board([
            {"id": "t1", "status": "pending", "assignee": {"name": "Ada", "type": "coder"}, "subtasks": [
                {"id": "t1.1", "status": "blocked", "assignee": {"name": "ada", "type": "coder"}}]},
            {"id": "t2", "status": "done", "assignee": {"name": "ada", "type": "coder"}},
            {"id": "t3", "status": "pending", "assignee": {"name": "bob", "type": "coder"}}, "stray"])
        with mock.patch.object(agent_rename, "require_skill", return_value=Path("/skills/task-management/scripts")):
            run = self.rename()
        self.assertEqual(run.status, 0, run.out)
        self.assertEqual(self.tool_calls, [
            ("todos.py", ["update", "t1", "--file", str(board), "--assignee", "zed", "--assignee-type", "coder"]),
            ("todos.py", ["update", "t1.1", "--file", str(board), "--assignee", "zed", "--assignee-type", "coder"])])
        log = yaml_subset.loads(state_paths.event_log_file(self.env, "demo").read_text(encoding="utf-8"))["events"]
        board_event = [item for item in log if item["event"] == "agent_rename_board"][0]["data"]
        self.assertEqual((board_event["old"], board_event["new"], board_event["count"]), ("ada", "zed", 1))
        self.assertEqual([item for item in self.events() if item[1] == "board"], [("agent_rename_board", "board")] * 2)

    def test_the_board_comes_from_the_policy_when_it_names_one(self):
        elsewhere = self.dir / "other.yaml"
        elsewhere.write_text(yaml_subset.dumps({"todos": [{"id": "x", "status": "pending",
                                                           "assignee": {"name": "ada"}}]}), encoding="utf-8")
        self.fleet_file("policy.yaml", {"work": {"todos": str(elsewhere)}})
        with mock.patch.object(agent_rename, "require_skill", return_value=Path("/s")):
            self.assertEqual(self.rename().status, 0)
        self.assertEqual(self.tool_calls[0][1][3], str(elsewhere))
        self.assertEqual(self.tool_calls[0][1][-1], "agent")

    def test_every_policy_field_that_names_the_agent_is_set_through_the_policy_tool(self):
        inbox = str(self.home() / "_inbox")
        self.fleet_file("policy.yaml", {
            "captains": [{"name": "ada", "inbox": inbox, "admiral": "Captain"},
                         {"name": "Captain", "quartermaster": "ADA"}, "stray"],
            "quartermaster": {"name": "ada"}, "admiral": "none", "quartermaster_captain": "ada"})
        self.assertEqual(self.rename().status, 0)
        sets = [call[1][2:] for call in self.tool_calls]
        self.assertEqual(sets, [["set", "captains.0.name", "zed"],
                                ["set", "captains.0.inbox", str(self.home("zed") / "_inbox")],
                                ["set", "captains.1.quartermaster", "zed"], ["set", "quartermaster.name", "zed"],
                                ["set", "quartermaster_captain", "zed"]])
        self.assertEqual({call[0] for call in self.tool_calls}, {"fleet_monitor_policy.py"})
        self.assertEqual(self.tool_calls[0][1][:2], ["--fleet", "demo"])
        policy = [item for item in self.events() if item[0] == "agent_rename_policy"]
        self.assertEqual(len(policy), 5)

    def test_hang_watch_entries_move_and_a_captains_own_list_moves_with_its_name(self):
        listed = {"Captain": [{"name": "ada"}, {"pane": "w1:p9"}, {"name": "bob"}],
                  "ada": [{"name": "bob"}, {"pane": "w1:p4"}, 3]}
        self.fleet_file("hang_watch.yaml", {"captains": listed})
        self.assertEqual(self.rename().status, 0)
        watches = [call[1][2:] for call in self.tool_calls]
        self.assertEqual(watches, [["watch", "add", "Captain", "zed"], ["watch", "remove", "Captain", "ada"],
                                   ["watch", "add", "zed", "bob"], ["watch", "remove", "ada", "bob"],
                                   ["watch", "add", "zed", "pane:w1:p4"], ["watch", "remove", "ada", "pane:w1:p4"]])
        self.fleet_file("hang_watch.yaml", {"captains": []})
        self.tool_calls.clear()
        self.assertEqual(self.rename("zed", "ada").status, 0)
        self.assertEqual(self.tool_calls, [])

    def test_a_failed_map_write_renames_the_home_back(self):
        failure = FleetError("file_invalid", "no", subject="x")
        with mock.patch.object(entries, "write", side_effect=failure):
            run = self.rename()
        self.assertEqual(run.error["code"], "file_invalid")
        self.assertTrue((self.home() / "AGENTS.md").is_file())
        self.assertFalse(self.home("zed").exists())
        self.home().rename(self.dir / "moved")
        with mock.patch.object(entries, "write", side_effect=failure):
            self.assertEqual(self.rename().error["code"], "file_invalid")

    def test_a_repeat_after_the_home_moved_does_the_rest(self):
        self.home().rename(self.home("zed"))
        run = self.rename()
        self.assertEqual(run.status, 0, run.out)
        self.assertEqual(len(run.doc["steps"]), 2)

    def test_an_inbox_outside_the_home_moves_to_the_new_names_inbox(self):
        text = self.config_text.replace("agents:", "layout:\n  inbox: \"{root}/_mail/{name}\"\nagents:", 1)
        (self.dir / "agents" / "fleet-config.yaml").write_text(text.replace("DEFS", str(self.defs)), encoding="utf-8")
        outside = self.dir / "agents" / "_mail" / "ada"
        outside.mkdir(parents=True)
        (outside / "m.md").write_text("mail", encoding="utf-8")
        run = self.rename()
        self.assertEqual(run.status, 0, run.out)
        self.assertEqual((self.dir / "agents" / "_mail" / "zed" / "m.md").read_text(encoding="utf-8"), "mail")
        self.assertFalse(outside.exists())

    def test_the_sessions_of_a_start_folder_tui_are_named(self):
        self.home("eve").mkdir()
        self.home("fay").mkdir()
        keeper = self.rename("eve", "eve2").doc["sessions"]
        self.assertTrue(keeper["from"].endswith("-agents-eve"))
        self.assertTrue(keeper["to"].endswith("-agents-eve2"))
        self.assertIn("moves and copies nothing", keeper["note"])
        self.assertIn("old folder", self.rename("fay", "fay2").doc["sessions"]["note"])
        self.assertNotIn("sessions", self.rename().doc)

    def test_both_names_are_needed(self):
        self.assertEqual(self.entry("rename").status, 2)
        self.assertEqual(self.entry("rename", "ada").status, 2)


class ResumeTests(RenameCase):
    """A rename that stopped part way is finished by running it again; the board reads follow the task file."""

    def fail_event_at(self, number):
        """Return a patch of the event writer that fails on its `number`th call only."""
        calls = []
        real = agent_rename.event_writer.record

        def record(*args, **kwargs):
            calls.append(1)
            if len(calls) == number:
                raise FleetError("file_unreadable", "the log cannot be read", subject="log")
            return real(*args, **kwargs)

        return mock.patch.object(agent_rename.event_writer, "record", side_effect=record)

    def test_an_event_that_fails_after_any_step_leaves_a_rename_the_next_run_finishes(self):
        self.fleet_file("policy.yaml", {"captains": [{"name": "ada"}]})
        self.fleet_file("hang_watch.yaml", {"captains": {"Captain": [{"name": "ada"}]}})
        for number in range(1, 6):
            with self.subTest(step=number):
                with self.fail_event_at(number):
                    self.assertEqual(self.rename().error["code"], "file_unreadable")
                self.tool_calls.clear()
                run = self.rename()
                self.assertEqual(run.status, 0, run.out)
                self.assertEqual(self.tool_calls[0][1][2:], ["set", "captains.0.name", "zed"])
                self.assertEqual(self.tool_calls[-1][1][2:], ["watch", "remove", "Captain", "ada"])
                self.assertTrue((self.home("zed") / "AGENTS.md").is_file())
                self.assertIn("zed", fleet_config.load(None, self.env, self.dir).agents)
                self.assertEqual(self.rename("zed", "ada").status, 0)

    def test_a_rerun_after_the_map_step_does_not_redo_it(self):
        with self.fail_event_at(2):
            self.rename()
        run = self.rename()
        self.assertNotIn("agents map", " ".join(run.doc["steps"]))
        self.assertEqual(self.rename("ghost", "zed2").error["code"], "agent_not_found")

    def test_a_write_error_on_the_map_renames_the_home_back(self):
        with mock.patch.object(entries, "write", side_effect=OSError("disk full")):
            run = self.rename()
        self.assertEqual(run.error["code"], "tool_failed")
        self.assertTrue((self.home() / "AGENTS.md").is_file())
        self.assertFalse(self.home("zed").exists())

    def test_the_claim_check_reads_claim_by_and_a_relative_board_follows_the_captains_work_area(self):
        area = self.dir / "area"
        area.mkdir()
        board = {"todos": [{"id": "t1", "status": "in_progress", "claim": {"by": {**ADA, "name": "Ada"}},
                            "assignee": {"name": "bob"}}]}
        (area / "t.yaml").write_text(yaml_subset.dumps(board), encoding="utf-8")
        captains = [{"name": "Other", "work_area": "/x"}, {"name": "Captain", "work_area": str(area)}]
        self.fleet_file("policy.yaml", {"captains": captains, "work": {"todos": "t.yaml"}})
        run = self.rename()
        self.assertEqual((run.status, run.error["tasks"]), (10, ["t1"]))
        board["todos"][0]["claim"] = {"by": {"name": "bob", "fleet": "demo", "type": "coder"}}
        (area / "t.yaml").write_text(yaml_subset.dumps(board), encoding="utf-8")
        self.assertEqual(self.rename().status, 0)
        (area / "t.yaml").write_text(yaml_subset.dumps({"todos": [
            {"id": "t9", "status": "pending", "assignee": {"name": "ada"}}]}), encoding="utf-8")
        with mock.patch.object(agent_rename, "require_skill", return_value=Path("/s")):
            self.assertEqual(self.rename("zed", "ada").status, 0)
            self.assertEqual(self.rename("ada", "zed").status, 0)
        self.assertEqual(self.tool_calls[-1][1][3], str(area / "t.yaml"))
        self.assertEqual(self.tool_calls[-1][1][1], "t9")

    def test_a_failed_map_write_leaves_no_plan_so_a_later_rename_runs_every_step(self):
        with mock.patch.object(entries, "write", side_effect=FleetError("file_invalid", "no", subject="x")):
            self.rename()
        self.assertEqual(list(state_paths.event_log_file(self.env, "demo").parent.glob("rename-*")), [])
        self.assertEqual(self.rename("ada", "zed").status, 0)
        self.assertIn("zed", fleet_config.load(None, self.env, self.dir).agents)

    def test_a_failed_later_step_keeps_the_plan_so_the_rename_can_be_finished(self):
        self.fleet_file("policy.yaml", {"captains": [{"name": "ada"}]})
        with mock.patch.object(self, "run_tool", side_effect=FleetError("tool_failed", "no", subject="x")):
            self.assertEqual(self.rename().error["code"], "tool_failed")
        self.assertEqual(len(list(state_paths.event_log_file(self.env, "demo").parent.glob("rename-*"))), 1)
        self.assertEqual(self.rename().status, 0)

    def test_an_os_error_from_the_log_after_the_home_step_puts_the_home_back(self):
        with mock.patch.object(agent_rename.event_writer, "record", side_effect=OSError("disk full")):
            self.assertNotEqual(self.rename().status, 0)
        self.assertTrue((self.home() / "AGENTS.md").is_file())
        self.assertFalse(self.home("zed").exists())

    def test_a_claim_held_by_the_agent_refuses_even_when_another_agent_is_the_assignee(self):
        by = {"name": "ada", "fleet": "demo", "type": "coder"}
        self.board([{"id": "t1", "status": "in_progress", "claim": {"by": by}, "assignee": {"name": "bob"}},
                    {"id": "t2", "status": "in_progress", "claim": {"by": "ada"}, "assignee": {"name": "bob"}}])
        run = self.rename()
        self.assertEqual((run.status, run.error["tasks"]), (10, ["t1"]))

    def test_a_name_that_is_not_listed_is_not_resumed_into_an_unrelated_agent(self):
        ghost = self.dir / "agents" / "ghost"
        ghost.mkdir()
        run = self.rename("ghost", "bob")
        self.assertEqual((run.status, run.error["code"]), (1, "agent_not_found"))
        self.assertTrue(ghost.is_dir())
        self.assertFalse((self.dir / "agents" / "bob" / "ghost").exists())
        self.assertEqual(self.events(), [])

    def test_a_resumed_rename_of_a_running_agent_is_refused_and_a_finished_one_leaves_no_plan(self):
        with self.fail_event_at(2):
            self.rename()
        plans = list(state_paths.event_log_file(self.env, "demo").parent.glob("rename-*"))
        self.assertEqual(len(plans), 1)
        running = self.entry("rename", "ada", "zed", herdr=FakeHerdr([{"name": "ADA", "pane_id": "w1:p1"}]))
        self.assertEqual(running.error["code"], "agent_already_running")
        self.assertTrue(plans[0].is_file())
        self.assertEqual(self.rename().status, 0)
        self.assertFalse(plans[0].exists())

    def test_a_log_that_fails_after_the_home_step_puts_the_home_back_and_drops_the_plan(self):
        with self.fail_event_at(1):
            self.assertEqual(self.rename().error["code"], "file_unreadable")
        self.assertTrue((self.home() / "AGENTS.md").is_file())
        self.assertFalse(self.home("zed").exists())
        self.assertEqual(list(state_paths.event_log_file(self.env, "demo").parent.glob("rename-*")), [])
        self.assertIn("ada", fleet_config.load(None, self.env, self.dir).agents)

    def test_a_resumed_rename_finds_the_work_area_of_a_captain_already_renamed_in_the_policy(self):
        area = self.dir / "area"
        area.mkdir()
        (area / "t.yaml").write_text(yaml_subset.dumps({"todos": [
            {"id": "t9", "status": "pending", "assignee": {"name": "Captain"}}]}), encoding="utf-8")
        self.fleet_file("policy.yaml", {"captains": [{"name": "Boss", "work_area": str(area)}],
                                        "work": {"todos": "t.yaml"}})
        with self.fail_event_at(2), mock.patch.object(agent_rename, "require_skill", return_value=Path("/s")):
            self.entry("rename", "Captain", "Boss", herdr=FakeHerdr())
        with mock.patch.object(agent_rename, "require_skill", return_value=Path("/s")):
            self.assertEqual(self.entry("rename", "Captain", "Boss", herdr=FakeHerdr()).status, 0)
        self.assertEqual(self.tool_calls[-1][1][3], str(area / "t.yaml"))


class DelegateTests(unittest.TestCase):
    """The runner of another tool's command line, against small real scripts."""

    def script(self, body):
        """Write a script into a scratch folder and return its path."""
        folder = tempfile.mkdtemp()
        self.addCleanup(lambda: subprocess.run(["rm", "-rf", folder], check=False))
        path = Path(folder) / "tool.py"
        path.write_text(body, encoding="utf-8")
        return path

    def test_a_tools_yaml_document_is_returned(self):
        path = self.script("import sys\nprint('seen: ' + ','.join(sys.argv[1:]))\n")
        self.assertEqual(delegate.run(path, ["a", "b"], {}), {"seen": "a,b"})

    def test_output_that_is_not_a_mapping_is_an_empty_one(self):
        self.assertEqual(delegate.run(self.script("print('- 1')\n"), [], {}), {})
        self.assertEqual(delegate.run(self.script("print('a: [')\n"), [], {}), {})

    def test_a_failure_is_tool_failed_with_the_tools_words(self):
        path = self.script("import sys\nprint('error: boom')\nsys.exit(3)\n")
        with self.assertRaises(FleetError) as caught:
            delegate.run(path, ["x"], {})
        self.assertEqual(caught.exception.code, "tool_failed")
        self.assertIn("exited 3", caught.exception.message)
        self.assertIn("boom", caught.exception.details["output"])


if __name__ == "__main__":
    unittest.main()
