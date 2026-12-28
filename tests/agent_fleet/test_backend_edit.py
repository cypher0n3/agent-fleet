"""Tests of the changes `fleet_backends.py` makes to the registry body.

Cite R-FLEET-142, R-FLEET-143, R-FLEET-176, and docs/specs/state-machines-agent-fleet.md#backend-status.
"""

from functools import partial

from agent_fleet_lib import envelope
from agent_fleet_lib.errors import FleetError, UsageError

from .backend_support import BackendCase, backend_edit, backend_registry

STAMP = backend_edit.Stamp("bond@alpha", "2026-12-27T10:00:00-05:00")


class EditCase(BackendCase):
    """Runs one edit on the stored file under the lock, checks it, and returns what it did."""

    def edit(self, change):
        """Apply `change(body)` as the writer does and return its result."""
        done = []

        def apply(body):
            done.extend(change(body))
            backend_registry.check(body, self.registry_path)

        envelope.update(self.registry_path, backend_registry.SCHEMA, apply)
        return done

    def entry(self, name):
        """Return one stored entry."""
        return self.registry().get(name)

    def text(self):
        """Return the stored text."""
        return self.registry_path.read_text(encoding="utf-8")


class AddAndRemove(EditCase):
    """`add` and `remove`."""

    def test_add_creates_an_entry_with_the_defaults_and_keeps_comments(self):
        done = self.edit(lambda body: backend_edit.add(
            body, "new-one", {"type": "local", "lanes": 2, "endpoint": "http://h.example:1", "models": ["m"]},
            STAMP, "quartermaster:3"))
        entry = self.entry("new-one")
        self.assertEqual((entry["status"], entry["set_by"], entry["lanes"]), ("available", "bond@alpha", 2))
        self.assertIn("# the local backend", self.text())
        self.assertEqual(done[0].event, "backend_add")
        self.assertEqual(done[0].data, {"backend": "new-one", "type": "local", "ruling": "quartermaster:3"})

    def test_add_takes_the_optional_values(self):
        self.edit(lambda body: backend_edit.add(body, "c2", {"type": "cloud", "lanes": 1, "notes": "n",
                                                             "tuis": ["grok"], "status": "suspect"}, STAMP, None))
        self.assertEqual((self.entry("c2")["notes"], self.entry("c2")["tuis"], self.entry("c2")["status"]),
                         ("n", ["grok"], "suspect"))

    def test_add_refuses_a_taken_name_and_names_set(self):
        with self.assertRaises(FleetError) as caught:
            self.edit(lambda body: backend_edit.add(body, "gpu-a", {"type": "cloud", "lanes": 1}, STAMP, None))
        self.assertEqual(caught.exception.code, "field_conflict")
        self.assertEqual(caught.exception.remedies[0]["command"][:2], ["fleet_backends.py", "set"])

    def test_an_invalid_result_leaves_the_file_untouched(self):
        before = self.text()
        with self.assertRaises(FleetError) as caught:
            self.edit(lambda body: backend_edit.add(body, "bad", {"type": "local", "lanes": 1}, STAMP, None))
        self.assertEqual(caught.exception.code, "validation_failed")
        self.assertEqual(self.text(), before)

    def test_remove_deletes_the_entry_and_its_comment_stays_with_the_rest(self):
        done = self.edit(lambda body: backend_edit.remove(body, "spare-cloud", [], "quartermaster:4"))
        self.assertEqual(self.registry().names(), ["gpu-a", "example-cloud"])
        self.assertEqual(done[0].event, "backend_remove")
        self.assertIn("# the local backend", self.text())

    def test_remove_in_the_middle_keeps_the_layout_of_the_others(self):
        self.edit(lambda body: backend_edit.remove(body, "example-cloud", [], None))
        self.assertEqual(self.registry().names(), ["gpu-a", "spare-cloud"])
        self.assertIn("grok", self.text())

    def test_remove_refuses_while_an_agent_names_it(self):
        with self.assertRaises(FleetError) as caught:
            self.edit(lambda body: backend_edit.remove(body, "gpu-a", ["alpha/worker1"], None))
        self.assertEqual(caught.exception.details["agents"], ["alpha/worker1"])

    def test_an_unknown_name_lists_the_known_names(self):
        with self.assertRaises(FleetError) as caught:
            self.edit(lambda body: backend_edit.remove(body, "nope", [], None))
        self.assertEqual((caught.exception.code, caught.exception.candidates),
                         ("record_not_found", ["gpu-a", "example-cloud", "spare-cloud"]))


