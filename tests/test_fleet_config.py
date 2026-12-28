"""Tests of fleet configuration discovery, reading, and the caller identity.

Cites R-FLEET-004, R-FLEET-070 (work root and file selection), R-FLEET-067, R-FLEET-068 (schema and templates),
R-FLEET-218 (fleet name), R-FLEET-126 (agents map), R-FLEET-069, R-PEER-004, R-PEER-012 (caller from the
working directory), R-CONF-001 (the configuration folder), R-FMT-025.
"""

import shutil
import tempfile
import unittest
from pathlib import Path

from agent_fleet_lib import caller, fleet_config as fc
from agent_fleet_lib.errors import FleetError

HEADER = "schema: 1\nkind: agent-fleet-config\n"
AGENTS = """agents:
  Ada:
    purpose: Builds.
    tui: claude
    type: coder
  peer1:
    purpose: Peer.
    tui: claude
    lane: builders
    role: reviewer
"""


class Base(unittest.TestCase):
    """A temporary work root `work/` with a home folder `home/`."""

    def setUp(self):
        self.top = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.top)
        self.work = self.top / "work"
        (self.work / "agents").mkdir(parents=True)
        self.home = self.top / "home"
        self.home.mkdir()
        self.env = {"HOME": str(self.home)}

    def tracked(self, text, name="fleet-config.yaml"):
        """Write a tracked configuration file."""
        path = self.work / "agents" / name
        path.write_text(HEADER + text)
        return path

    def user(self, text, name="fleet-config.yaml"):
        """Write a per-user configuration file."""
        folder = fc.config_folder(self.env)
        folder.mkdir(parents=True, exist_ok=True)
        (folder / name).write_text(HEADER + text)
        return folder / name

    def error(self, code, call, *args, **kwargs):
        """Return the error a call raises, after checking its code."""
        with self.assertRaises(FleetError) as caught:
            call(*args, **kwargs)
        self.assertEqual(caught.exception.code, code, caught.exception.message)
        return caught.exception


class LocationTests(Base):
    """The folder, the work root, and the selected file."""

    def test_config_folder(self):
        self.assertEqual(fc.config_folder({"XDG_CONFIG_HOME": "/x"}), Path("/x/agent-fleet"))
        self.assertEqual(fc.config_folder({"XDG_CONFIG_HOME": " ", "HOME": "/h"}), Path("/h/.config/agent-fleet"))
        self.assertEqual(fc.config_folder({}), Path.home() / ".config" / "agent-fleet")

    def test_work_root_order(self):
        inner = self.work / "agents" / "Ada" / "deep"
        inner.mkdir(parents=True)
        self.assertEqual(fc.find_work_root({}, inner), self.work)
        self.assertEqual(fc.find_work_root({}, self.work / "agents"), self.work)
        self.assertEqual(fc.find_work_root({"AGENT_WORK_ROOT": "/elsewhere"}, inner), Path("/elsewhere"))
        self.assertEqual(fc.find_work_root({"AGENT_WORK_ROOT": " "}, inner), self.work)

    def test_work_root_from_a_config_file_alone(self):
        lone = self.top / "lone"
        lone.mkdir()
        error = self.error("work_root_not_found", fc.find_work_root, {}, lone)
        self.assertIn("AGENT_WORK_ROOT", error.remedies[0]["label"])
        self.assertEqual(fc.find_work_root({}, lone, lone / "agents" / "fleet-config.yaml"), lone)
        self.assertEqual(fc.find_work_root({}, lone, lone / "named.yaml"), lone)

    def test_a_tracked_file_alone_marks_a_work_root(self):
        shutil.rmtree(self.work / "agents")
        (self.work / "agents").mkdir()
        self.assertEqual(fc.find_work_root({}, self.work), self.work)

    def test_selection_order(self):
        self.assertIsNone(fc.select_file(None, self.env, self.work))
        tracked = self.tracked("")
        self.assertEqual(fc.select_file(None, self.env, self.work), tracked)
        user = self.user("")
        self.assertEqual(fc.select_file(None, self.env, self.work), user)
        named = self.top / "named.yaml"
        named.write_text(HEADER)
        env = {**self.env, "AGENT_FLEET_CONFIG": str(named)}
        self.assertEqual(fc.select_file(None, env, self.work), named)
        self.assertEqual(fc.select_file(str(tracked), env, self.work), tracked)

    def test_named_missing_and_both_names(self):
        self.error("config_missing", fc.select_file, str(self.top / "no.yaml"), self.env, self.work)
        self.error("config_missing", fc.select_file, None, {**self.env, "AGENT_FLEET_CONFIG": "/no/such"}, self.work)
        self.tracked("")
        self.tracked("fleets: {}\n", "fleets.yaml")
        error = self.error("config_conflict", fc.select_file, None, self.env, self.work)
        self.assertEqual(len(error.details["paths"]), 2)


