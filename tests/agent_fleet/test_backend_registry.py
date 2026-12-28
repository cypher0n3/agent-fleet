"""Tests of the backend registry and the policy keys capacity reads.

Cite docs/specs/backend-capacity.md#backend-registry, R-FLEET-140, R-FLEET-141, R-FLEET-052, and the status keys of
docs/specs/file-formats-agent-fleet.md#backend-registry.
"""

from datetime import timedelta

from agent_fleet_lib import time_forms
from agent_fleet_lib.errors import FleetError

from .budget_support import START
from .backend_support import (POLICY, REGISTRY, BackendCase, backend_policy, backend_registry, read_yaml)


def broken(*changes):
    """Return the example registry with each (old, new) text replacement applied."""
    text = REGISTRY
    for old, new in changes:
        assert old in text, old
        text = text.replace(old, new)
    return text


class RegistryRules(BackendCase):
    """The schema and the rules a schema cannot hold."""

    def problems_of(self, text):
        """Write the text as the registry and return its problems."""
        self.registry_path.write_text(text, encoding="utf-8")
        return backend_registry.problems(read_yaml(self.registry_path))

    def test_the_example_is_valid(self):
        self.assertEqual(self.problems_of(REGISTRY), [])
        self.assertEqual(self.registry().names(), ["gpu-a", "example-cloud", "spare-cloud"])

    def test_the_rules_that_a_schema_cannot_hold(self):
        cases = {
            "a local entry needs an endpoint": (("    endpoint: http://gpu-server-a.example:8080\n", ""),
                                                "endpoint is required"),
            "a local entry needs models": (("    models: [example-model]\n", ""), "models is required"),
            "a local entry refuses tuis": (("    lanes: 4\n", "    tuis: [claude]\n    lanes: 4\n"),
                                           "tuis is refused for a local"),
            "a prometheus load needs its metric": ((", metric: requests_processing", ""), "load.metric"),
            "a cloud entry refuses a load": (("    tuis: [claude]\n", "    models: [x]\n"), "models is refused"),
            "a name is used once": (("  - name: spare-cloud", "  - name: gpu-a"), "used twice"),
            "a holder has one limit": (("      - holder: beta\n", "      - holder: alpha\n"), "two limits"),
            "a reserved entry names its fleet": (("    status: available\n    notes",
                                                  "    status: reserved\n    notes"), "reserved_for is required"),
            "an away entry names its return": (("    lanes: 2\n    status: available",
                                                "    lanes: 2\n    status: away"), "away_until is required"),
            "a reserved_for needs the status": (("    lanes: 2\n    status: available",
                                                 "    lanes: 2\n    status: available\n    reserved_for: alpha"),
                                                "reserved_for is refused"),
        }
        for name, (change, text) in cases.items():
            with self.subTest(name):
                found = self.problems_of(broken(change))
                self.assertTrue(any(text in item["problem"] for item in found), found)

    def test_the_schema_refuses_a_bad_value(self):
        cases = {"a name": ("name: gpu-a", "name: GPU"), "a type": ("type: cloud", "type: remote"),
                 "lanes": ("lanes: 6", "lanes: 0"),
                 "a status": ("lanes: 6\n    status: available", "lanes: 6\n    status: gone"),
                 "notes": ("notes: Best for long reviews.", "notes: " + "x" * 501)}
        for name, change in cases.items():
            with self.subTest(name):
                found = self.problems_of(broken(change))
                self.assertTrue(found and "path" in found[0], found)

    def test_a_body_that_is_not_a_mapping_is_a_problem(self):
        self.assertTrue(backend_registry.problems(["x"]))

    def test_an_empty_registry_is_valid(self):
        self.assertEqual(backend_registry.problems({"backends": []}), [])

    def test_check_raises_validation_failed_with_the_problems(self):
        with self.assertRaises(FleetError) as caught:
            backend_registry.check({"backends": [{"name": "a"}]}, "x.yaml")
        self.assertEqual(caught.exception.code, "validation_failed")
        self.assertGreaterEqual(caught.exception.details["problem_count"], 1)


class RegistryReading(BackendCase):
    """Reading the file, the status of an entry, and the shared helpers."""

    registry_text = None

    def test_a_missing_file_is_registry_unreadable_and_names_the_check(self):
        with self.assertRaises(FleetError) as caught:
            backend_registry.Registry.read(self.registry_path)
        self.assertEqual((caught.exception.code, caught.exception.exit_code), ("registry_unreadable", 16))
        self.assertFalse(caught.exception.retryable)
        self.assertEqual(caught.exception.remedies[0]["command"], ["fleet_backends.py", "validate"])

    def test_a_file_that_breaks_a_rule_is_registry_unreadable(self):
        self.registry_path.write_text(broken(("  - name: spare-cloud", "  - name: gpu-a")), encoding="utf-8")
        with self.assertRaises(FleetError) as caught:
            backend_registry.load(self.registry_path)
        self.assertIn("used twice", caught.exception.message)
        self.assertEqual(caught.exception.details["cause"], "validation_failed")

    def test_the_default_path_is_in_the_configuration_folder(self):
        self.assertEqual(backend_registry.default_path(self.env), self.registry_path)

    def test_an_away_entry_past_its_return_reads_as_available(self):
        entry = {"status": "away", "away_until": time_forms.format_instant(START + timedelta(hours=1))}
        self.assertEqual(backend_registry.effective_status(entry, START), "away")
        self.assertEqual(backend_registry.effective_status(entry, START + timedelta(hours=1)), "available")
        self.assertEqual(backend_registry.effective_status({"status": "suspect"}, START), "suspect")


