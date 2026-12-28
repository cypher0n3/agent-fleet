"""Tests of the command line of `fleet_backends.py`.

Cite R-FLEET-142, R-FLEET-143, R-FLEET-144, R-FLEET-145, R-FLEET-176, R-OUT-001, R-STATE-036, and
docs/specs/backend-capacity.md#backend-registry-tool.
"""

import io
import runpy
import sys
from unittest import mock

from agent_fleet_lib import yaml_subset

from .backend_support import POLICY, REGISTRY, BackendCase, read_yaml, seat
from .support import SCRIPTS_TOOL, Run, load

backend_cli = load("backend_cli")
state_paths = load("state_paths")
CONFIG = """schema: 1
kind: agent-fleet-config
fleet: alpha
agents:
  Captain:
    purpose: Leads.
    tui: claude
    backend: example-cloud
  worker1:
    purpose: Builds.
    tui: claude
    backend: gpu-a
  worker3:
    purpose: Builds.
    tui: grok
"""


class CliCase(BackendCase):
    """A host with the fleet `alpha`, whose quartermaster is Bond, and a way to run the tool."""

    def setUp(self):
        super().setUp()
        self.policy()
        (self.dir / "agents").mkdir()
        (self.dir / "agents" / "fleet-config.yaml").write_text(CONFIG, encoding="utf-8")
        self.env["AGENT_WORK_ROOT"] = str(self.dir)
        self.live = [seat("Captain", "pc"), seat("worker1", status="working"), seat("Bond", "pb")]
        self.audited = []
        self.ready = {"alpha": 2}

    def run_tool(self, *argv, env=None, live="self", fetch=None):
        """Run the tool with fakes for herdr, the load pages, the boards, and the event log."""
        seams = backend_cli.Seams(
            live=lambda: self.live if live == "self" else live, fetch=fetch or (lambda url, timeout: ""),
            ready=lambda fleet, current: self.ready.get(fleet, "unknown"),
            audit=lambda fleet, actor: lambda event, data: self.audited.append((fleet, actor, event, data)))
        process = backend_cli.Process(self.env if env is None else env, self.dir, self.clock, io.StringIO(),
                                      lambda pane: None, seams=seams)
        out, err = io.StringIO(), io.StringIO()
        status = backend_cli.main(list(argv), out, err, process)
        return Run(status, out.getvalue(), err.getvalue())

    def ok(self, *argv, **kwargs):
        """Run a command that must succeed."""
        run = self.run_tool(*argv, **kwargs)
        self.assertEqual(run.status, 0, run.out)
        return run

    def fails(self, *argv, code, status, **kwargs):
        """Run a command that must fail with an error code and an exit status."""
        run = self.run_tool(*argv, **kwargs)
        self.assertEqual((run.error["code"], run.status), (code, status), run.out)
        return run

    def entry(self, name):
        """Return one stored entry."""
        return self.registry().get(name)

    def as_bond(self):
        """Return an environment whose caller is the quartermaster's pane."""
        return {**self.env, "HERDR_PANE_ID": "pb"}


