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

policy_cli, hang_watch_file, policy_edit, backups, cli_run, notional_gate_live = (load(name) for name in (
    "policy_cli", "hang_watch_file", "policy_edit", "backups", "cli_run", "notional_gate_live"))

KEYS = ("header", "verify_pointer", "evidence_pointer", "backend_pointer", "review_pointer", "duties_pointer",
        "no_idle_violation")
POLICY = {"schema": 1, "kind": "agent-fleet-policy", "tick_seconds": 30,
          "captains": [{"name": "captain", "work_area": "agents", "inbox": "i"}], "backups": {"keep": 2}}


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
        run = self.tool("set", "tick_seconds", "45", "prompting.cooldown_seconds", "600", "notify.hung_excerpt", "true",
                        "work.todos", "two words", "work.statuses", "[a, b]", "prompt.header", "a: b")
        self.assertEqual(run.status, 0, run.out)
        stored = self.stored()
        self.assertEqual((stored["tick_seconds"], stored["prompting"], stored["notify"]["hung_excerpt"],
                          stored["work"]["todos"], stored["work"]["statuses"], stored["prompt"]["header"]),
                         (45, {"cooldown_seconds": 600}, True, "two words", ["a", "b"], "a: b"))
        self.assertEqual([item["field"] for item in run.doc["result"]["changes"]],
                         ["tick_seconds", "prompting.cooldown_seconds", "notify.hung_excerpt", "work.todos",
                          "work.statuses", "prompt.header"])
        self.assertEqual(run.doc["result"]["changes"][0]["old"], 30)
        self.assertEqual(len(self.backups_of("policy.yaml")), 1)

    def test_a_list_item_is_set_by_index_and_the_next_free_index_adds_one(self):
        self.assertEqual(self.tool("set", "captains.0.name", "boss", "captains.1.name", "x",
                                   "captains.1.work_area", "w").status, 0)
        self.assertEqual(self.stored()["captains"],
                         [{"name": "boss", "work_area": "agents", "inbox": "i"}, {"name": "x", "work_area": "w"}])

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
        self.assertEqual(self.tool("set", "prompt.header", "--file", str(text)).status, 0)
        self.assertEqual(self.stored()["prompt"]["header"], "line one\nline two\n")
        self.assertEqual(self.tool("set", "a", "b", "--file", str(text)).status, 2)

    def test_only_the_last_backups_keep_are_kept(self):
        for number in range(4):
            self.tick(seconds=1)
            self.assertEqual(self.tool("set", "tick_seconds", str(number + 10)).status, 0)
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


class UnsetTests(PolicyCase):
    """`unset` and `get`."""

    def test_keys_are_removed_in_one_write_and_a_missing_key_is_an_ignored_note(self):
        run = self.tool("unset", "captains.0.inbox", "stall.seconds")
        self.assertEqual(run.status, 0, run.out)
        self.assertEqual(run.doc["result"]["outcome"], "updated")
        self.assertEqual([item["field"] for item in run.doc["result"]["changes"]], ["captains.0.inbox"])
        self.assertNotIn("inbox", self.stored()["captains"][0])
        self.assertIn("ignored", [item["code"] for item in run.doc["notes"]])
        self.assertEqual(len(self.backups_of("policy.yaml")), 1)

    def test_a_list_item_goes_by_index_and_a_dry_run_or_a_miss_writes_nothing(self):
        self.tool("set", "work.statuses", "[a, b]")
        self.assertEqual(self.tool("unset", "work.statuses.0").status, 0)
        self.assertEqual(self.stored()["work"]["statuses"], ["b"])
        before = self.policy.read_text(encoding="utf-8")
        self.assertEqual(self.tool("unset", "tick_seconds", "--dry-run").doc["result"]["outcome"], "unchanged")
        self.assertEqual(self.tool("unset", "work.statuses.5").doc["result"]["outcome"], "unchanged")
        self.assertEqual(self.policy.read_text(encoding="utf-8"), before)

    def test_a_grant_key_and_a_call_without_keys_are_refused(self):
        run = self.tool("unset", "budget.grants.x")
        self.assertEqual((run.error["code"], run.error["remedies"][0]["label"]), ("invalid_input", "remove the grant"))
        self.assertNotEqual(self.tool("unset").status, 0)

    def test_an_unknown_key_and_a_required_key_are_refused_and_an_old_key_is_repaired(self):
        for key in ("nothing.here", "stall.seconds.x", "captains.x"):
            self.assertEqual(self.tool("unset", key).error["code"], "invalid_input", key)
        self.assertEqual(self.tool("unset", "prompt.header").doc["result"]["outcome"], "unchanged")
        self.assertEqual(self.tool("unset", "captains").error["code"], "validation_failed")
        run = self.tool("set", "work.assignee_kinds", "[agent]")
        self.assertEqual(self.stored()["work"], {"assignee_types": ["agent"]})
        self.assertIn("key_synonym", [item.get("step") for item in run.doc["notes"]])
        self.assertEqual(self.tool("set", "budget.anything.deep", "1").error["code"], "validation_failed")
        self.assertEqual(self.tool("set", "budget.over_pace_percent", "7").status, 0)
        self.assertEqual(self.tool("set", "budget.over_pace_percent", "-1").error["code"], "validation_failed")
        self.assertEqual(self.tool("set", "budget.pools", "[{name: Bad Name, meter: {command: [m]}}]").status, 10)
        self.assertEqual(self.tool("set", "backends.timeout_seconds", "0").error["code"], "validation_failed")
        self.assertEqual(self.tool("set", "prompt.x", "1").error["code"], "validation_failed")
        self.assertEqual(self.tool("set", "tick_seconds", "0").error["code"], "validation_failed")
        self.assertEqual(self.tool("unset", "work.assignee_kinds").status, 0)

    def test_get_prints_one_key_and_wants_one(self):
        self.assertEqual(self.tool("get", "tick_seconds").doc["value"], 30)
        self.assertNotEqual(self.tool("get").status, 0)