class LoadTests(Base):
    """Reading the selected file."""

    def load(self, **kwargs):
        """Load from inside the work root."""
        return fc.load(kwargs.pop("flag", None), kwargs.pop("environ", self.env), self.work, **kwargs)

    def test_no_file_means_every_default(self):
        config = self.load()
        self.assertEqual((config.root, config.agents_file, config.inbox, config.agents, config.tuis, config.path),
                         ("agents", "{root}/{name}/AGENTS.md", "{root}/{name}/_inbox/", {}, {}, None))
        self.assertIsNone(config.fleet)
        self.assertIsNone(config.work_log_root(self.env))
        self.assertEqual(config.value("work_log.root", "none"), "none")

    def test_file_wins_whole_and_keys_are_read(self):
        self.tracked("root: crew\nfleet: atlas\nwork_log:\n  root: ~/logs\n" + AGENTS)
        self.user("root: other\n")
        self.assertEqual(self.load().root, "other")
        config = self.load(flag=str(self.work / "agents" / "fleet-config.yaml"))
        self.assertEqual((config.root, config.fleet), ("crew", "atlas"))
        self.assertEqual(config.work_log_root(self.env), self.home / "logs")
        self.assertEqual(config.work_log_root({}), Path.home() / "logs")
        self.assertEqual(config.value("work_log.root"), "~/logs")
        self.assertEqual(config.value("work_log.root.deeper", 5), 5)
        self.assertEqual(config.entry_key("ADA"), "Ada")
        self.assertIsNone(config.entry_key("zed"))

    def test_absolute_work_log_root(self):
        self.tracked("work_log:\n  root: /var/log/fleet\n")
        self.assertEqual(self.load().work_log_root(self.env), Path("/var/log/fleet"))

    def test_fleet_name_order(self):
        self.tracked("fleet: fromkey\n")
        self.assertEqual(self.load().fleet, "fromkey")
        self.assertEqual(self.load(environ={**self.env, "FLEET_MONITOR_FLEET": "fromenv"}).fleet, "fromenv")
        self.assertEqual(self.load(fleet="fromflag", environ={**self.env, "FLEET_MONITOR_FLEET": "e"}).fleet,
                         "fromflag")
        self.error("identity_invalid", self.load, fleet="Bad@Name")

    def test_fleets_file(self):
        self.tracked("fleets:\n  atlas:\n    root: a\n  borealis:\n    fleet: borealis\n    root: b\n", "fleets.yaml")
        error = self.error("input_unrecognized", self.load)
        self.assertEqual(error.candidates, ["atlas", "borealis"])
        self.assertEqual(self.load(fleet="atlas").root, "a")
        self.assertEqual(self.load(environ={**self.env, "FLEET_MONITOR_FLEET": "borealis"}).root, "b")
        self.error("input_unrecognized", self.load, fleet="nope")
        self.tracked("fleets:\n  atlas:\n    fleet: other\n", "fleets.yaml")
        self.error("config_invalid", self.load, fleet="atlas")
        self.tracked("fleets:\n  atlas:\n    root: a\n", "fleets.yaml")
        config = self.load()
        self.assertEqual((config.fleet, config.root), ("atlas", "a"))

    def test_invalid_files(self):
        self.tracked("bogus: 1\n")
        self.error("file_invalid", self.load)
        path = self.work / "agents" / "fleet-config.yaml"
        path.write_text("root: agents\n")
        self.error("old_format", self.load)

    def test_semantic_checks(self):
        cases = {
            "root: /abs\n": "root",
            "root: ../out\n": "root",
            "layout:\n  inbox: '{root}/{who}/_in'\n": "layout.inbox",
            "layout:\n  agents_file: '{root}/x/AGENTS.md'\n": "layout.agents_file",
            "layout:\n  agents_file: '{root}/{name}/{Name}/AGENTS.md'\n": "layout.agents_file",
            "layout:\n  agents_file: '{root}/a-{name}/AGENTS.md'\n": "layout.agents_file",
            "layout:\n  agents_file: '{root}/{name}/{name}.md'\n": "layout.agents_file",
            "meta:\n  path: /abs\n": "meta.path",
            "agents:\n  operator1:\n    purpose: p\n    tui: k\n": None,
            "agents:\n  Ada:\n    purpose: p\n    tui: k\n  ada:\n    purpose: p\n    tui: k\n": None,
        }
        for text, subject in cases.items():
            self.tracked(text)
            with self.subTest(text=text):
                error = self.error("config_invalid" if subject or "Ada" in text else "reserved_name", self.load)
                if subject:
                    self.assertEqual(error.subject, subject)

    def test_a_relative_or_user_work_log_root_is_invalid_work_root(self):
        for value in ("relative/path", "~user/logs", ".."):
            path = self.tracked(f"work_log:\n  root: {value}\n")
            with self.subTest(value=value):
                error = self.error("invalid_work_root", self.load)
                self.assertEqual((error.subject, error.exit_code, error.retryable), ("work_log.root", 1, True))
                self.assertIn(str(path), error.message)
                self.assertEqual(error.details["file"], str(path))

    def test_custom_layout_resolves_paths_and_lanes(self):
        layout = "layout:\n  agents_file: '{root}/{Name}/docs/AGENTS.md'\n  inbox: '{root}/{name}/in/'\n"
        self.tracked("root: crew\n" + layout + AGENTS)
        config = self.load()
        self.assertEqual(config.expand(config.inbox, "ADA"), "crew/ada/in/")
        self.assertEqual(config.home_pattern(), (["crew"], ["docs"]))
        crew = self.work / "crew"
        (crew / "ADA" / "docs").mkdir(parents=True)
        self.assertEqual(config.resolve_path(config.agents_file, "ada"), crew / "ADA" / "docs" / "AGENTS.md")
        self.assertEqual(config.resolve_path(config.inbox, "peer1"), crew / "+builders" / "peer1" / "in")
        (crew / "ada").mkdir()
        self.error("config_conflict", config.resolve_path, config.inbox, "ada")

    def test_a_lane_is_checked_and_a_path_may_not_leave_the_work_root(self):
        self.tracked("agents:\n  ada:\n    purpose: x\n    tui: claude\n    lane: ../out\n"
                     "  bob:\n    purpose: x\n    tui: claude\n    lane: Bad Lane\n")
        config = self.load()
        self.error("identity_invalid", config.resolve_path, config.inbox, "ada")
        self.error("identity_invalid", config.resolve_path, config.inbox, "bob")
        outside = self.top / "outside"
        outside.mkdir()
        (self.work / "agents" / "sneaky").symlink_to(outside)
        self.tracked("agents:\n  sneaky:\n    purpose: x\n    tui: claude\n")
        config = self.load()
        error = self.error("config_invalid", config.resolve_path, config.inbox, "sneaky")
        self.assertIn("outside the work root", error.message)

    def test_resolve_path_when_nothing_exists(self):
        config = self.load()
        self.assertEqual(config.resolve_path(config.inbox, "zed"), self.work / "agents" / "zed" / "_inbox")