class SetAndUnset(EditCase):
    """`set` and `unset`."""

    def set(self, name, key, value, **caller):
        """Run `set` and return what it did."""
        return self.edit(lambda body: backend_edit.set_value(body, name, key, value, STAMP, caller))

    def test_set_changes_a_scalar_and_logs_old_and_new(self):
        done = self.set("gpu-a", "lanes", "5", operator=True)
        self.assertEqual(self.entry("gpu-a")["lanes"], 5)
        self.assertEqual((done[0].data["old"], done[0].data["new"]), (4, 5))

    def test_set_lanes_needs_a_ruling_from_a_caller_who_is_not_the_operator(self):
        with self.assertRaises(UsageError):
            self.set("gpu-a", "lanes", 5)
        self.set("gpu-a", "lanes", 5, ruling="quartermaster:9")
        self.assertEqual(self.entry("gpu-a")["lanes"], 5)

    def test_set_lanes_refuses_a_bad_number(self):
        for bad in ("many", "0"):
            with self.subTest(bad), self.assertRaises(UsageError):
                self.set("gpu-a", "lanes", bad, operator=True)

    def test_the_event_and_result_never_carry_an_endpoint(self):
        done = self.set("gpu-a", "endpoint", "http://secret.example:1")
        self.assertEqual(self.entry("gpu-a")["endpoint"], "http://secret.example:1")
        self.assertNotIn("secret", repr(done))
        self.assertNotIn("gpu-server-a", repr(done))

    def test_set_the_lists_and_load(self):
        self.set("gpu-a", "models", ["m1", "m2"])
        self.set("example-cloud", "tuis", ["codex"])
        self.set("gpu-a", "load", {"type": "ollama_ps", "path": "/api/ps"})
        self.assertEqual((self.entry("gpu-a")["models"], self.entry("example-cloud")["tuis"],
                          self.entry("gpu-a")["load"]["type"]), (["m1", "m2"], ["codex"], "ollama_ps"))

    def test_set_refuses_a_key_it_does_not_know_and_an_invalid_value(self):
        with self.assertRaises(UsageError):
            self.set("gpu-a", "color", "red")
        with self.assertRaises(FleetError):
            self.set("example-cloud", "tuis", 5)

    def test_set_a_tuis_list_on_a_local_entry_is_refused(self):
        with self.assertRaises(FleetError) as caught:
            self.set("gpu-a", "tuis", ["claude"])
        self.assertEqual(caught.exception.code, "validation_failed")

    def test_unset_clears_notes_and_load_only(self):
        self.edit(lambda body: backend_edit.unset(body, "example-cloud", "notes"))
        self.edit(lambda body: backend_edit.unset(body, "gpu-a", "load"))
        self.assertNotIn("notes", self.entry("example-cloud"))
        self.assertNotIn("load", self.entry("gpu-a"))
        with self.assertRaises(UsageError):
            self.edit(lambda body: backend_edit.unset(body, "gpu-a", "lanes"))

    def test_the_ruling_form_is_checked(self):
        self.assertEqual(backend_edit.ruling_of("quartermaster:12", True), "quartermaster:12")
        self.assertIsNone(backend_edit.ruling_of(None, False))
        for bad in ("12", "log:x", 5):
            with self.subTest(bad), self.assertRaises(UsageError):
                backend_edit.ruling_of(bad, False)

    def test_count_of(self):
        self.assertEqual(backend_edit.count_of("3", "n"), 3)
        with self.assertRaises(UsageError):
            backend_edit.count_of("x", "n")
        with self.assertRaises(UsageError):
            backend_edit.count_of("-1", "n")


class Status(EditCase):
    """The status table, who may set what, and the keys that belong to each status."""

    def status(self, name, value, operator=False, **extras):
        """Set a status as the quartermaster role, or as the operator."""
        caller = {"operator": operator, **extras}
        return self.edit(lambda body: backend_edit.set_value(body, name, "status", value, STAMP, caller))

    def test_reserve_release_and_the_keys_that_follow(self):
        self.status("gpu-a", "reserved", reserved_for="beta")
        self.assertEqual((self.entry("gpu-a")["reserved_for"], self.entry("gpu-a")["set_by"]), ("beta", "bond@alpha"))
        self.status("gpu-a", "reserved", reserved_for="alpha")
        self.assertEqual(self.entry("gpu-a")["reserved_for"], "alpha")
        self.status("gpu-a", "available")
        self.assertNotIn("reserved_for", self.entry("gpu-a"))

    def test_away_and_away_again(self):
        self.status("gpu-a", "away", away_until="2026-12-28T10:00:00-05:00")
        self.status("gpu-a", "away", away_until="2026-12-29T10:00:00-05:00")
        self.assertEqual(self.entry("gpu-a")["away_until"], "2026-12-29T10:00:00-05:00")
        self.status("gpu-a", "available")
        self.assertNotIn("away_until", self.entry("gpu-a"))

    def test_a_reserved_or_away_entry_without_its_key_is_refused(self):
        for value in ("reserved", "away"):
            with self.subTest(value), self.assertRaises(FleetError):
                self.status("gpu-a", value)

    def test_the_quartermaster_role_does_not_set_suspect_and_the_operator_does(self):
        with self.assertRaises(FleetError) as caught:
            self.status("gpu-a", "suspect")
        self.assertEqual(caught.exception.code, "status_not_allowed")
        self.status("gpu-a", "suspect", operator=True)
        entry = self.entry("gpu-a")
        self.assertEqual((entry["suspect_since"], entry["consecutive_failures"]), (STAMP.at, 0))

    def test_a_suspect_entry_returns_to_available_and_may_not_be_reserved_by_the_role(self):
        self.status("gpu-a", "suspect", operator=True)
        self.assertEqual(self.status("gpu-a", "suspect", operator=True), [])
        with self.assertRaises(FleetError) as caught:
            self.status("gpu-a", "reserved", reserved_for="beta")
        self.assertEqual(caught.exception.code, "transition_refused")
        self.status("gpu-a", "available")
        self.assertNotIn("suspect_since", self.entry("gpu-a"))

    def test_the_operator_may_override_any_status(self):
        self.status("gpu-a", "suspect", operator=True)
        self.status("gpu-a", "reserved", operator=True, reserved_for="beta")
        self.assertEqual(self.entry("gpu-a")["status"], "reserved")

    def test_an_unchanged_available_status_is_not_a_change(self):
        self.assertEqual(self.status("gpu-a", "available"), [])