class PromptAndGuardTests(PolicyCase):
    """`prompt`, the typed keys, and the operator-only budget keys."""

    def test_prompt_lists_every_key_with_its_source_and_one_key_by_name(self):
        self.tool("set", "prompt.header", "hello")
        listed = self.tool("prompt").doc["prompts"]
        self.assertEqual([(item["key"], item["source"]) for item in listed],
                         [("prompt.header", "override"), *[(f"prompt.{name}", "default") for name in KEYS[1:]]])
        self.assertEqual(listed[0]["text"], "hello")
        self.assertEqual(self.tool("prompt", "no_idle_violation").doc["prompts"][0]["source"], "default")
        run = self.tool("prompt", "prompt.nope")
        self.assertEqual((run.error["code"], run.error["valid"]),
                         ("invalid_input", [f"prompt.{name}" for name in KEYS]))

    def test_a_default_is_the_built_in_text_the_daemon_uses_and_an_override_replaces_it(self):
        texts = {item["key"]: item["text"] for item in self.tool("prompt").doc["prompts"]}
        self.assertEqual(texts["prompt.verify_pointer"], load("wake_text").POINTER)
        self.assertEqual(texts["prompt.no_idle_violation"], load("noidle").REMINDER)
        plain = {texts[f"prompt.{name}"] for name in KEYS if name not in ("verify_pointer", "no_idle_violation")}
        self.assertEqual(plain, {""})
        self.tool("set", "prompt.verify_pointer", "see the card")
        run = self.tool("prompt", "verify_pointer")
        self.assertEqual((run.doc["prompts"][0]["text"], run.doc["prompts"][0]["source"]), ("see the card", "override"))

    def test_types_and_required_keys_of_the_seats_and_duties_are_checked(self):
        duty = {"name": "d", "result_file": "f", "max_age_minutes": 5}
        for argv in (("notify.desktop", "maybe"), ("notify.urgency", "high"), ("notify.hung_excerpt", "2"),
                     ("quartermaster", "{name: q}"), ("quartermaster.hygiene.branch_cap", "0"),
                     ("schedule.duties.0", yaml_subset.dumps(duty).replace("\n", ", ").join("{}"))):
            self.assertEqual(self.tool("set", *argv).error["code"], "validation_failed", argv)
        for argv in (("notify.desktop", "on"), ("quartermaster", "{name: q, operator_inbox: o, urgent_push: 'x -y'}"),
                     ("schedule.duties.0", "{name: d, result_file: f, max_age_minutes: 5, at: [\"09:00\"]}")):
            self.assertEqual(self.tool("set", *argv).status, 0, argv)

    def test_operator_only_budget_keys_are_refused_inside_a_pane_only(self):
        pane = {"env": {**self.env, "HERDR_PANE_ID": "p1"}}
        for call in (("set", "budget.small_adjustment_max_percent", "5"), ("set", "budget.pools.0.name", "x"),
                     ("unset", "budget"), ("unset", "budget.pools")):
            self.assertEqual(self.tool(*call, **pane).error["code"], "caller_not_allowed", call)
        self.assertEqual(self.tool("set", "budget.over_pace_percent", "5", **pane).status, 0)
        self.assertEqual(self.tool("set", "budget.small_adjustment_max_percent", "5").status, 0)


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


