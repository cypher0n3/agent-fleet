"""Tests of `kickoff.py`: the sections, the identity, the board, the inbox, liveness, and the exit status.

Cites R-FLEET-015, R-FLEET-069, R-PEER-004, R-KEEP-008, R-OUT-005, R-ROLE-028, R-ROLE-023.
"""

import io
import runpy
import sys
import unittest
from unittest import mock

from agent_fleet_lib import yaml_subset
from agent_fleet_lib.errors import FleetError

from . import git_support
from .support import SCRIPTS_TOOL, CONFIG, HEADER, FakeHerdr, FleetCase, load

kickoff_cli, kickoff_audit, monitor_state = load("kickoff_cli"), load("kickoff_audit"), load("monitor_state")
kickoff_repos, kickoff_rules = load("kickoff_repos"), load("kickoff_rules")
SECTIONS = ["kickoff", "liveness", "todos", "inbox", "rules", "repos"]


def task(identifier, assignee="worker1", status="pending", **fields):
    """Return one board task assigned to `assignee`."""
    found = {"id": identifier, "title": f"Task {identifier}", "status": status, "priority": "medium", **fields}
    if assignee:
        found["assignee"] = {"name": assignee, "fleet": "demo", "type": "builder"}
    return found


def board_text(*tasks):
    """Return the text of a board file holding `tasks`."""
    return yaml_subset.dumps({"schema": 1, "kind": "agent-fleet-todo", "meta": {"created": "2026-12-27T09:00:00-05:00"},
                              "todos": list(tasks)})


KICKOFF_CONFIG = CONFIG.replace("    role: builder\n", "    role: builder\n    type: coder\n")


class KickoffCase(FleetCase):
    """A work root with a board and the agent folders of the default fleet."""

    config_text = KICKOFF_CONFIG

    def setUp(self):
        super().setUp()
        for name in ("Captain", "worker1", "+crew/worker2", "+crew/worker3"):
            (self.dir / "agents" / name).mkdir(parents=True, exist_ok=True)
        self.board_path = self.dir / "agents" / "_data" / "todos.yaml"
        self.write_board()
        (self.dir / "agents" / "_data" / "decisions.yaml").write_text("schema: 1\n", encoding="utf-8")
        self.write_policy({"captains": [{"name": "Captain", "work_area": str(self.dir)}]})

    def write_policy(self, body, header="schema: 1\nkind: agent-fleet-policy\n"):
        """Write the fleet policy; `body` is a mapping, or text for a policy that is not valid."""
        path = self.dir / "xdg" / "agent-fleet" / "fleets" / "demo" / "policy.yaml"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(header + (body if isinstance(body, str) else yaml_subset.dumps(body)), encoding="utf-8")

    def write_board(self, *tasks):
        """Write the default board."""
        self.board_path.parent.mkdir(exist_ok=True)
        self.board_path.write_text(board_text(*tasks), encoding="utf-8")

    def kick(self, *argv, who="worker1", herdr=None, env=None, cwd=None):
        """Run kickoff from the folder of `who`, with the fixed clock, and return the run."""
        folder = cwd or (self.dir / "agents" / who)
        return self.call(*argv, tool=kickoff_cli, cwd=folder, herdr=herdr, env=env)