class Reading(CliCase):
    """`list` and `show`."""

    def test_list_prints_every_entry_with_limits_and_notes(self):
        items = self.ok("list").doc["items"]
        self.assertEqual([item["name"] for item in items], ["gpu-a", "example-cloud", "spare-cloud"])
        self.assertEqual(items[1]["notes"], "Best for long reviews.")
        self.assertEqual(items[0]["lane_limits"][0]["holder"], "alpha")

    def test_list_filters_by_type(self):
        self.assertEqual([item["name"] for item in self.ok("list", "--type", "local").doc["items"]], ["gpu-a"])

    def test_show_prints_one_entry_and_refuses_an_unknown_name_with_the_known_ones(self):
        self.assertEqual(self.ok("show", "example-cloud").doc["entry"]["lanes"], 6)
        run = self.fails("show", "nope", code="record_not_found", status=2)
        self.assertEqual(run.error["candidates"], ["gpu-a", "example-cloud", "spare-cloud"])

    def test_a_run_outside_any_fleet_config_still_reads(self):
        self.assertEqual(len(self.ok("usage", "--config", str(self.dir / "none.yaml")).doc["backends"]), 3)

    def test_a_missing_registry_is_registry_unreadable(self):
        self.registry_path.unlink()
        self.fails("list", code="registry_unreadable", status=16)

    def test_fleets_that_read_differing_files_are_each_read_and_tagged(self):
        other = self.folder / "other.yaml"
        other.write_text(REGISTRY.split("  - name: example-cloud", maxsplit=1)[0], encoding="utf-8")
        self.policy("beta", "backends:\n  registry: other.yaml\n")
        doc = self.ok("list").doc
        self.assertEqual([(item["name"], item["registry"].rsplit("/", 1)[1]) for item in doc["items"]],
                         [("gpu-a", "backends.yaml"), ("example-cloud", "backends.yaml"),
                          ("spare-cloud", "backends.yaml"), ("gpu-a", "other.yaml")])
        self.assertEqual(self.ok("show", "gpu-a").doc["entry"]["registry"].rsplit("/", 1)[1], "backends.yaml")

    def test_an_invalid_fleet_policy_is_a_warning_on_a_read_and_the_values_stay_readable(self):
        self.policy("beta", "gates: 3\n")
        doc = self.ok("list").doc
        self.assertEqual((doc["warnings"][0]["code"], doc["warnings"][0]["fleet"]), ("policy_unreadable", "beta"))
        self.assertNotIn("registry", doc["items"][0])

    def test_with_a_registry_switch_the_shape_is_plain(self):
        other = self.dir / "elsewhere.yaml"
        other.write_text(REGISTRY, encoding="utf-8")
        self.policy("beta", "backends:\n  registry: other.yaml\n")
        doc = self.ok("list", "--registry", str(other)).doc
        self.assertNotIn("registry", doc["items"][0])
        self.assertNotIn("warnings", doc)

    def test_a_fleet_switch_reads_that_fleets_file_and_an_invalid_policy_with_it_is_refused(self):
        self.policy("beta", "gates: 3\n")
        self.assertEqual(len(self.ok("list", "--fleet", "alpha").doc["items"]), 3)
        self.fails("list", "--fleet", "beta", code="policy_invalid", status=16)