class RegistryLookups(BackendCase):
    """Entries, kinds, local classification, and limits."""

    def test_get_and_names(self):
        registry = self.registry()
        self.assertEqual(registry.get("gpu-a")["type"], "local")
        self.assertIsNone(registry.get("nope"))

    def test_the_cloud_entries_that_list_a_tui(self):
        registry = self.registry()
        self.assertEqual([item["name"] for item in registry.kind_backends("Claude")], ["example-cloud"])
        self.assertEqual(registry.kind_backends("pi"), [])
        self.assertEqual(registry.kind_backends(None), [])

    def test_an_agent_counts_as_local_only_for_a_readable_local_entry(self):
        registry = self.registry()
        local = backend_registry.local_backend
        self.assertTrue(local(registry, {"backend": "gpu-a"}))
        for name, entry in {"cloud": {"backend": "example-cloud"}, "missing": {"backend": "nope"},
                            "none": {}, "list": {"backend": ["gpu-a"]}, "no entry": None}.items():
            with self.subTest(name):
                self.assertFalse(local(registry, entry))
        self.assertFalse(local(None, {"backend": "gpu-a"}))

    def test_a_limit_is_the_entry_of_the_first_holder_that_has_one(self):
        entry = self.registry().get("example-cloud")
        lane = backend_registry.lane_limit
        self.assertEqual(lane(entry, ("gamma", "beta", "alpha"))["holder"], "beta")
        self.assertIsNone(lane(entry, ("gamma",)))
        self.assertIsNone(lane({"name": "x"}, ("alpha",)))


class PolicyKeys(BackendCase):
    """`backends.*` and `gates.min_other_agents_working` of a fleet's policy."""

    def read(self, text, fleet="alpha"):
        """Write the policy and read it."""
        self.policy(fleet, text)
        return backend_policy.read(self.env, fleet)

    def test_the_defaults(self):
        found = self.read(POLICY)
        self.assertEqual((found.holders, found.timeout_seconds, found.minimum_working), (("alpha",), 3, 1))
        self.assertEqual((found.registry, found.captains, found.holder),
                         (self.registry_path, ("Captain",), "Bond"))

    def test_a_missing_file_gives_the_defaults(self):
        found = backend_policy.read(self.env, "ghost")
        self.assertEqual((found.registry, found.captains, found.holder), (self.registry_path, (), None))

    def test_the_admiral_holds_the_duties_without_a_quartermaster(self):
        self.assertEqual(self.read("admiral:\n  name: Rear\n").holder, "Rear")

    def test_set_values_are_kept(self):
        found = self.read("backends:\n  holders: [alpha, host-1]\n  timeout_seconds: 7\n"
                          "gates:\n  min_other_agents_working: 0\n")
        self.assertEqual((found.holders, found.timeout_seconds, found.minimum_working), (("alpha", "host-1"), 7, 0))

    def test_the_registry_path_forms(self):
        for given, wanted in (("/srv/b.yaml", "/srv/b.yaml"), ("~/b.yaml", f"{self.dir}/b.yaml"),
                              ("b.yaml", f"{self.folder}/b.yaml")):
            with self.subTest(given):
                self.assertEqual(str(self.read(f"backends:\n  registry: {given}\n").registry), wanted)

    def test_a_bad_value_is_policy_invalid_and_names_the_fleet(self):
        for name, text in {"a list": "- 1\n", "a section": "backends: 3\n", "holders": "backends:\n  holders: []\n",
                           "a holder": "backends:\n  holders: [1]\n", "a timeout": "backends:\n  timeout_seconds: 0\n",
                           "a boolean": "backends:\n  timeout_seconds: true\n",
                           "a minimum": "gates:\n  min_other_agents_working: -1\n",
                           "a registry": "backends:\n  registry: 5\n", "captains": "captains: [x]\n",
                           "a role name": "quartermaster:\n  name: 5\n", "unparsable": "a: [\n"}.items():
            with self.subTest(name), self.assertRaises(FleetError) as caught:
                self.read(text)
            self.assertEqual((caught.exception.code, caught.exception.exit_code), ("policy_invalid", 16))
            self.assertIn("alpha", caught.exception.message)

    def test_an_unreadable_file_is_policy_invalid(self):
        self.policy("alpha").write_bytes(b"\xff\xfe")
        with self.assertRaises(FleetError):
            backend_policy.read(self.env, "alpha")

    def test_the_configured_fleets_are_the_folders_with_a_policy(self):
        self.assertEqual(backend_policy.configured_fleets(self.env), [])
        self.policy("beta")
        self.policy("alpha")
        (self.folder / "fleets" / "empty").mkdir()
        self.assertEqual(backend_policy.configured_fleets(self.env), ["alpha", "beta"])