class DocumentTests(KickoffCase):
    """The shape of the document and what the identity section holds."""

    def test_the_sections_come_in_order_and_the_exit_is_zero(self):
        run = self.kick()
        self.assertEqual(run.status, 0, run.out)
        self.assertEqual(list(run.doc), [*SECTIONS, "done", "notes", "summary"])
        self.assertEqual([note["code"] for note in run.notes], ["defaulted", "created", "created", "created"])
        who = run.doc["kickoff"]
        self.assertEqual((who["agent"], who["address"], who["role"], who["type"], who["tui"]),
                         ("worker1", "worker1@demo", "builder", "coder", "claude"))
        self.assertEqual(who["home"], str(self.dir / "agents" / "worker1"))
        self.assertEqual(who["at"], "2026-12-27T10:00:00-05:00")
        self.assertFalse(who["captain"])
        self.assertEqual(run.doc["liveness"], {"status": "skipped", "reason": "not_in_herdr", "agents": []})
        self.assertEqual(run.doc["summary"]["text"], "0 open tasks, 0 unread, 0 errors")
        self.assertEqual(run.doc["done"]["next"],
                         "no open item is assigned to you; read your inbox, then ask your captain")

    def test_a_run_that_changes_and_defaults_nothing_has_no_notes(self):
        self.kick()
        run = self.kick("--fleet", "demo")
        self.assertNotIn("notes", run.doc)

    def test_a_subfolder_is_the_same_agent_and_a_peer_has_its_lane(self):
        (self.dir / "agents" / "+crew" / "worker2" / "deep").mkdir()
        run = self.kick(cwd=self.dir / "agents" / "+crew" / "worker2" / "deep")
        self.assertEqual((run.doc["kickoff"]["agent"], run.doc["kickoff"]["lane"]), ("worker2", "crew"))

    def test_a_caller_outside_every_agent_folder_is_refused_with_the_known_agents(self):
        run = self.kick(cwd=self.dir)
        self.assertEqual(run.error["code"], "caller_unknown")
        self.assertIn("worker1", run.error["candidates"])
        self.assertEqual(run.status, 10)

    def test_a_named_agent_option_does_not_exist(self):
        run = self.kick("--as", "Captain")
        self.assertEqual(run.doc["kickoff"]["agent"], "worker1")

    def test_help_lists_the_switches(self):
        run = self.kick("--help")
        self.assertEqual(run.status, 0)
        self.assertIn("--captain-name", run.out)

    def test_the_tool_runs_as_a_script(self):
        out = io.StringIO()
        with mock.patch.object(sys, "argv", ["kickoff.py", "--help"]), mock.patch.object(sys, "stdout", out):
            with self.assertRaises(SystemExit) as caught:
                runpy.run_path(str(SCRIPTS_TOOL / "kickoff.py"), run_name="__main__")
        self.assertEqual(caught.exception.code, 0)
        self.assertIn("captain", out.getvalue())
        self.assertIn("main", runpy.run_path(str(SCRIPTS_TOOL / "kickoff.py")))


class BoardTests(KickoffCase):
    """The agent's and its lane's items, their order, and a board that cannot be read."""

    def test_the_agents_and_its_lanes_open_items_come_most_urgent_first(self):
        self.write_board(
            task("low", priority="low"), task("crit", priority="critical", repos=["app", "lib"], lands_together=True),
            task("done1", status="done"), task("other", assignee="worker3"), task("free", assignee=None),
            task("stuck", status="blocked", blocked_reason="waits", priority="high", created="2026-12-01"),
            task("odd", priority="urgent"), task("lane", assignee="crew", status="in_review"),
            task("high2", priority="high", created="2026-12-02", subtasks=[task("sub", status="in_progress")]))
        who = self.kick(who="worker1").doc["todos"]
        self.assertEqual([item["id"] for item in who["items"]],
                         ["crit", "stuck", "high2", "odd", "sub", "low"])
        self.assertEqual(who["open"], 6)
        crit = who["items"][0]
        self.assertEqual((crit["repos"], crit["lands_together"]), (["app", "lib"], True))
        self.assertEqual(who["items"][1]["blocked_reason"], "waits")
        self.assertNotIn("lands_together", who["items"][1])
        peer = self.kick(who="+crew/worker2").doc
        self.assertEqual([item["id"] for item in peer["todos"]["items"]], ["lane"])
        self.assertEqual(peer["done"], {"next": "work the highest-priority open item of todos", "task": "lane"})

    def test_a_long_list_is_capped_with_the_rerun_command(self):
        self.write_board(*[task(f"t{number:02}") for number in range(23)])
        run = self.kick()
        todos = run.doc["todos"]
        self.assertEqual((len(todos["items"]), todos["open"]), (20, 23))
        self.assertEqual(todos["truncated"], {"shown": 20, "total": 23, "rerun": ["todos.py", "list"]})
        self.assertEqual(run.doc["summary"]["hidden"], 3)

    def test_a_missing_board_is_an_error_section_and_the_rest_is_printed(self):
        self.board_path.unlink()
        run = self.kick()
        self.assertEqual(run.status, 1)
        self.assertEqual(run.doc["errors"], [{"section": "todos", "code": "file_missing",
                                              "message": run.doc["errors"][0]["message"]}])
        self.assertEqual(run.doc["todos"], {"board": str(self.board_path), "open": 0, "items": []})
        self.assertIn("repos", run.doc)
        self.assertNotIn("error", run.doc)

    def test_each_unreadable_board_is_one_error_with_its_code(self):
        cases = {"old_format": "todos: []\n", "yaml_invalid": "schema: 1\nkind: agent-fleet-todo\ntodos: [\n",
                 "file_invalid": board_text().replace("todos: []", "todos: x"),
                 }
        for code, text in cases.items():
            with self.subTest(code=code):
                self.board_path.write_text(text, encoding="utf-8")
                self.assertEqual(self.kick().doc["errors"][0]["code"], code)
        for text in ("schema: 1\nkind: agent-fleet-todo\ntodos:\n  - plain\n",
                     "schema: 1\nkind: agent-fleet-todo\ntodos:\n  - id: a\n    subtasks: no\n",
                     "schema: 1\nkind: agent-fleet-todo\n- x\n"):
            with self.subTest(text=text):
                self.board_path.write_text(text, encoding="utf-8")
                self.assertIn(self.kick().doc["errors"][0]["code"], ("file_invalid", "yaml_invalid"))

    def test_a_task_with_odd_values_still_lists(self):
        self.write_board(task("a", repos="app"), task("b", assignee="worker1", blocked_reason=""))
        items = self.kick().doc["todos"]["items"]
        self.assertEqual([("repos" in item, "blocked_reason" in item) for item in items], [(False, False)] * 2)