class Limits(EditCase):
    """`limit` set, remove, and move."""

    def test_set_adds_and_replaces_a_limit_with_its_ruling(self):
        done = self.edit(lambda body: backend_edit.set_limit(body, "gpu-a", "beta", 1, "q:1"))
        self.assertEqual(done[0].data, {"backend": "gpu-a", "fleet": "beta", "new": 1, "ruling": "q:1"})
        done = self.edit(lambda body: backend_edit.set_limit(body, "gpu-a", "beta", 2, "q:2"))
        self.assertEqual((done[0].data["old"], done[0].data["new"]), (1, 2))
        self.assertEqual([item["holder"] for item in self.entry("gpu-a")["lane_limits"]], ["alpha", "beta"])

    def test_a_limit_above_the_lanes_is_refused(self):
        with self.assertRaises(FleetError):
            self.edit(lambda body: backend_edit.set_limit(body, "gpu-a", "beta", 5, "q:1"))

    def test_remove_one_of_several_limits_keeps_the_others(self):
        self.edit(lambda body: backend_edit.remove_limit(body, "example-cloud", "beta"))
        self.assertEqual([item["holder"] for item in self.entry("example-cloud")["lane_limits"]], ["alpha"])

    def test_remove_a_limit_and_the_last_one_drops_the_list(self):
        self.edit(lambda body: backend_edit.remove_limit(body, "gpu-a", "alpha"))
        self.assertNotIn("lane_limits", self.entry("gpu-a"))
        with self.assertRaises(FleetError) as caught:
            self.edit(lambda body: backend_edit.remove_limit(body, "gpu-a", "alpha"))
        self.assertEqual(caught.exception.code, "record_not_found")

    def test_a_move_keeps_the_total(self):
        done = self.edit(lambda body: backend_edit.move_limit(body, "example-cloud", "alpha", "beta", 1, "q:3"))
        limits = {item["holder"]: item["lanes"] for item in self.entry("example-cloud")["lane_limits"]}
        self.assertEqual(limits, {"alpha": 1, "beta": 3})
        self.assertEqual([(item.data["fleet"], item.data["old"], item.data["new"]) for item in done],
                         [("alpha", 2, 1), ("beta", 2, 3)])

    def test_a_move_to_a_fleet_with_no_limit_adds_one(self):
        self.edit(lambda body: backend_edit.move_limit(body, "gpu-a", "alpha", "gamma", 2, "q:3"))
        limits = {item["holder"]: item["lanes"] for item in self.entry("gpu-a")["lane_limits"]}
        self.assertEqual(limits, {"alpha": 1, "gamma": 2})

    def test_a_move_refuses_a_source_without_enough(self):
        for source, amount in (("alpha", 9), ("nobody", 1)):
            with self.subTest(source), self.assertRaises(FleetError):
                self.edit(partial(backend_edit.move_limit, name="gpu-a", source=source, target="beta", amount=amount,
                                  ruling="q:3"))

    def test_a_move_past_the_lanes_is_refused(self):
        with self.assertRaises(FleetError):
            self.edit(lambda body: backend_edit.move_limit(body, "gpu-a", "alpha", "beta", 5, "q:3"))


class AgentNames(BackendCase):
    """The cross-check of agent entries against the registry."""

    def test_unknown_names_and_ambiguous_tuis_are_problems(self):
        self.registry_path.write_text(self.registry_text.replace("tuis: [grok]", "tuis: [claude]"), encoding="utf-8")
        body = backend_registry.load(self.registry_path)
        agents = {"alpha": {"a": {"backend": "ghost"}, "b": {"backend": ["gpu-a", "ghost2"]},
                            "c": {"tui": "claude"}, "d": {"tui": "grok"}, "e": {"backend": "gpu-a"}},
                  "beta": None}
        found = backend_edit.validate_names(body, agents)
        self.assertEqual([(item.get("agent"), item.get("backend")) for item in found],
                         [("a", "ghost"), ("b", "ghost2"), ("c", None), (None, None)])
        self.assertIn("must name its backend", found[2]["problem"])
        self.assertEqual(found[3]["fleet"], "beta")
