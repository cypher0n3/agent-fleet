"""Tests of the TUI definitions and the role catalog.

Cites R-FLEET-013, R-FLEET-130, R-FLEET-131, R-ROLE-001 to R-ROLE-005, R-ROLE-023, R-ROLE-027, R-ROLE-028.
"""

import unittest

from agent_fleet_lib.errors import FleetError
from agent_fleet_lib.fleet_config import FleetConfig

from .support import FleetCase, roles, tuis


def config_of(work_root, **body):
    """Return a configuration holding `body`, without a file."""
    return FleetConfig(work_root, None, "demo", body)


class TuiTests(FleetCase):
    """The built-in and project TUIs, and the checks of their templates."""

    def refused(self, definition):
        """Return the error message of a TUI definition that is refused."""
        with self.assertRaises(FleetError) as caught:
            tuis.check("x", definition)
        self.assertEqual(caught.exception.code, "config_invalid")
        return caught.exception.message

    def test_the_built_in_tuis_carry_templates_only_where_confirmed(self):
        built = tuis.merged(config_of(self.dir))
        self.assertEqual(set(built), {"agy", "claude", "codex", "cursor", "grok", "pi", "xorc"})
        self.assertEqual(set(built["claude"]["setting_args"]), {"model", "effort"})
        self.assertEqual((built["codex"], built["xorc"]), ({"verified": False}, {"verified": False}))
        self.assertEqual([name for name, definition in built.items() if definition.get("verified")], ["claude"])

    def test_the_claude_definition_holds_what_the_live_check_found(self):
        claude = tuis.merged(config_of(self.dir))["claude"]
        self.assertEqual((claude["start_args"], claude["quit"], claude["title"]), (["--name", "{name}"], "/exit",
                                                                                   "* {name}"))
        self.assertEqual(claude["ready"], "(?m)^\u276f ")
        self.assertNotIn("naming", claude)
        self.assertNotIn("quit_line", claude)
        self.assertEqual(tuis.arguments(claude, {}, None, "ada"), ["--name", "ada"])

    def test_quit_line_and_exit_prompt_are_checked_as_patterns(self):
        good = {"quit_line": {"session": "resume (?P<id>\\S+)", "herdr": False}, "exit_prompt": "background"}
        self.assertEqual(tuis.check("x", good), good)
        self.assertIn("named group `id`", self.refused({"quit_line": {"session": "resume (\\S+)"}}))
        self.assertIn("quit_line.session", self.refused({"quit_line": {"session": "("}}))
        self.assertIn("exit_prompt", self.refused({"exit_prompt": "("}))
        self.assertIn("schema", self.refused({"quit_line": {"herdr": "no"}}))

    def test_a_project_tui_replaces_the_built_in_of_the_same_name_and_adds_others(self):
        project = {"codex": {"setting_args": {"model": ["-m", "{model}"]}}, "mine": {}}
        found = tuis.merged(config_of(self.dir, tuis=project))
        self.assertEqual(found["codex"]["setting_args"]["model"], ["-m", "{model}"])
        self.assertIn("mine", found)

    def test_shapes_and_placeholders_are_checked(self):
        self.assertIn("mapping", self.refused([]))
        self.assertIn("relaunch_command", self.refused({"relaunch_command": "x"}))
        self.assertIn("unknown keys", self.refused({"other": 1}))
        self.assertIn("must be a list", self.refused({"start_args": "x"}))
        self.assertIn("setting_args", self.refused({"setting_args": {"speed": []}}))
        self.assertIn("setting_args", self.refused({"setting_args": []}))
        self.assertIn("launch", self.refused({"launch": {"other": 1}}))
        self.assertIn("launch", self.refused({"launch": []}))
        self.assertIn("launch", self.refused({"launch": {"command": "x"}}))
        self.assertIn("{bogus}", self.refused({"session_args": ["--x", "{bogus}"]}))
        self.assertIn("{bogus}", self.refused({"launch": {"env": {"A": "{bogus}"}}}))
        self.assertEqual(tuis.check("x", {"launch": {"command": ["a"], "final_args": ["{home}"]}})["launch"]["command"],
                         ["a"])

    def test_a_definition_is_checked_against_the_schema(self):
        self.assertIn("schema", self.refused({"ready": ""}))
        self.assertIn("schema", self.refused({"trust": {"step": "sometimes"}}))
        self.assertIn("schema", self.refused({"naming": {"confirm": "x"}}))
        full = {"command": "x", "ready": "^>", "title": "{name}", "naming": {"command": "/n {name}"}, "quit": "/q",
                "trust": {"step": "none"}, "verified": True, "notes": "n", "session_scope": "global"}
        self.assertEqual(tuis.check("x", full), full)

    def test_an_unverified_tui_is_refused_before_anything_starts_and_a_verified_one_passes(self):
        for definition in ({}, {"verified": False}, {"verified": "yes"}):
            with self.assertRaises(FleetError) as caught:
                tuis.require_verified("pi", definition)
            self.assertEqual((caught.exception.code, caught.exception.subject), ("template_unconfirmed", "pi"))
        tuis.require_verified("pi", {"verified": True})

    def test_the_start_arguments_follow_the_templates_and_the_entry(self):
        definition = tuis.builtin()["claude"]
        entry = {"model": "opus", "effort": "high", "backend": "b", "args": ["--x"]}
        self.assertEqual(tuis.arguments(definition, entry, None, "ada"),
                         ["--name", "ada", "--model", "opus", "--effort", "high", "--x"])
        self.assertEqual(tuis.arguments(definition, {}, "0f3c", "ada"), ["--name", "ada", "--resume", "0f3c"])
        self.assertEqual(tuis.arguments({"start_args": ["--t"], "setting_args": {"backend": ["--b", "{backend}"]}},
                                        entry), ["--t", "--b", "b", "--x"])

    def test_a_setting_without_a_template_and_a_missing_seat_dir_are_problems(self):
        known = tuis.merged(config_of(self.dir, tuis={"seated": {"launch": {"env": {"A": "{seat_dir}/x"}}}}))
        self.assertEqual(tuis.check_settings(known, {"tui": "claude", "model": "m", "effort": "e"}, "a"), [])
        self.assertEqual(len(tuis.check_settings(known, {"tui": "codex", "model": "m", "effort": "e"}, "a")), 2)
        self.assertEqual(tuis.check_settings(known, {"tui": "codex", "backend": "b"}, "a"), [])
        self.assertEqual(len(tuis.check_settings(known, {"tui": "seated"}, "a")), 1)
        self.assertEqual(tuis.check_settings(known, {"tui": "seated", "seat_dir": "/s"}, "a"), [])
        self.assertEqual(tuis.check_settings(known, {"tui": "unknown"}, "a"), [])