class InboxTests(KickoffCase):
    """Unread briefs, and the one layout repair kickoff makes."""

    def test_unread_briefs_are_listed_and_a_missing_inbox_is_created_with_notes(self):
        self.send(to="worker1", text="please start", more=("--subject", "Brief"))
        run = self.kick()
        inbox_doc = run.doc["inbox"]
        self.assertEqual(inbox_doc["unread"], 1)
        self.assertEqual(inbox_doc["items"][0]["subject"], "Brief")
        self.assertEqual(inbox_doc["items"][0]["from"], "captain@demo")
        self.assertEqual(run.doc["summary"]["text"], "0 open tasks, 1 unread, 0 errors")
        self.assertEqual(run.notes, [{"code": "defaulted", "switch": "fleet", "from": None, "to": "demo"}])
        fresh = self.kick(who="+crew/worker3")
        self.assertEqual([note["code"] for note in fresh.notes], ["defaulted", "created", "created", "created"])
        self.assertTrue((self.dir / "agents" / "+crew" / "worker3" / "_inbox" / ".gitignore").is_file())

    def test_a_long_inbox_is_capped(self):
        for number in range(4):
            self.send(to="worker1", text=f"m{number}", more=("--subject", f"s{number}"))
        with mock.patch.object(kickoff_cli, "LIST_CAP", 3):
            inbox_doc = self.kick().doc["inbox"]
        self.assertEqual((inbox_doc["unread"], len(inbox_doc["items"])), (4, 3))
        self.assertEqual(inbox_doc["truncated"]["rerun"], ["agent_mail.py", "drain"])

    def test_an_inbox_that_cannot_be_used_is_an_error_section(self):
        (self.dir / "agents" / "worker1" / "_inbox").write_text("a file", encoding="utf-8")
        run = self.kick()
        self.assertEqual([item["section"] for item in run.doc["errors"]], ["inbox"])
        self.assertEqual(run.doc["inbox"], {"path": "", "unread": 0, "items": []})