class Changing(CliCase):
    """The operator, outside herdr, changes the registry."""

    def test_add_creates_an_entry_and_logs_an_event_without_the_endpoint(self):
        run = self.ok("add", "new-one", "--type", "local", "--lanes", "2", "--endpoint", "http://secret.example:9",
                      "--model", "m1", "--model", "m2", "--notes", "Fast.", "--ruling", "quartermaster:3")
        self.assertEqual(run.doc["result"]["outcome"], "created")
        self.assertEqual(self.entry("new-one")["models"], ["m1", "m2"])
        self.assertEqual(self.entry("new-one")["set_by"], "operator@alpha")
        self.assertEqual(self.audited, [("alpha", "operator@alpha", "backend_add",
                                         {"backend": "new-one", "type": "local", "ruling": "quartermaster:3"})])
        self.assertNotIn("secret", run.out)

    def test_add_to_a_missing_file_creates_it_and_a_cloud_entry_takes_tuis(self):
        self.registry_path.unlink()
        self.ok("add", "plan-a", "--type", "cloud", "--lanes", "3", "--tui", "claude", "--tui", "codex")
        self.assertEqual(self.entry("plan-a")["tuis"], ["claude", "codex"])

    def test_add_refuses_a_name_that_exists_and_names_set_and_a_local_entry_without_its_keys(self):
        self.fails("add", "gpu-a", "--type", "cloud", "--lanes", "1", code="field_conflict", status=10)
        self.fails("add", "bare", "--type", "local", "--lanes", "1", code="validation_failed", status=10)
        self.assertEqual(len(self.registry().entries), 3)

    def test_set_changes_scalars_lists_load_and_status(self):
        self.ok("set", "gpu-a", "lanes", "5")
        self.ok("set", "gpu-a", "notes", "Warm.")
        self.ok("set", "gpu-a", "models", "--model", "m9")
        self.ok("set", "gpu-a", "load", "--type", "ollama_ps", "--path", "/api/ps")
        self.ok("set", "example-cloud", "tuis", "--tui", "codex")
        self.ok("set", "gpu-a", "status", "reserved", "--reserved-for", "beta")
        self.ok("set", "spare-cloud", "status", "away", "--away-until", "2d")
        stored = self.entry("gpu-a")
        self.assertEqual((stored["lanes"], stored["notes"], stored["models"], stored["load"]["type"]),
                         (5, "Warm.", ["m9"], "ollama_ps"))
        self.assertEqual((stored["status"], stored["reserved_for"]), ("reserved", "beta"))
        self.assertEqual(self.entry("spare-cloud")["away_until"], "2026-12-29T10:00:00-05:00")
        self.assertEqual(self.entry("example-cloud")["tuis"], ["codex"])

    def test_set_refuses_what_it_cannot_apply(self):
        self.fails("set", "gpu-a", "lanes", code="usage", status=2)
        self.fails("set", "gpu-a", "load", "--type", "prometheus", code="usage", status=2)
        self.fails("set", "gpu-a", "models", code="usage", status=2)
        self.fails("set", "gpu-a", "color", "red", code="usage", status=2)
        self.fails("set", "gpu-a", "status", "away", "--away-until", "soon", code="usage", status=2)
        self.fails("set", "nope", "lanes", "2", code="record_not_found", status=2)

    def test_unset_clears_notes_and_load(self):
        self.ok("unset", "example-cloud", "notes")
        self.ok("unset", "gpu-a", "load")
        self.assertNotIn("notes", self.entry("example-cloud"))
        self.fails("unset", "gpu-a", "lanes", code="usage", status=2)

    def test_limit_set_remove_and_move(self):
        self.ok("limit", "gpu-a", "beta", "1", "--ruling", "q:1")
        self.ok("limit", "example-cloud", "--move", "1", "--from", "alpha", "--to", "beta", "--ruling", "q:2")
        self.ok("limit", "gpu-a", "beta", "--remove")
        limits = {item["holder"]: item["lanes"] for item in self.entry("example-cloud")["lane_limits"]}
        self.assertEqual(limits, {"alpha": 1, "beta": 3})
        self.assertEqual([item[2] for item in self.audited],
                         ["backend_limit_set", "backend_limit_move", "backend_limit_move", "backend_limit_remove"])

    def test_limit_needs_its_arguments(self):
        self.fails("limit", "gpu-a", "beta", "1", code="usage", status=2)
        self.fails("limit", "gpu-a", "--ruling", "q:1", code="usage", status=2)
        self.fails("limit", "gpu-a", "beta", "--ruling", "q:1", code="usage", status=2)
        self.fails("limit", "gpu-a", "--move", "1", "--to", "beta", "--ruling", "q:1", code="usage", status=2)
        self.fails("limit", "gpu-a", "--move", "1", "--from", "alpha", "--ruling", "q:1", code="usage", status=2)
        self.fails("limit", "gpu-a", "--remove", code="usage", status=2)

    def test_remove_refuses_while_an_agent_names_it_and_then_removes(self):
        run = self.fails("remove", "gpu-a", code="field_conflict", status=10)
        self.assertEqual(run.error["agents"], ["alpha/worker1"])
        self.ok("remove", "spare-cloud", "--ruling", "q:4")
        self.assertEqual(self.registry().names(), ["gpu-a", "example-cloud"])

    def test_remove_cannot_show_a_backend_unused_when_a_fleets_agents_are_unreadable(self):
        self.policy("beta")
        self.fails("remove", "spare-cloud", code="config_invalid", status=16)

    def test_an_invalid_change_leaves_the_file_as_it_was(self):
        before = self.registry_path.read_text(encoding="utf-8")
        self.fails("set", "gpu-a", "tuis", "--tui", "claude", code="validation_failed", status=10)
        self.assertEqual(self.registry_path.read_text(encoding="utf-8"), before)
        self.assertEqual(self.audited, [])

    def test_a_dry_description_of_comments_stays_in_the_file(self):
        self.ok("set", "gpu-a", "lanes", "5")
        self.assertIn("# the local backend", self.registry_path.read_text(encoding="utf-8"))

    def test_with_no_fleet_to_log_for_the_change_goes_through_with_a_warning(self):
        self.policy("alpha", "schema: 1\nkind: agent-fleet-policy\n")
        doc = self.ok("set", "gpu-a", "lanes", "5").doc
        self.assertEqual(doc["warnings"][0]["code"], "event_not_logged")
        self.assertEqual(self.audited, [])

    def test_a_set_with_nothing_to_change_is_unchanged_and_has_no_warning(self):
        self.policy("alpha", "schema: 1\nkind: agent-fleet-policy\n")
        doc = self.ok("set", "gpu-a", "status", "available").doc
        self.assertEqual(doc["result"]["outcome"], "unchanged")
        self.assertNotIn("warnings", doc)

    def test_the_default_audit_writes_the_event_to_the_fleets_log(self):
        seams = backend_cli.Seams(live=lambda: self.live)
        process = backend_cli.Process(self.env, self.dir, self.clock, io.StringIO(), lambda pane: None, seams=seams)
        status = backend_cli.main(["set", "gpu-a", "lanes", "5"], io.StringIO(), io.StringIO(), process)
        self.assertEqual(status, 0)
        log = read_yaml(state_paths.event_log_file(self.env, "alpha"))
        self.assertEqual((log["events"][-1]["event"], log["events"][-1]["subject"]), ("backend_set", "gpu-a"))