class RoleTests(FleetCase):
    """The role catalog and what is read from an entry."""

    def setUp(self):
        super().setUp()
        (self.defs / "extra.md").write_text("---\nname: extra\n---\n", encoding="utf-8")
        self.types = {"source": str(self.defs)}

    def of(self, **body):
        """Return a configuration whose agent definitions are in the scratch folder."""
        return config_of(self.dir, agent_types=self.types, **body)

    def refused(self, config):
        """Return the error of merging the roles of `config`."""
        with self.assertRaises(FleetError) as caught:
            roles.merged(config)
        self.assertEqual(caught.exception.code, "config_invalid")
        return caught.exception

    def test_the_shipped_catalog_and_a_project_role_merged_over_it(self):
        self.assertEqual(roles.shipped()["reviewer"]["read_only"], True)
        found = roles.merged(self.of(roles={"builder": {"purpose": "p", "subagent": "extra", "dispatched": False},
                                            "chef": {"purpose": "cooks", "subagent": None, "dispatched": False}}))
        self.assertEqual(found["builder"]["subagent"], "extra")
        self.assertEqual((found["chef"]["purpose"], len(found)), ("cooks", 16))

    def test_a_bad_role_is_refused(self):
        good = {"purpose": "p", "subagent": None, "dispatched": True}
        self.assertIn("holds", self.refused(self.of(roles={"x": []})).message)
        self.assertIn("holds", self.refused(self.of(roles={"x": {**good, "other": 1}})).message)
        self.assertIn("holds", self.refused(self.of(roles={"x": {"purpose": "p"}})).message)
        self.assertIn("wrong type", self.refused(self.of(roles={"x": {**good, "dispatched": "yes"}})).message)
        self.assertIn("wrong type", self.refused(self.of(roles={"x": {**good, "purpose": 1}})).message)
        self.assertIn("wrong type", self.refused(self.of(roles={"x": {**good, "read_only": 1}})).message)
        error = self.refused(self.of(roles={"x": {**good, "subagent": "ghost"}}))
        self.assertIn("ghost", error.message)

    def test_a_map_with_no_role_key_is_old_format_and_no_role_is_read_from_a_name(self):
        plain = self.of(agents={"Captain": {}, "Envoy": {}, "worker": {}})
        for call in (lambda: roles.role_of(plain, "Captain"), lambda: roles.check_entry_roles(plain)):
            with self.assertRaises(FleetError) as caught:
                call()
            self.assertEqual(caught.exception.code, "old_format")
            self.assertEqual(caught.exception.remedies[0]["command"], ["agent-fleet-migrate"])
        self.assertEqual(roles.check_entry_roles(self.of()), [])

    def test_the_role_of_an_entry(self):
        keyed = self.of(agents={"Captain": {"role": "builder"}, "worker": {}})
        self.assertEqual([roles.role_of(keyed, key) for key in keyed.agents], ["builder", None])

    def test_entry_roles_are_checked_against_the_merged_list_and_lane_peers_must_agree(self):
        self.assertEqual(roles.check_entry_roles(self.of(agents={"a": {"role": "builder"}})), [])
        found = roles.check_entry_roles(self.of(agents={
            "a": {"role": "builder", "lane": "l"}, "b": {"role": "reviewer", "lane": "l"}, "c": {"role": "nope"},
            "d": {}}))
        self.assertEqual(len(found), 2)
        self.assertTrue(any("nope" in text for text in found))
        self.assertTrue(any("lane" in text for text in found))

    def test_the_standalone_captain(self):
        self.assertEqual(roles.standalone_captain(self.of(agents={"Captain": {"role": "captain"}})), "Captain")
        self.assertEqual(roles.standalone_captain(self.of(agents={"lead": {"role": "captain"}})), "lead")
        self.assertIsNone(roles.standalone_captain(self.of(agents={"lead": {"role": "builder"}})))
        two = {"captain": {"role": "captain"}, "b": {"role": "builder"}}
        self.assertIsNone(roles.standalone_captain(self.of(agents=two)))
        self.assertIsNone(roles.standalone_captain(self.of()))

    def test_relays(self):
        self.assertEqual(roles.relays(self.of()), [])
        self.assertEqual(roles.relays(self.of(relays=["Ann@demo", "bob@other"])), ["Ann@demo", "bob@other"])
        for bad in ("x", ["x"], ["a@b@c"], [1], ["Ann@demo", "ann@demo"], ["a@Bad Fleet"]):
            with self.subTest(bad=bad), self.assertRaises(FleetError):
                roles.relays(self.of(relays=bad))

    def test_routine_work(self):
        self.assertEqual(roles.routine_work(self.of()), list(roles.ROUTINE_ITEMS))
        self.assertEqual(roles.routine_work(self.of(routine_work=["status-report"])), ["status-report"])
        self.assertEqual(roles.routine_work(self.of(routine_work=[])), [])
        for bad in ("x", ["other"], ["status-report", "status-report"]):
            with self.subTest(bad=bad), self.assertRaises(FleetError):
                roles.routine_work(self.of(routine_work=bad))


if __name__ == "__main__":
    unittest.main()