class LivenessTests(KickoffCase):
    """Liveness comes from herdr, and only inside herdr."""

    def test_inside_herdr_the_rows_are_listed_and_the_caller_is_marked(self):
        rows = [{"name": "Worker1", "agent": "claude", "pane_id": "w1:p1", "agent_status": "idle"},
                {"name": "other", "agent": "pi", "pane_id": "w1:p2"}, {}]
        run = self.kick(herdr=FakeHerdr(rows), env={**self.env, "HERDR_ENV": "1"})
        self.assertEqual(run.doc["liveness"]["status"], "ok")
        self.assertEqual(run.doc["liveness"]["agents"], [
            {"name": "Worker1", "tui": "claude", "pane_id": "w1:p1", "status": "idle", "caller": True},
            {"name": "other", "tui": "pi", "pane_id": "w1:p2", "status": "unknown", "caller": False},
            {"name": "", "tui": "", "pane_id": "", "status": "unknown", "caller": False}])

    def test_a_herdr_failure_is_an_error_section(self):
        class Broken:
            """A herdr that fails."""

            def agents(self):
                """Fail as a herdr command does."""
                raise FleetError("herdr_error", "herdr is down")

        run = self.kick(herdr=Broken(), env={**self.env, "HERDR_ENV": "1"})
        self.assertEqual(run.status, 1)
        self.assertEqual(run.doc["liveness"], {"status": "error", "reason": "herdr_error", "agents": []})
        self.assertEqual(run.doc["errors"],
                         [{"section": "liveness", "code": "herdr_error", "message": "herdr is down"}])


class DefaultTests(KickoffCase):
    """The switches and their defaults."""

    def test_the_config_and_fleet_defaults_are_noted_and_the_switches_win(self):
        path = str(self.dir / "agents" / "fleet-config.yaml")
        run = self.kick(env={**self.env, "AGENT_FLEET_CONFIG": path})
        self.assertEqual([(note["switch"], note["to"]) for note in run.notes[:2]],
                         [("config", path), ("fleet", "demo")])
        given = self.kick("--fleet-config", path, "--fleet-name", "demo", env={**self.env, "AGENT_FLEET_CONFIG": "x"})
        self.assertEqual([note["code"] for note in given.notes if note["code"] == "defaulted"], [])
        self.assertEqual(given.doc["kickoff"]["config"], path)

    def test_a_config_without_a_fleet_name_cannot_name_the_caller(self):
        path = self.dir / "agents" / "fleet-config.yaml"
        path.write_text(path.read_text(encoding="utf-8").replace("fleet: demo\n", ""), encoding="utf-8")
        run = self.kick()
        self.assertEqual(run.error["code"], "caller_unknown")

    def test_a_map_without_roles_is_the_old_format(self):
        path = self.dir / "agents" / "fleet-config.yaml"
        path.write_text(path.read_text(encoding="utf-8").replace("    role: builder\n", "").replace(
            "    role: captain\n", ""), encoding="utf-8")
        self.assertEqual(self.kick().error["code"], "old_format")


