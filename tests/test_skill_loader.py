"""Tests of finding the shared skill and the sibling skills, and of the entry bootstrap block.

Cites R-PKG-003, R-PKG-004, R-PKG-005, R-PKG-007, R-OUT-008, R-IMPL-005.
"""

import io
import runpy
import sys
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from agent_fleet_lib import skill_loader, yaml_subset
from agent_fleet_lib.assets import ASSETS_DIR
from agent_fleet_lib.errors import FleetError

BOOTSTRAP = ASSETS_DIR / "entry_bootstrap.py"


class Terminal(io.StringIO):
    """A stream that says it is a terminal."""

    def isatty(self):
        return True


class LayoutCase(unittest.TestCase):
    """A skills folder with a library, a tool skill, and optional links."""

    def setUp(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp)
        self.tmp = Path(tmp).resolve()
        self.saved_path = list(sys.path)
        self.addCleanup(self.restore_path)
        self.repo = self.tmp / "repo" / "skills"
        for name in ("agent-fleet-lib", "herdr", "work-log"):
            (self.repo / name / "scripts").mkdir(parents=True)
            (self.repo / name / "SKILL.md").write_text("---\nname: x\n---\n")
        self.tool = self.repo / "herdr" / "scripts" / "tool.py"
        self.tool.write_text("")

    def restore_path(self):
        """Undo the search path changes of a test."""
        sys.path[:] = self.saved_path

    def per_skill_links(self):
        """Return a tool path in a folder that links each skill folder one by one."""
        home = self.tmp / "home_skills"
        home.mkdir()
        for name in ("herdr", "agent-fleet-lib"):
            (home / name).symlink_to(self.repo / name)
        return home / "herdr" / "scripts" / "tool.py"

    def whole_folder_link(self):
        """Return a tool path under a link to the whole skills folder."""
        link = self.tmp / "linked"
        link.symlink_to(self.repo)
        return link / "herdr" / "scripts" / "tool.py"

    def partial_install(self):
        """Return a tool path whose own folder is linked but whose skills root has no library."""
        home = self.tmp / "partial"
        home.mkdir()
        (home / "herdr").symlink_to(self.repo / "herdr")
        return home / "herdr" / "scripts" / "tool.py"


class SkillLoaderTests(LayoutCase):
    """The two-root lookup."""

    def test_roots_unresolved_first_then_resolved(self):
        self.assertEqual(skill_loader.skills_roots(self.tool), [self.repo])
        partial = self.partial_install()
        self.assertEqual(skill_loader.skills_roots(partial), [partial.parents[2], self.repo])

    def test_find_in_all_layouts(self):
        for tool in (self.tool, self.per_skill_links(), self.whole_folder_link(), self.partial_install()):
            with self.subTest(tool=str(tool)):
                found = skill_loader.find_skill("agent-fleet-lib", tool)
                self.assertEqual(found.resolve(), self.repo / "agent-fleet-lib")

    def test_a_folder_without_skill_md_is_absent(self):
        (self.repo / "agent-fleet-lib" / "SKILL.md").unlink()
        self.assertIsNone(skill_loader.find_skill("agent-fleet-lib", self.tool))

    def test_require_skill_puts_scripts_first_on_the_path(self):
        scripts = skill_loader.require_skill("work-log", self.tool)
        self.assertEqual(scripts, self.repo / "work-log" / "scripts")
        self.assertEqual(sys.path[0], str(scripts))
        skill_loader.require_skill("work-log", self.tool)
        self.assertEqual(sys.path.count(str(scripts)), 1)

    def test_a_missing_skill_names_itself_and_how_to_install(self):
        with self.assertRaises(FleetError) as caught:
            skill_loader.require_skill("task-management", self.tool)
        record = caught.exception.record()
        self.assertEqual((record["code"], record["subject"]), ("skill_missing", "task-management"))
        self.assertEqual(record["candidates"], [str(self.repo / "task-management")])
        self.assertEqual(record["remedies"][0]["skill"], "task-management")
        self.assertIn("install", record["remedies"][0]["label"])

    def test_default_tool_file_is_the_running_script(self):
        main = mock.Mock(__file__=str(self.tool))
        with mock.patch.dict(sys.modules, {"__main__": main}):
            self.assertEqual(skill_loader.require_skill("work-log"), self.repo / "work-log" / "scripts")
        nofile = mock.Mock(spec=[])
        with mock.patch.dict(sys.modules, {"__main__": nofile}):
            with self.assertRaises(FleetError):
                skill_loader.require_skill("no-such-skill")


class BootstrapTests(LayoutCase):
    """The entry bootstrap source runs as a tool's first lines do."""

    def load(self):
        """Run the source copy and return its names."""
        return runpy.run_path(str(BOOTSTRAP))

    def test_running_the_source_finds_the_real_library(self):
        names = self.load()
        self.assertIn("_fleet_locate", names)

    def test_found_in_each_layout(self):
        locate = self.load()["_fleet_locate"]
        for tool in (self.tool, self.per_skill_links(), self.whole_folder_link(), self.partial_install()):
            with self.subTest(tool=str(tool)):
                sys.path[:] = self.saved_path
                locate(str(tool))
                self.assertEqual(Path(sys.path[0]).resolve(), self.repo / "agent-fleet-lib" / "scripts")
                locate(str(tool))
                self.assertEqual(sys.path.count(sys.path[0]), 1)

    def test_agrees_with_the_loader(self):
        locate = self.load()["_fleet_locate"]
        for tool in (self.tool, self.per_skill_links(), self.whole_folder_link(), self.partial_install()):
            sys.path[:] = self.saved_path
            locate(str(tool))
            found = skill_loader.find_skill("agent-fleet-lib", tool)
            self.assertEqual(Path(sys.path[0]).resolve(), found.resolve() / "scripts")

    def test_missing_library_prints_the_error_record_and_exits_133(self):
        locate = self.load()["_fleet_locate"]
        (self.repo / "agent-fleet-lib" / "SKILL.md").unlink()
        out, err = io.StringIO(), io.StringIO()
        with mock.patch("sys.stdout", out), mock.patch("sys.stderr", err), self.assertRaises(SystemExit) as caught:
            locate(str(self.partial_install()))
        self.assertEqual(caught.exception.code, 13)
        error = yaml_subset.loads(out.getvalue())["error"]
        self.assertIs(error["retryable"], False)
        self.assertEqual((error["code"], error["subject"]), ("skill_missing", "agent-fleet-lib"))
        self.assertEqual(len(error["candidates"]), 2)
        self.assertEqual(error["remedies"][0]["skill"], "agent-fleet-lib")
        self.assertEqual(err.getvalue(), "")

    def test_a_terminal_also_gets_one_line(self):
        locate = self.load()["_fleet_locate"]
        (self.repo / "agent-fleet-lib" / "SKILL.md").unlink()
        err = Terminal()
        with mock.patch("sys.stdout", io.StringIO()), mock.patch("sys.stderr", err), self.assertRaises(SystemExit):
            locate(str(self.tool))
        self.assertTrue(err.getvalue().startswith("Error: the skill agent-fleet-lib is not installed"))
        self.assertTrue(err.getvalue().endswith("; exit 13 (missing_skill)\n"))