class Guard(CliCase):
    """Who may change the registry."""

    def test_a_pane_caller_that_is_not_the_role_holder_is_refused_and_the_holder_is_named(self):
        run = self.fails("set", "gpu-a", "lanes", "5", env={**self.env, "HERDR_PANE_ID": "pc"},
                         code="registry_change_refused", status=10)
        self.assertIn("(Bond)", run.error["message"])

    def test_with_no_role_holder_the_operator_is_named(self):
        self.policy("alpha", "schema: 1\nkind: agent-fleet-policy\n")
        run = self.fails("set", "gpu-a", "notes", "x", env=self.as_bond(), code="registry_change_refused", status=10)
        self.assertIn("the operator", run.error["message"])

    def test_herdr_that_cannot_be_read_refuses_a_pane_caller(self):
        self.fails("set", "gpu-a", "notes", "x", env=self.as_bond(), live=None, code="registry_change_refused",
                   status=10)

    def test_the_role_holder_changes_notes_status_and_limits_on_its_own_call(self):
        self.ok("set", "gpu-a", "notes", "x", env=self.as_bond())
        self.ok("set", "gpu-a", "status", "reserved", "--reserved-for", "beta", env=self.as_bond())
        self.ok("limit", "gpu-a", "beta", "1", "--ruling", "q:1", env=self.as_bond())
        self.assertEqual(self.entry("gpu-a")["set_by"], "bond@alpha")
        self.assertEqual(self.audited[0][1], "bond@alpha")

    def test_add_remove_and_lanes_need_a_ruling_from_the_role_holder(self):
        self.fails("set", "gpu-a", "lanes", "5", env=self.as_bond(), code="usage", status=2)
        self.fails("add", "x", "--type", "cloud", "--lanes", "1", env=self.as_bond(), code="usage", status=2)
        self.fails("remove", "spare-cloud", env=self.as_bond(), code="usage", status=2)
        self.ok("set", "gpu-a", "lanes", "5", "--ruling", "q:5", env=self.as_bond())
        self.ok("remove", "spare-cloud", "--ruling", "q:6", env=self.as_bond())
        self.assertEqual(self.audited[-1][3], {"backend": "spare-cloud", "type": "cloud", "ruling": "q:6"})

    def test_the_quartermaster_role_does_not_set_suspect(self):
        self.fails("set", "gpu-a", "status", "suspect", env=self.as_bond(), code="status_not_allowed", status=10)
        self.ok("set", "gpu-a", "status", "suspect")
        self.assertEqual(self.entry("gpu-a")["status"], "suspect")