class PolicyTests(KickoffCase):
    """The captain name and the board path come from the fleet policy, and a bad policy is an error with defaults."""

    def test_the_captain_and_board_of_the_policy_for_this_work_root_win(self):
        self.write_policy({"captains": [{"name": "boss", "work_area": "/elsewhere"},
                                        {"name": "worker1", "work_area": "~/."}],
                           "work": {"todos": "plans/todos.yaml"}, "evergreen": {"min_units": 5}})
        custom = self.dir / "plans" / "todos.yaml"
        custom.parent.mkdir()
        custom.write_text(board_text(task("viaboard")), encoding="utf-8")
        run = self.kick()
        self.assertEqual(run.status, 0, run.out)
        self.assertTrue(run.doc["kickoff"]["captain"])
        self.assertEqual(run.doc["todos"]["board"], str(custom))
        self.assertEqual(run.doc["evergreen"]["pool"]["min_units"], 5)
        self.assertEqual(run.doc["relays"], {"relays": [], "routine_work": [
            "status-report", "read-only-check", "written-plan", "skills-sync"]})
        self.assertNotIn("relays", self.kick(who="Captain").doc)

    def test_a_work_root_no_captain_uses_keeps_the_defaults(self):
        self.write_policy({"captains": [{"name": "worker1", "work_area": "/elsewhere"}], "work": {"todos": "x.yaml"}})
        run = self.kick()
        self.assertEqual((run.status, run.doc["kickoff"]["captain"]), (0, False))
        self.assertEqual(run.doc["todos"]["board"], str(self.board_path))
        self.assertTrue(self.kick(who="Captain").doc["kickoff"]["captain"])

    def test_the_captain_name_switch_wins_over_the_policy(self):
        run = self.kick("--captain-name", "WORKER1")
        self.assertTrue(run.doc["kickoff"]["captain"])
        self.assertEqual(run.doc["evergreen"]["pool"]["min_units"], 3)
        self.assertFalse(self.kick("--captain-name", "WORKER1", who="Captain").doc["kickoff"]["captain"])

    def test_a_missing_policy_is_one_error_and_the_defaults_apply(self):
        (self.dir / "xdg" / "agent-fleet" / "fleets" / "demo" / "policy.yaml").unlink()
        run = self.kick(who="Captain")
        self.assertEqual(run.status, 1)
        self.assertEqual([(item["section"], item["code"]) for item in run.doc["errors"]],
                         [("policy", "config_missing")])
        self.assertTrue(run.doc["kickoff"]["captain"])

    def test_each_unusable_policy_is_one_error_and_the_defaults_apply(self):
        cases = {"yaml_invalid": "x: [\n", "yaml_invalid ": "- a\n"}
        bodies = {"captains: nope\n": "config_invalid", "captains:\n  - work_area: ~/.\n": "config_invalid",
                  "evergreen:\n  min_units: many\n": "config_invalid",
                  "evergreen:\n  min_units: true\n": "config_invalid",
                  "captains:\n  - plain\n": "config_invalid"}
        for code, text in cases.items():
            with self.subTest(text=text):
                self.write_policy(text)
                self.assertEqual(self.kick().doc["errors"][0]["code"], code.strip())
        for text, code in bodies.items():
            with self.subTest(text=text):
                self.write_policy(text)
                self.assertEqual(self.kick().doc["errors"][0]["code"], code)
        self.write_policy("captains: []\n", header="captains: []\n")
        self.assertEqual(self.kick().doc["errors"][0]["code"], "old_format")

    def test_odd_keys_that_kickoff_does_not_read_are_left_alone(self):
        self.write_policy({"captains": [{"name": "Captain", "work_area": str(self.dir)}], "work": "no",
                           "evergreen": "no"})
        run = self.kick(who="Captain")
        self.assertEqual((run.status, run.doc["evergreen"]["pool"]["min_units"]), (0, 3))


class StandaloneTests(KickoffCase):
    """A captain with no seats needs no board, no policy, and no evergreen section."""

    config_text = HEADER + "agents:\n  Captain:\n    purpose: Leads.\n    tui: claude\n    role: captain\n"
    config_text += "agent_types:\n  source: DEFS\n"

    def test_no_board_and_no_policy_are_no_error_and_there_is_no_evergreen(self):
        self.board_path.unlink()
        (self.dir / "xdg" / "agent-fleet" / "fleets" / "demo" / "policy.yaml").unlink()
        run = self.kick(who="Captain")
        self.assertEqual(run.status, 0, run.out)
        self.assertNotIn("evergreen", run.doc)
        self.assertIn("relays", run.doc)
        self.assertEqual(run.doc["todos"]["items"], [])

    def test_a_board_that_exists_is_still_read(self):
        self.write_board(task("mine", assignee="Captain"))
        self.assertEqual(self.kick(who="Captain").doc["todos"]["open"], 1)