class CheckTests(PolicyCase):
    """`check`: the captain names against the agents map."""

    def outside(self):
        """Return a work area of its own, outside this work root."""
        folder = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, folder)
        return folder

    def policy_with(self, **body):
        """Replace the policy with POLICY plus these keys."""
        merged = {**POLICY, **body}
        merged["backups"] = merged.pop("backups")
        self.policy.write_text(yaml_subset.dumps(merged), encoding="utf-8")

    def test_a_name_with_an_entry_passes_in_any_case_and_a_missing_one_is_a_problem_with_the_fix(self):
        self.policy_with(captains=[{"name": "CAPTAIN", "work_area": str(self.dir)},
                                   {"name": "captain2", "work_area": str(self.dir)}])
        run = self.tool("check", "--fleet", "demo")
        self.assertEqual(run.status, 1)
        problem = run.doc["problems"][0]
        self.assertEqual((problem["subject"], problem["code"]), ("captains.1.name", "name_unmapped"))
        self.assertIn("seeded placeholder", problem["message"])
        self.assertEqual(problem["remedies"][0]["command"][-3:], ["set", "captains.1.name", "<seat>"])
        self.policy_with(captains=[{"name": "captain", "work_area": str(self.dir)}])
        self.assertEqual(self.tool("check", "--fleet", "demo").status, 0)

    def test_no_map_means_a_warning_for_a_placeholder_and_a_pass_for_another_name(self):
        other = self.outside()
        self.policy_with(captains=[{"name": name, "work_area": str(other)} for name in ("captain", "boss")])
        run = self.tool("check", "--fleet", "demo")
        self.assertEqual(run.status, 0)
        self.assertEqual([item["code"] for item in run.doc["warnings"]], ["config_unreadable", "config_unreadable"])

    def test_an_empty_map_warns_for_a_placeholder_only(self):
        empty = self.outside()
        (empty / "agents").mkdir()
        (empty / "agents" / "fleet-config.yaml").write_text(
            "schema: 1\nkind: agent-fleet-config\nfleet: demo\nagents: {}\n", encoding="utf-8")
        self.policy_with(captains=[{"name": name, "work_area": str(empty)} for name in ("captain", "boss")])
        run = self.tool("check", "--fleet", "demo")
        self.assertEqual([item["code"] for item in run.doc["warnings"]], ["placeholder_name"])
        self.assertEqual(run.status, 0)

    def test_an_acting_admiral_is_compared_and_no_captain_is_a_note(self):
        seat = {"inbox": "i", "operator_inbox": "o", "urgent_push": "p"}
        acting = {"name": "nobody", **seat, "work_area": str(self.dir), "workspace_id": "w1",
                  "worker_workspace_id": "w2"}
        self.policy_with(captains=[], admiral=acting)
        self.assertEqual(self.tool("check", "--fleet", "demo").doc["problems"][0]["subject"], "admiral.name")
        self.policy_with(captains=[], admiral={"name": "boss", **seat})
        run = self.tool("check", "--fleet", "demo")
        self.assertEqual((run.status, run.doc["notes"][0]["code"]), (0, "no_captains"))


class GateTests(PolicyCase):
    """`notional-gate`: the answer of the wired gate, and exit 15 on a denial."""

    asked = ()

    def gate(self, answer, *argv):
        """Run notional-gate with a gate that answers `answer` and records what it was asked."""
        self.asked = []

        def ask(_environ, fleet, seat):
            self.asked.append((fleet, seat))
            return answer

        return self.call("notional-gate", *argv, tool=policy_cli, notional_gate=ask)

    def test_an_allowed_seat_exits_zero_and_a_denied_one_exits_fifteen(self):
        run = self.gate({"allowed": True, "reason": "ok"}, "w9", "--tui", "claude", "--model", "m",
                        "--budget-pool", "p", "--reasoning-effort", "high", "--fleet", "demo")
        self.assertEqual((run.status, run.doc["allowed"]), (0, True))
        seat = {"seat": "w9", "tui": "claude", "model": "m", "effort": "high", "pool": "p"}
        self.assertEqual(self.asked, [("demo", seat)])
        run = self.gate({"allowed": False, "reason": "no"}, "w9", "--fleet", "demo")
        self.assertEqual((run.status, run.doc["reason"]), (15, "no"))

    def test_a_word_that_is_not_one_word_and_a_missing_seat_are_usage_errors(self):
        self.assertEqual(self.gate({}, "w9", "--tui", "two words", "--fleet", "demo").status, 2)
        self.assertEqual(self.gate({}, "--fleet", "demo").status, 2)

    def test_the_default_gate_is_the_one_built_from_the_fleets_files(self):
        self.assertIs(cli_run.Tools().notional_gate, notional_gate_live.answer)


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