TYPES = frozenset({"coder", "reviewer", "human", "lane"})


class CallerTests(Base):
    """The calling agent."""

    def config(self, extra="fleet: atlas\n"):
        """Load a configuration with the agents map."""
        self.tracked(extra + AGENTS)
        return fc.load(None, self.env, self.work)

    def test_agent_home_subfolder_and_lane(self):
        config = self.config()
        agents = self.work / "agents"
        found = caller.identify(config, agents / "ada", TYPES)
        self.assertEqual((found.name, found.fleet, found.address), ("ada", "atlas", "ada@atlas"))
        self.assertEqual(caller.identify(config, agents / "ADA" / "repos" / "x", TYPES).address, "ada@atlas")
        self.assertEqual(caller.identify(config, agents / "+builders" / "Peer1", TYPES).name, "peer1")

    def test_the_caller_is_an_identity_record(self):
        config = self.config()
        agents = self.work / "agents"
        self.assertEqual(caller.identify(config, agents / "ada", TYPES).record(),
                         {"name": "ada", "fleet": "atlas", "type": "coder", "tui": "claude"})
        peer = caller.identify(config, agents / "peer1", TYPES)
        self.assertEqual((peer.type, peer.tui), ("reviewer", "claude"))

    def test_a_mixed_case_name_is_folded_with_a_note(self):
        config = self.config()
        notes = []
        found = caller.identify(config, self.work / "agents" / "ada", TYPES, notes)
        self.assertEqual(found.name, "ada")
        self.assertEqual([(n["code"], n["step"], n["from"], n["to"]) for n in notes],
                         [("repaired", "case_fold", "Ada", "ada")])
        notes.clear()
        caller.identify(config, self.work / "agents" / "peer1", TYPES, notes)
        self.assertEqual(notes, [])

    def test_a_record_has_no_tui_when_the_entry_tui_is_not_a_tui_name(self):
        self.tracked("fleet: atlas\nagents:\n  ada:\n    purpose: x\n    tui: Not A Kind\n    type: coder\n")
        config = fc.load(None, self.env, self.work)
        found = caller.identify(config, self.work / "agents" / "ada", TYPES)
        self.assertEqual(found.record(), {"name": "ada", "fleet": "atlas", "type": "coder"})

    def test_a_stored_kinds_map_is_read_as_tuis_and_a_long_purpose_is_refused(self):
        self.tracked("fleet: atlas\nkinds:\n  claude:\n    command: c\n")
        notes = []
        config = fc.load(None, self.env, self.work, notes=notes)
        self.assertEqual((config.tuis, [(n["step"], n["from"], n["to"]) for n in notes if "from" in n]),
                         ({"claude": {"command": "c"}}, [("key_synonym", "kinds", "tuis")]))
        self.tracked("agents:\n  ada:\n    purpose: " + "x" * 301 + "\n    tui: claude\n")
        with self.assertRaises(FleetError):
            fc.load(None, self.env, self.work)
        self.tracked("agents:\n  ada:\n    purpose: " + "x" * 300 + "\n    tui: claude\n")
        fc.load(None, self.env, self.work)

    def test_a_stored_kind_is_read_as_the_tui_with_a_note(self):
        self.tracked("fleet: atlas\nagents:\n  ada:\n    purpose: x\n    kind: claude\n    type: coder\n")
        notes = []
        config = fc.load(None, self.env, self.work, notes=notes)
        found = caller.identify(config, self.work / "agents" / "ada", TYPES)
        self.assertEqual(found.record(), {"name": "ada", "fleet": "atlas", "type": "coder", "tui": "claude"})
        self.assertEqual([(n["step"], n["from"], n["to"]) for n in notes], [("key_synonym", "kind", "tui")])

    def test_the_type_comes_from_the_installed_definitions_by_default(self):
        folder = self.top / "defs"
        folder.mkdir()
        (folder / "coder.md").write_text("---\nname: coder\n---\n")
        config = self.config(f"fleet: atlas\nagent_types:\n  source: {folder}\n")
        self.assertEqual(caller.identify(config, self.work / "agents" / "ada").type, "coder")
        self.error("agent_type_unknown", caller.identify, config, self.work / "agents" / "peer1")

    def test_an_agent_with_no_known_type_is_refused_with_the_known_types(self):
        config = self.config()
        error = self.error("agent_type_unknown", caller.identify, config, self.work / "agents" / "ada",
                           frozenset({"reviewer"}))
        self.assertEqual(error.candidates, ["reviewer"])

    def test_not_a_home(self):
        config = self.config()
        agents = self.work / "agents"
        for where in (agents, agents / "_data", agents / "+builders", agents / "stranger", self.top,
                      agents / "+builders" / "_x", self.work / "elsewhere"):
            with self.subTest(where=where):
                error = self.error("caller_unknown", caller.agent_name, config, where)
                self.assertEqual(error.candidates, ["Ada", "peer1"])
                self.assertTrue(error.retryable)

    def test_fleet_is_required(self):
        config = self.config("")
        self.error("caller_unknown", caller.identify, config, self.work / "agents" / "ada", TYPES)

    def test_custom_layout_with_a_suffix(self):
        self.tracked("layout:\n  agents_file: '{root}/{name}/docs/AGENTS.md'\nfleet: atlas\n" + AGENTS)
        config = fc.load(None, self.env, self.work)
        agents = self.work / "agents"
        self.assertEqual(caller.agent_name(config, agents / "ada" / "docs" / "deep"), "Ada")
        self.error("caller_unknown", caller.agent_name, config, agents / "ada")

    def test_symlinked_work_root(self):
        link = self.top / "link"
        link.symlink_to(self.work)
        (self.work / "agents" / "ada").mkdir()
        self.tracked(AGENTS)
        config = fc.load(None, {**self.env, "AGENT_WORK_ROOT": str(self.work)}, self.work, fleet="atlas")
        self.assertEqual(caller.agent_name(config, link / "agents" / "ada"), "Ada")


if __name__ == "__main__":
    unittest.main()