class AuditTests(KickoffCase):
    """The captain's raw-herdr audit: unexplained hits and documented exceptions."""

    def setUp(self):
        super().setUp()
        self.write_policy({"captains": [{"name": "Captain", "work_area": str(self.dir)}]})

    def record(self, **records):
        """Store send exception records in the monitor state file of the fleet."""
        path = self.dir / ".local" / "state" / "fleet-monitor" / "demo" / "state.yaml"

        def change(body):
            for key, fields in records.items():
                body["send_exceptions"][key] = {"target": "t", "wrapper_error": "broken", "result": "delivered",
                                                "at": "2026-12-27T10:00:00-05:00", **fields}

        monitor_state.update(path, "event_log", change, "2026-12-27T10:00:00-05:00")

    def audit(self):
        """Return the audit block of the captain's kickoff."""
        return self.kick(who="Captain").doc["evergreen"]["audit"]

    def test_a_clean_fleet_passes(self):
        audit = self.audit()
        self.assertEqual((audit["status"], audit["unexplained"], audit["documented_exceptions"]), ("pass", [], []))
        self.assertFalse(audit["scanned"]["limit_reached"])

    def test_each_hit_is_classified_by_its_marker_and_record(self):
        self.record(ok={}, open_={"result": "unknown"}, bare={"wrapper_error": ""})
        home = self.dir / "agents" / "worker1"
        lines = ["herdr agent prompt w1 hello", "herdr  pane run x # fleet-send-exception: ok",
                 "send-text y # fleet-send-exception: gone", "send-text z # fleet-send-exception: open_",
                 "send-text w # fleet-send-exception: bare", "uses herdr_send.py only", "fleet-send-exception: ok"]
        (home / "notes.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
        audit = self.audit()
        self.assertEqual(audit["status"], "flagged")
        self.assertEqual(audit["documented_exceptions"],
                         [{"at": "agents/worker1/notes.md:2", "id": "ok", "reason": "documented"}])
        self.assertEqual(audit["unexplained"], [
            {"at": "agents/worker1/notes.md:1", "reason": "no_marker"},
            {"at": "agents/worker1/notes.md:3", "id": "gone", "reason": "no_record"},
            {"at": "agents/worker1/notes.md:4", "id": "open_", "reason": "result_not_final"},
            {"at": "agents/worker1/notes.md:5", "id": "bare", "reason": "incomplete_record"}])

    def test_inboxes_links_hidden_folders_big_and_binary_files_are_not_read(self):
        home = self.dir / "agents" / "worker1"
        (home / "_inbox" / "read").mkdir(parents=True)
        (home / "_inbox" / "m.md").write_text("send-text\n", encoding="utf-8")
        (home / ".cache").mkdir()
        (home / ".cache" / "x.md").write_text("send-text\n", encoding="utf-8")
        (home / "link.md").symlink_to(self.board_path)
        (home / "binary").write_bytes(b"\xff\xfe")
        (home / "big.md").write_text("send-text\n" + "x" * 20, encoding="utf-8")
        with mock.patch.object(kickoff_audit, "MAX_BYTES", 10):
            audit = self.audit()
        self.assertEqual((audit["status"], audit["scanned"]), ("pass", {"files": 2, "limit_reached": False}))

    def test_the_file_bound_stops_the_search(self):
        for name in ("a", "b", "c"):
            (self.dir / "agents" / "worker1" / f"{name}.md").write_text("send-text\n", encoding="utf-8")
        with mock.patch.object(kickoff_audit, "MAX_FILES", 2):
            audit = self.audit()
        self.assertEqual((len(audit["unexplained"]), audit["scanned"]), (2, {"files": 2, "limit_reached": True}))

    def test_a_state_file_that_cannot_be_read_is_an_error_and_every_marker_is_unexplained(self):
        path = self.dir / ".local" / "state" / "fleet-monitor" / "demo" / "state.yaml"
        path.parent.mkdir(parents=True)
        path.write_text("not a state file\n", encoding="utf-8")
        (self.dir / "agents" / "worker1" / "n.md").write_text("send-text # fleet-send-exception: a\n", encoding="utf-8")
        run = self.kick(who="Captain")
        self.assertEqual(run.status, 1)
        self.assertEqual(run.doc["errors"][0]["section"], "evergreen")
        self.assertEqual(run.doc["evergreen"]["audit"]["unexplained"][0]["reason"], "no_record")

    def test_the_pool_counts_open_unassigned_pool_tasks(self):
        self.write_board(task("p1", assignee=None, tags=["pool"]), task("p2", assignee=None, tags=["pool", "x"]),
                         task("p3", assignee="worker1", tags=["pool"]), task("p4", assignee=None, tags="pool"),
                         task("p5", assignee=None, tags=["pool"], status="done"))
        pool = self.kick(who="Captain").doc["evergreen"]["pool"]
        self.assertEqual((pool["open_unassigned"], pool["tag"]), (2, "pool"))
        self.assertIn("backend limits", " ".join(self.kick(who="Captain").doc["evergreen"]["wake_discipline"]))

    def test_a_failing_audit_call_is_an_evergreen_error(self):
        with mock.patch.object(kickoff_audit, "run", side_effect=FleetError("file_unreadable", "no")):
            run = self.kick(who="Captain")
        self.assertEqual(run.doc["evergreen"], {"pool": {}, "wake_discipline": [], "audit": {}})
        self.assertEqual(run.doc["errors"][0]["section"], "evergreen")


class RepoTests(KickoffCase):
    """Per-repository git state, collisions, and counts."""

    def test_declared_checkouts_are_summarized_with_collisions(self):
        repos = self.dir / "repos"
        app = git_support.init(repos / "app")
        git_support.git(app, "branch", "side")
        git_support.git(app, "worktree", "add", "-q", str(self.dir / "app_wt"), "-b", "wt")
        (app / "dirty.txt").write_text("x", encoding="utf-8")
        git_support.init(repos / "lib")
        (repos / "plain").mkdir()
        (repos / "file").write_text("not a folder", encoding="utf-8")
        self.write_board(task("a", status="in_progress", repos=["app"], claim={"by": {"name": "worker1"}}),
                         task("b", assignee="worker3", status="in_progress", repos=["app", "lib"]),
                         task("c", assignee="worker2", status="in_progress", repos=["other"]))
        section = self.kick().doc["repos"]
        self.assertEqual(section["layout"], "declared")
        by_name = {item["name"]: item for item in section["items"]}
        self.assertEqual(list(by_name), ["app", "lib", "plain"])
        app_item = by_name["app"]
        self.assertEqual((app_item["state"], app_item["branch"], app_item["changed"], app_item["branches"],
                          app_item["worktrees"]), ("dirty", "main", 1, 3, 1))
        self.assertEqual(app_item["collisions"], [{"task": "a", "assignee": "worker1"},
                                                  {"task": "b", "assignee": "worker3"}])
        self.assertEqual(by_name["lib"]["collisions"], [])
        self.assertEqual(by_name["lib"]["state"], "clean")
        self.assertEqual((by_name["plain"]["state"], by_name["plain"]["collisions"]), ("not_git", []))

    def test_no_repos_folder_is_an_empty_list(self):
        self.assertEqual(self.kick().doc["repos"], {"layout": "declared", "items": []})

    def test_a_repository_git_cannot_read_is_an_error_and_the_rest_is_listed(self):
        broken = self.dir / "repos" / "broken"
        broken.mkdir(parents=True)
        (broken / ".git").write_text("gitdir: /nowhere\n", encoding="utf-8")
        git_support.init(self.dir / "repos" / "ok")
        run = self.kick()
        states = {item["name"]: item["state"] for item in run.doc["repos"]["items"]}
        self.assertEqual(states, {"broken": "unreadable", "ok": "clean"})
        self.assertEqual(run.doc["errors"][0]["code"], "git_failed")


class MetaRepoTests(KickoffCase):
    """A meta fleet: the meta checkout and its children are the repositories, and the instruction files are listed."""

    def setUp(self):
        super().setUp()
        git_support.make_meta(self.dir / "repos" / "meta")
        path = self.dir / "agents" / "fleet-config.yaml"
        path.write_text(path.read_text(encoding="utf-8") + "meta:\n  path: repos/meta\n  gates:\n    app: just ci\n",
                        encoding="utf-8")

    def test_the_meta_checkout_and_each_child_are_listed(self):
        (self.dir / "repos" / "meta" / "lib").rename(self.dir / "repos" / "meta" / "lib_gone")
        (self.dir / "repos" / "meta" / "lib").mkdir()
        section = self.kick().doc["repos"]
        self.assertEqual(section["layout"], "meta")
        self.assertEqual([(item["name"], item["type"], item["state"]) for item in section["items"]],
                         [("meta", "meta", "dirty"), ("app", "child", "clean"), ("lib", "child", "uninitialized")])

    def test_a_task_names_its_children_and_the_files_come_in_order(self):
        home = self.dir / "home"
        for folder in (".claude", ".agents", ".codex"):
            (home / folder).mkdir(parents=True)
        for path in (home / ".claude" / "AGENTS.md", home / ".agents" / "AGENTS.md", home / ".codex" / "AGENTS.md",
                     self.dir / "AGENTS.md",
                     self.dir / "meta.md", self.dir / "repos" / "meta" / "AGENTS.override.md",
                     self.dir / "repos" / "meta" / "app" / "AGENTS.md", self.dir / "repos" / "meta" / "lib" / "meta.md",
                     self.dir / "agents" / "AGENTS.md", self.dir / "agents" / "+crew" / "AGENTS.md",
                     self.dir / "agents" / "+crew" / "worker2" / "AGENTS.md"):
            path.write_text("rules\n", encoding="utf-8")
        self.write_board(task("a", assignee="worker2", repos=["app", "meta", "missing"]))
        env = {**self.env, "HOME": str(home)}
        shown = self.kick(who="+crew/worker2", env=env).doc["kickoff"]["instructions"]
        self.assertEqual([(item["level"], item["path"].replace(str(self.dir), "")) for item in shown], [
            ("user", "/home/.agents/AGENTS.md"), ("user", "/home/.claude/AGENTS.md"),
            ("user", "/home/.codex/AGENTS.md"), ("root", "/meta.md"),
            ("root", "/AGENTS.md"), ("meta", "/repos/meta/AGENTS.override.md"), ("child", "/repos/meta/app/AGENTS.md"),
            ("shared", "/agents/AGENTS.md"), ("lane", "/agents/+crew/AGENTS.md"),
            ("agent", "/agents/+crew/worker2/AGENTS.md")])

    def test_the_gates_of_the_children_are_rules_and_a_meta_root_that_is_the_work_root_is_listed_once(self):
        self.assertEqual(self.kick().doc["rules"]["child_gates"], {"app": "just ci"})
        path = self.dir / "agents" / "fleet-config.yaml"
        path.write_text(path.read_text(encoding="utf-8").replace("path: repos/meta", "path: .").replace(
            "  gates:\n    app: just ci\n", ""), encoding="utf-8")
        (self.dir / "AGENTS.md").write_text("x", encoding="utf-8")
        run = self.kick()
        self.assertNotIn("child_gates", run.doc["rules"])
        self.assertEqual([item["level"] for item in run.doc["kickoff"]["instructions"]], ["root"])

    def test_two_children_with_one_name_are_an_error_in_the_sections_that_read_them(self):
        git_support.git(self.dir / "repos" / "meta", "config", "--file", ".gitmodules", "submodule.twin.path", "x/app")
        run = self.kick()
        self.assertEqual([(item["section"], item["code"]) for item in run.doc["errors"]],
                         [("kickoff", "config_invalid"), ("repos", "config_invalid")])


class RulesTests(KickoffCase):
    """The standing rules and the decision log pointer."""

    def test_every_rule_is_a_list_of_text_and_the_send_rules_point_to_the_fleet_rules(self):
        rules = self.kick().doc["rules"]
        self.assertEqual(list(rules), ["submitted_messages", "todo_hygiene", "reporting", "pane_send_gate",
                                       "persistence", "commit_style", "gates", "task_start_ritual", "fleet_rules"])
        for name, steps in rules.items():
            if name != "fleet_rules":
                self.assertTrue(steps and all(isinstance(step, str) for step in steps), name)
        self.assertEqual(rules["fleet_rules"]["safe_sends"], "Safe-Send Integration")
        self.assertTrue(rules["fleet_rules"]["file"].endswith("skills/agent-fleet/SKILL.md"))
        self.assertEqual(kickoff_rules.captain_discipline()[0].split()[0], "Run")

    def test_a_missing_decision_log_is_pointed_to_with_the_command_that_creates_it(self):
        (self.dir / "agents" / "_data" / "decisions.yaml").unlink()
        run = self.kick()
        log = run.doc["decision_log"]
        self.assertEqual(log["missing"], str(self.dir / "agents" / "_data" / "decisions.yaml"))
        self.assertEqual(log["fix"]["command"][-1], "init")
        self.assertEqual(list(run.doc)[-4:], ["decision_log", "done", "notes", "summary"])

    def test_a_long_document_is_saved_and_announced_with_its_summary(self):
        self.write_board(*[task(f"t{number:03}") for number in range(60)])
        with mock.patch.object(kickoff_cli, "LIST_CAP", 100), mock.patch("tempfile.gettempdir",
                                                                         return_value=str(self.dir)):
            run = self.kick()
        self.assertEqual(run.status, 0)
        self.assertEqual(run.doc["summary"]["open_tasks"], 60)
        saved = run.doc["output"]["saved_to"]
        self.assertIn("t059", (self.dir / saved.split(str(self.dir) + "/", 1)[1]).read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
