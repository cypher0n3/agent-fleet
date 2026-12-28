"""Tests of `fleet_monitor_policy.py`: `set`, `show`, and the `watch` writer of the hang watch list.

Cites R-FLEET-020, R-FMT-024, R-STATE-038, docs/specs/agent-fleet.md#fleet-monitor-daemon and
docs/specs/file-formats-agent-fleet.md#hang-watch-file.
"""

import shutil
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from agent_fleet_lib import fleet_config, schema_lite, yaml_subset

from .support import FleetCase, load

policy_cli, hang_watch_file, policy_edit, backups = (load(name) for name in (
    "policy_cli", "hang_watch_file", "policy_edit", "backups"))

POLICY = {"schema": 1, "kind": "agent-fleet-policy", "tick_seconds": 30, "backups": {"keep": 2},
          "captains": [{"name": "captain", "work_area": "agents"}]}


class PolicyCase(FleetCase):
    """A fleet with a policy file."""

    def setUp(self):
        super().setUp()
        self.folder = fleet_config.config_folder(self.env) / "fleets" / "demo"
        self.folder.mkdir(parents=True)
        self.policy = self.folder / "policy.yaml"
        self.policy.write_text(yaml_subset.dumps(POLICY), encoding="utf-8")

    def tool(self, *argv, **kwargs):
        """Run the policy tool."""
        return self.call(*argv, tool=policy_cli, **kwargs)

    def stored(self):
        """Return the policy as stored."""
        return yaml_subset.loads(self.policy.read_text(encoding="utf-8"))

    def backups_of(self, file):
        """Return the backup file names of a file."""
        return sorted(item.name for item in self.folder.glob(f"{file}.bak-*"))


class SetTests(PolicyCase):
    """`set` and `show`."""

    def test_pairs_are_set_in_one_write_with_typed_values_and_a_backup(self):
        run = self.tool("set", "tick_seconds", "45", "prompting.cooldown_seconds", "600", "flag", "true", "name",
                        "two words", "list", "[a, b]", "text", "a: b")
        self.assertEqual(run.status, 0, run.out)
        stored = self.stored()
        self.assertEqual((stored["tick_seconds"], stored["prompting"], stored["flag"], stored["name"], stored["list"],
                          stored["text"]), (45, {"cooldown_seconds": 600}, True, "two words", ["a", "b"], "a: b"))
        self.assertEqual([item["field"] for item in run.doc["result"]["changes"]],
                         ["tick_seconds", "prompting.cooldown_seconds", "flag", "name", "list", "text"])
        self.assertEqual(run.doc["result"]["changes"][0]["old"], 30)
        self.assertEqual(len(self.backups_of("policy.yaml")), 1)

    def test_a_list_item_is_set_by_index_and_the_next_free_index_adds_one(self):
        self.assertEqual(self.tool("set", "captains.0.name", "boss", "captains.1.work_area", "w").status, 0)
        self.assertEqual(self.stored()["captains"], [{"name": "boss", "work_area": "agents"}, {"work_area": "w"}])

    def test_nothing_is_written_when_one_pair_is_refused(self):
        for argv, code in ((("tick_seconds", "1", "tick_seconds.x", "2"), "invalid_input"),
                           (("captains.7.name", "x"), "invalid_input"), (("captains.x.name", "x"), "invalid_input"),
                           (("budget.grants.g", "1"), "invalid_input")):
            run = self.tool("set", *argv)
            self.assertEqual((run.status, run.error["code"]), (1, code), argv)
        self.assertEqual(self.stored()["tick_seconds"], 30)
        self.assertEqual(self.backups_of("policy.yaml"), [])

    def test_usage_errors_and_a_missing_policy(self):
        self.assertEqual(self.tool("set", "tick_seconds").status, 2)
        self.assertEqual(self.tool("set").status, 2)
        self.policy.unlink()
        run = self.tool("set", "tick_seconds", "1")
        self.assertEqual(run.error["code"], "file_missing")

    def test_a_dry_run_checks_and_writes_nothing(self):
        run = self.tool("set", "tick_seconds", "1", "--dry-run")
        self.assertEqual((run.status, run.doc["result"]["outcome"]), (0, "unchanged"))
        self.assertEqual(self.stored()["tick_seconds"], 30)

    def test_a_value_may_come_from_a_file_for_one_key(self):
        text = self.dir / "prompt.txt"
        text.write_text("line one\nline two\n", encoding="utf-8")
        self.assertEqual(self.tool("set", "prompt", "--file", str(text)).status, 0)
        self.assertEqual(self.stored()["prompt"], "line one\nline two\n")
        self.assertEqual(self.tool("set", "a", "b", "--file", str(text)).status, 2)

    def test_only_the_last_backups_keep_are_kept(self):
        for number in range(4):
            self.tick(seconds=1)
            self.assertEqual(self.tool("set", "tick_seconds", str(number)).status, 0)
        self.assertEqual(len(self.backups_of("policy.yaml")), 2)

    def test_show_prints_the_policy_or_one_key(self):
        self.assertEqual(self.tool("show", "--fleet", "demo").doc["policy"]["tick_seconds"], 30)
        self.assertEqual(self.tool("show", "captains.0.name", "--fleet", "demo").doc,
                         {"key": "captains.0.name", "value": "captain"})
        self.assertEqual(self.tool("show", "nope", "--fleet", "demo").error["code"], "invalid_input")
        self.assertEqual(self.tool("show", "captains.9", "--fleet", "demo").error["code"], "invalid_input")

    def test_the_fleet_comes_from_the_switch_and_a_defaulted_note(self):
        run = self.tool("show", "--fleet", "demo")
        self.assertEqual(run.status, 0)
        self.assertEqual(self.tool("show").notes[0]["code"], "defaulted")


