"""Tests of the checks of the `agents` map and of `fleet_agents.py entry`.

Cites R-FLEET-020, R-FLEET-126 to R-FLEET-129, R-FLEET-138, R-PEER-008, R-PEER-009, R-ROLE-004, R-ROLE-009, BR-02.
"""

import io
import runpy
import sys
import unittest
from unittest import mock

from agent_fleet_lib import fleet_config, yaml_subset
from agent_fleet_lib.errors import FleetError

from .support import HEADER, SCRIPTS_TOOL, FleetCase, entries, load

state_paths = load("state_paths")


def rules(found):
    """Return the rules of a list of problems."""
    return sorted(item["rule"] for item in found)


class ProblemTests(FleetCase):
    """What `entries.problems` reports."""

    @property
    def types(self):
        """The agent definitions folder of the scratch root, as configuration keys."""
        return {"agent_types": {"source": str(self.defs)}}

    config_text = HEADER + """agents:
  Captain: {purpose: Leads., tui: claude, role: captain}
  a: {purpose: Builds., tui: claude, lane: crew, captain: Captain, role: builder}
  b: {purpose: Builds., tui: claude, lane: crew, captain: Other, role: reviewer}
  zed: {purpose: x, tui: nope}
  crew2: {purpose: x, tui: codex, model: m, lane: crew2}
"""

    def test_each_problem_is_named_with_its_agent_and_rule(self):
        self.assertEqual(rules(entries.problems(self.config)), sorted([
            "unknown_tui", "unknown_captain", "lane_is_agent", "setting_unsupported", "lane_captains",
            "role"]))

    def test_a_clean_map_has_no_problems(self):
        clean = fleet_config.FleetConfig(self.dir, None, "demo", {**self.types, "agents": {
            "ada": {"purpose": "p", "tui": "claude", "model": "m", "role": "builder"}}})
        self.assertEqual(entries.problems(clean), [])

    def test_a_bad_relay_and_a_bad_routine_item_are_problems(self):
        agent = {"purpose": "p", "tui": "claude", "role": "builder"}
        body = {**self.types, "agents": {"ada": agent}, "relays": ["bad"],
                "routine_work": ["other"]}
        found = entries.problems(fleet_config.FleetConfig(self.dir, None, "demo", body))
        self.assertEqual(rules(found), ["relays", "routine_work"])

    def test_folders_are_compared_with_the_entries(self):
        entry = {"purpose": "p", "tui": "claude", "role": "builder"}
        body = {**self.types, "agents": {"ada": {**entry, "lane": "crew"}, "bob": entry,
                                         "cy": {**entry, "lane": "crew"}}}
        config = fleet_config.FleetConfig(self.dir, None, "demo", body)
        agents = self.dir / "agents"
        (agents / "ada").mkdir()
        (agents / "+crew" / "bob").mkdir(parents=True)
        (agents / "+crew" / "cy").mkdir()
        (agents / "ghost").mkdir()
        (agents / "+crew" / "spirit").mkdir()
        (agents / "_data").mkdir()
        (agents / "+crew" / "note.txt").write_text("x", encoding="utf-8")
        found = entries.problems(config)
        self.assertEqual(rules(found), ["lane_folder", "lane_folder", "unlisted_folder", "unlisted_folder"])

    def test_a_missing_agent_root_has_no_folder_problems(self):
        config = fleet_config.FleetConfig(self.dir / "missing", None, "demo", self.types)
        self.assertEqual(entries.problems(config), [])