class Resolving(CliCase):
    """Which file a change goes to."""

    def test_differing_paths_refuse_a_change_and_list_each_fleet(self):
        self.policy("beta", "backends:\n  registry: other.yaml\n")
        run = self.fails("set", "gpu-a", "lanes", "5", code="registry_ambiguous", status=10)
        self.assertEqual([item["fleet"] for item in run.error["fleets"]], ["alpha", "beta"])

    def test_an_invalid_policy_refuses_a_change_and_names_the_fleet(self):
        self.policy("beta", "gates: 3\n")
        run = self.fails("set", "gpu-a", "lanes", "5", code="policy_invalid", status=16)
        self.assertEqual(run.error["subject"], "beta")

    def test_a_fleet_or_a_registry_switch_picks_the_file(self):
        self.policy("beta", "backends:\n  registry: other.yaml\n")
        other = self.folder / "other.yaml"
        other.write_text(REGISTRY, encoding="utf-8")
        self.ok("set", "gpu-a", "lanes", "5", "--fleet", "beta")
        self.ok("set", "gpu-a", "lanes", "6", "--registry", str(other))
        self.assertEqual(self.entry("gpu-a")["lanes"], 4)
        self.assertEqual(backend_cli.backend_registry.Registry.read(other).get("gpu-a")["lanes"], 6)

    def test_with_no_fleet_configured_the_host_default_is_used(self):
        (self.folder / "fleets" / "alpha" / "policy.yaml").unlink()
        self.ok("set", "gpu-a", "lanes", "5")
        self.assertEqual(self.entry("gpu-a")["lanes"], 5)


class Validating(CliCase):
    """`validate`."""

    def test_a_clean_registry_exits_zero(self):
        self.assertEqual(self.ok("validate").doc["problems"], [])

    def test_problems_exit_one_with_no_error_record(self):
        self.policy("beta", "backends:\n  registry: other.yaml\n")
        (self.folder / "other.yaml").write_text("nonsense: [\n", encoding="utf-8")
        self.policy("gamma", "gates: 3\n")
        run = self.run_tool("validate")
        self.assertEqual(run.status, 1)
        problems = run.doc["problems"]
        self.assertNotIn("error", run.doc)
        self.assertTrue(any("differing" in item["problem"] for item in problems))
        self.assertTrue(any(item.get("fleet") == "gamma" for item in problems))
        self.assertTrue(any("cannot be read" in item["problem"] for item in problems))

    def test_an_agent_that_names_no_registry_entry_is_a_problem(self):
        ghost = CONFIG.replace("backend: gpu-a", "backend: ghost")
        (self.dir / "agents" / "fleet-config.yaml").write_text(ghost, encoding="utf-8")
        run = self.run_tool("validate")
        self.assertEqual(run.status, 1)
        self.assertEqual(run.doc["problems"][0]["backend"], "ghost")