class WatchTests(PolicyCase):
    """`watch`."""

    def watch(self, *argv):
        """Run `watch ARGV`."""
        return self.tool("watch", *argv)

    def stored_watch(self):
        """Return the hang watch list as stored."""
        return yaml_subset.loads((self.folder / "hang_watch.yaml").read_text(encoding="utf-8"))

    def test_a_name_and_a_pane_are_added_and_the_file_has_its_header(self):
        self.assertEqual(self.watch("add", "captain", "Worker1").status, 0)
        self.assertEqual(self.watch("add", "Captain", "pane:w1:p4").doc["result"]["outcome"], "updated")
        stored = self.stored_watch()
        self.assertEqual((stored["schema"], stored["kind"]), (1, "agent-fleet-hang-watch"))
        self.assertEqual(stored["captains"], {"captain": [{"name": "worker1"}, {"pane": "w1:p4"}]})

    def test_a_repeat_changes_nothing_and_a_removal_backs_the_file_up(self):
        self.watch("add", "captain", "w1")
        again = self.watch("add", "captain", "W1")
        self.assertEqual(again.doc["result"]["outcome"], "unchanged")
        self.assertEqual(self.backups_of("hang_watch.yaml"), [])
        self.tick(seconds=1)
        self.watch("add", "captain", "w2")
        self.assertEqual(len(self.backups_of("hang_watch.yaml")), 1)
        self.assertEqual(self.watch("remove", "captain", "w1").doc["result"]["outcome"], "updated")
        self.assertEqual(self.watch("remove", "captain", "w1").doc["result"]["outcome"], "unchanged")
        self.assertEqual(self.stored_watch()["captains"], {"captain": [{"name": "w2"}]})

    def test_the_last_record_of_a_captain_removes_the_captain_and_the_keep_bound_holds(self):
        for number in range(5):
            self.tick(seconds=1)
            self.watch("add", "captain", f"w{number}")
        for number in range(5):
            self.tick(seconds=1)
            self.watch("remove", "captain", f"w{number}")
        self.assertEqual(self.stored_watch()["captains"], {})
        self.assertEqual(len(self.backups_of("hang_watch.yaml")), 2)

    def test_show_lists_all_or_one_captain_and_an_absent_file_is_empty(self):
        self.assertEqual(self.watch("show").doc["captains"], {})
        self.watch("add", "captain", "w1")
        self.watch("add", "other", "w2")
        self.assertEqual(set(self.watch("show").doc["captains"]), {"captain", "other"})
        self.assertEqual(list(self.watch("show", "CAPTAIN").doc["captains"]), ["captain"])

    def test_bad_calls_are_usage_errors(self):
        self.assertEqual(self.watch("frob", "captain", "w1").status, 2)
        self.assertEqual(self.watch("add", "captain").status, 2)
        self.assertEqual(self.watch("add").status, 2)


class HelperTests(unittest.TestCase):
    """The small pure parts."""

    def test_a_target_is_a_lowercase_name_or_a_pane(self):
        self.assertEqual(hang_watch_file.record("W1"), {"name": "w1"})
        self.assertEqual(hang_watch_file.record("pane:w1:p4"), {"pane": "w1:p4"})

    def test_the_hang_watch_schema_wants_exactly_one_of_name_and_pane(self):
        cases = (({"name": "a"}, True), ({"pane": "p"}, True), ({"name": "a", "pane": "p"}, False), ({}, False))
        for item, ok in cases:
            document = {"schema": 1, "kind": "agent-fleet-hang-watch", "captains": {"c": [item]}}
            self.assertEqual(not schema_lite.iter_errors(document, hang_watch_file.SCHEMA.root), ok, item)

    def test_two_backups_in_the_same_second_get_two_names(self):
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder)
        file = folder / "f.yaml"
        file.write_text("x", encoding="utf-8")
        moment = datetime(2026, 12, 27, 10, 0, 0, tzinfo=timezone.utc)
        names = {backups.make(file, "t", moment, 5).name for _ in range(3)}
        self.assertEqual(len(names), 3)

    def test_a_backup_of_a_missing_file_is_none(self):
        self.assertIsNone(backups.make(Path("/nonexistent/x"), "t", None, 3))

    def test_values_are_scalars_or_text(self):
        self.assertEqual([policy_edit.value_of(text) for text in ("3", "x y", "")], [3, "x y", None])


if __name__ == "__main__":
    unittest.main()