class EntryCommandTests(FleetCase):
    """The `entry` command."""

    def stored(self):
        """Return the stored configuration body."""
        return yaml_subset.loads((self.dir / "agents" / "fleet-config.yaml").read_text(encoding="utf-8"))

    def test_list_and_show(self):
        listing = self.ok_entry("list")
        self.assertEqual([item["name"] for item in listing.doc["items"]], ["Captain", "worker1", "worker2", "worker3"])
        self.assertEqual(listing.doc["items"][0]["role"], "captain")
        self.assertEqual(self.ok_entry("show", "WORKER1").doc["entry"]["tui"], "claude")
        self.assertEqual(self.entry("show", "ghost").error["code"], "agent_not_found")

    def test_list_is_capped_at_twenty_and_all_lists_every_entry(self):
        path = self.dir / "agents" / "fleet-config.yaml"
        extra = "".join(f"  extra{number:02d}: {{purpose: p, tui: claude}}\n" for number in range(20))
        text = path.read_text(encoding="utf-8").replace("agent_types:", extra + "agent_types:")
        path.write_text(text, encoding="utf-8")
        capped = self.ok_entry("list").doc
        self.assertEqual((len(capped["items"]), capped["left_out"]), (20, 4))
        self.assertEqual(capped["summary"]["counts"], {"agents": 24})
        self.assertIn("--all", capped["remedies"][0]["command"])
        full = self.ok_entry("list", "--all").doc
        self.assertEqual((len(full["items"]), "left_out" in full), (24, False))

    def test_a_map_with_no_role_key_is_refused_as_old_format_with_the_migrate_remedy(self):
        path = self.dir / "agents" / "fleet-config.yaml"
        path.write_text("".join(line for line in path.read_text(encoding="utf-8").splitlines(keepends=True)
                                if "role:" not in line), encoding="utf-8")
        run = self.entry("list")
        self.assertEqual((run.status, run.error["code"]), (11, "old_format"))
        self.assertEqual(run.error["remedies"][0]["command"], ["agent-fleet-migrate"])

    def ok_entry(self, *argv, **kwargs):
        """Run an entry command that must succeed."""
        run = self.entry(*argv, **kwargs)
        self.assertEqual(run.status, 0, run.out)
        return run

    def test_add_writes_the_entry_keeps_comments_and_creates_the_agent_paths(self):
        path = self.dir / "agents" / "fleet-config.yaml"
        path.write_text(path.read_text(encoding="utf-8").replace("agents:\n", "agents:\n  # the team\n"),
                        encoding="utf-8")
        run = self.ok_entry("add", "Ada", "--purpose", "Builds things.", "--tui", "claude", "--model", "m",
                            "--captain", "captain", "--arg=--x", "--arg", "-y", "--backend", "b1")
        self.assertEqual(run.doc["result"]["outcome"], "created")
        self.assertEqual({item["field"] for item in run.doc["result"]["changes"]},
                         {"purpose", "tui", "model", "captain", "args", "backend"})
        self.assertIn("# the team", path.read_text(encoding="utf-8"))
        entry = self.stored()["agents"]["Ada"]
        self.assertEqual((entry["args"], entry["backend"]), (["--x", "-y"], "b1"))
        self.assertTrue((self.dir / "agents" / "ada" / "_inbox" / "read").is_dir())
        self.assertEqual([item["code"] for item in run.notes], ["created"] * 5)
        events = yaml_subset.loads(state_paths.event_log_file(self.env, "demo").read_text(encoding="utf-8"))["events"]
        self.assertEqual({item["data"]["key"] for item in events},
                         {"purpose", "tui", "model", "captain", "args", "backend"})
        self.assertEqual({(item["event"], item["subject"], item["actor"]) for item in events},
                         {("agent_entry_change", "ada@demo", None)})
        self.assertEqual(next(item["data"] for item in events if item["data"]["key"] == "model"),
                         {"agent": "ada@demo", "key": "model", "old": None, "new": "m"})

    def test_a_list_valued_field_with_several_values_stays_a_list(self):
        self.ok_entry("add", "Ada", "--purpose", "p", "--tui", "claude", "--backend", "b1", "--backend", "b2",
                      "--specializations", "go", "--specializations", "launchd")
        entry = self.stored()["agents"]["Ada"]
        self.assertEqual((entry["backend"], entry["specializations"]), (["b1", "b2"], ["go", "launchd"]))
        self.ok_entry("add", "Bea", "--purpose", "p", "--tui", "claude", "--specializations", "go")
        self.assertEqual(self.stored()["agents"]["Bea"]["specializations"], "go")

    def test_a_purpose_over_300_characters_is_refused_by_the_schema(self):
        run = self.entry("add", "Ada", "--purpose", "x" * 301, "--tui", "claude")
        self.assertNotEqual(run.status, 0)
        self.assertNotIn("Ada", self.stored()["agents"])

    def test_add_is_refused_for_a_duplicate_a_missing_field_or_a_bad_map(self):
        self.assertEqual(self.entry("add", "WORKER1", "--purpose", "p", "--tui", "claude").error["code"],
                         "config_conflict")
        self.assertEqual(self.entry("add", "Ada", "--tui", "claude").status, 2)
        bad = self.entry("add", "Ada", "--purpose", "p", "--tui", "nope")
        self.assertEqual((bad.status, bad.error["code"]), (10, "validation_failed"))
        self.assertEqual(bad.error["problems"][0]["rule"], "unknown_tui")
        self.assertNotIn("Ada", self.stored()["agents"])
        self.assertEqual(self.entry("add", "operator", "--purpose", "p", "--tui", "claude").error["code"],
                         "reserved_name")
        self.assertEqual(self.entry("add").status, 2)

    def test_set_unset_and_remove(self):
        run = self.ok_entry("set", "worker1", "model", "opus")
        self.assertEqual(run.doc["result"]["changes"], [{"field": "model", "old": None, "new": "opus"}])
        self.ok_entry("set", "WORKER1", "args", "--arg=--flag")
        self.assertEqual(self.stored()["agents"]["worker1"]["args"], ["--flag"])
        gone = self.ok_entry("unset", "worker1", "args")
        self.assertEqual(gone.doc["result"]["changes"], [{"field": "args", "old": ["--flag"], "new": None}])
        self.ok_entry("unset", "worker1", "model")
        removed = self.ok_entry("remove", "worker3")
        self.assertEqual(removed.doc["result"]["outcome"], "removed")
        self.assertNotIn("worker3", self.stored()["agents"])

    def test_set_refusals(self):
        for argv in (("set", "worker1", "args", "x"), ("set", "worker1", "args"), ("set", "worker1", "model", "m",
                                                                                   "--arg", "x"),
                     ("set", "worker1", "color", "red"), ("unset", "worker1", "purpose"), ("set",),
                     ("fly", "worker1"), ()):
            with self.subTest(argv=argv):
                self.assertEqual(self.entry(*argv).status, 2)
        self.assertEqual(self.entry("remove", "ghost").error["code"], "agent_not_found")
        self.ok_entry("set", "worker1", "tui", "codex")
        self.assertEqual(self.entry("set", "worker1", "effort", "high").error["code"], "validation_failed")

    def test_a_dry_run_checks_and_changes_nothing(self):
        before = (self.dir / "agents" / "fleet-config.yaml").read_text(encoding="utf-8")
        run = self.ok_entry("add", "Ada", "--purpose", "p", "--tui", "claude", "--dry-run")
        self.assertEqual(run.doc["result"]["outcome"], "unchanged")
        self.assertEqual((self.dir / "agents" / "fleet-config.yaml").read_text(encoding="utf-8"), before)
        self.assertFalse((self.dir / "agents" / "ada").exists())
        self.assertEqual(self.entry("add", "Ada", "--purpose", "p", "--tui", "nope", "--dry-run").status, 10)

    def test_validate_reports_problems_with_exit_one_and_no_error_record(self):
        ok = self.ok_entry("validate")
        self.assertEqual(ok.doc["problems"], [])
        self.assertEqual({item["code"] for item in ok.notes}, {"would_create"})
        path = self.dir / "agents" / "fleet-config.yaml"
        path.write_text(path.read_text(encoding="utf-8").replace("tui: claude", "tui: nope", 1), encoding="utf-8")
        run = self.entry("validate")
        self.assertEqual(run.status, 1)
        self.assertEqual(run.doc["problems"][0]["rule"], "unknown_tui")
        self.assertNotIn("error", run.doc)
        self.assertNotIn("exit", run.doc)

    def test_without_a_selected_file_a_change_is_an_error_but_a_list_works(self):
        (self.dir / "agents" / "fleet-config.yaml").unlink()
        self.assertEqual(self.ok_entry("list").doc["items"], [])
        run = self.entry("add", "Ada", "--purpose", "p", "--tui", "claude")
        self.assertEqual((run.status, run.error["code"]), (10, "config_missing"))

    def test_the_multi_fleet_file_changes_only_the_selected_fleet(self):
        agents = self.dir / "agents"
        text = (agents / "fleet-config.yaml").read_text(encoding="utf-8").split("\n", 2)[2]
        indented = "".join("    " + line + "\n" for line in text.splitlines() if not line.startswith("fleet:"))
        (agents / "fleet-config.yaml").unlink()
        (agents / "fleets.yaml").write_text("schema: 1\nkind: agent-fleet-config\nfleets:\n  demo:\n"
                                            + indented + "  other:\n    agents:\n      zed: {purpose: z, tui: pi}\n",
                                            encoding="utf-8")
        self.ok_entry("add", "Ada", "--purpose", "p", "--tui", "claude", "--fleet", "demo")
        stored = yaml_subset.loads((agents / "fleets.yaml").read_text(encoding="utf-8"))["fleets"]
        self.assertIn("Ada", stored["demo"]["agents"])
        self.assertEqual(list(stored["other"]["agents"]), ["zed"])
        self.ok_entry("remove", "Ada", "--fleet", "demo", "--dry-run")

    def test_the_tool_runs_as_a_script(self):
        out = io.StringIO()
        with mock.patch.object(sys, "argv", ["fleet_agents.py", "--help"]), mock.patch.object(sys, "stdout", out):
            with self.assertRaises(SystemExit) as caught:
                runpy.run_path(str(SCRIPTS_TOOL / "fleet_agents.py"), run_name="__main__")
        self.assertEqual(caught.exception.code, 0)
        self.assertIn("entry", out.getvalue())
        self.assertIn("main", runpy.run_path(str(SCRIPTS_TOOL / "fleet_agents.py")))


class DeliverFailureTests(FleetCase):
    """A change that fails its check raises a validation error."""

    def test_the_error_carries_the_problems(self):
        config = fleet_config.FleetConfig(self.dir, None, "demo", {})
        with self.assertRaises(FleetError) as caught:
            entries.apply(config, {"agents": {}}, "add", "ada", {"purpose": "p", "tui": "nope"}, None)
        self.assertEqual(caught.exception.details["problems"][0]["rule"], "unknown_tui")


if __name__ == "__main__":
    unittest.main()