class Usage(CliCase):
    """`usage`."""

    def test_the_capacity_view_covers_every_fleet(self):
        doc = self.ok("usage", fetch=lambda url, timeout: "requests_processing 1\n").doc
        local = doc["backends"][0]
        self.assertEqual((local["name"], local["working"], local["load"]), ("gpu-a", 1, {"in_flight": 1}))
        self.assertEqual(local["fleets"][0]["ready_tasks"], 2)
        self.assertNotIn("unattributed", doc)

    def test_a_fleet_switch_filters_the_fleet_list(self):
        self.policy("beta")
        doc = self.ok("usage", "--fleet", "alpha").doc
        self.assertEqual([item["fleet"] for item in doc["backends"][0]["fleets"]], ["alpha"])

    def test_unreadable_herdr_is_unknown_and_never_zero(self):
        doc = self.ok("usage", live=None).doc
        self.assertEqual(doc["backends"][0]["working"], "unknown")

    def test_a_failing_load_read_leaves_the_load_unknown(self):
        def fail(url, timeout):
            raise OSError("down")

        self.assertEqual(self.ok("usage", fetch=fail).doc["backends"][0]["load"], {"in_flight": "unknown"})

    def test_fleets_that_read_differing_files_are_tagged_and_every_fleet_is_covered(self):
        self.policy("beta", "backends:\n  registry: other.yaml\n")
        head = REGISTRY.split("  - name: example-cloud", maxsplit=1)[0]
        (self.folder / "other.yaml").write_text(head, encoding="utf-8")
        doc = self.ok("usage").doc
        self.assertEqual([(item["name"], item["registry"].rsplit("/", 1)[1]) for item in doc["backends"]],
                         [("gpu-a", "backends.yaml"), ("example-cloud", "backends.yaml"),
                          ("spare-cloud", "backends.yaml"), ("gpu-a", "other.yaml")])
        self.assertEqual([item["fleet"] for item in doc["backends"][3]["fleets"]], ["beta"])

    def test_unassigned_agents_are_summed_across_files(self):
        self.live = [seat("worker3", tui="pi")]
        self.registry_path.write_text(REGISTRY.replace("tuis: [grok]", "tuis: [other]"), encoding="utf-8")
        self.assertEqual(self.ok("usage").doc["unassigned"]["agents"], 1)

    def test_a_default_board_reader_reports_unknown_without_a_board(self):
        seams = backend_cli.Seams(live=lambda: self.live)
        process = backend_cli.Process(self.env, self.dir, self.clock, io.StringIO(), lambda pane: None, seams=seams)
        out = io.StringIO()
        with mock.patch.object(backend_cli.backend_load, "read", return_value=backend_cli.backend_load.Load()):
            self.assertEqual(backend_cli.main(["usage"], out, io.StringIO(), process), 0)
        self.assertEqual(yaml_subset.loads(out.getvalue())["backends"][0]["fleets"][0]["ready_tasks"], "unknown")

    def test_it_changes_nothing(self):
        before = self.registry_path.read_text(encoding="utf-8")
        self.ok("usage")
        self.assertEqual(self.registry_path.read_text(encoding="utf-8"), before)
        self.assertFalse((self.dir / "state" / "quartermaster").exists())


class Script(CliCase):
    """The tool runs as a script."""

    def test_the_tool_runs_as_a_script(self):
        out = io.StringIO()
        with mock.patch.object(sys, "argv", ["fleet_backends.py", "--help"]), mock.patch.object(sys, "stdout", out):
            with self.assertRaises(SystemExit) as caught:
                runpy.run_path(str(SCRIPTS_TOOL / "fleet_backends.py"), run_name="__main__")
        self.assertEqual(caught.exception.code, 0)
        self.assertIn("usage", out.getvalue())
        self.assertIn("main", runpy.run_path(str(SCRIPTS_TOOL / "fleet_backends.py")))

    def test_policy_text_is_a_valid_fixture(self):
        self.assertEqual(yaml_subset.loads(POLICY)["quartermaster"]["name"], "Bond")
