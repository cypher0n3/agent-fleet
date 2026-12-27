"""Tests of finding the shared skill and the sibling skills, and of the entry bootstrap block.

Cites R-PKG-003, R-PKG-004, R-PKG-005, R-PKG-007, R-OUT-008, R-IMPL-005.
"""

import ast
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

    def run_as(self, tool):
        """Write the source copy at the tool's path and run it as that file, as the interpreter would."""
        real = Path(tool).resolve()
        real.write_text(BOOTSTRAP.read_text(encoding="utf-8"), encoding="utf-8")
        return runpy.run_path(str(tool))

    def test_running_the_source_finds_the_real_library(self):
        self.assertIn("_LIB_FOLDERS", runpy.run_path(str(BOOTSTRAP)))

    def test_running_the_source_without_the_library_reports_it_and_exits_13(self):
        out = io.StringIO()
        with mock.patch("pathlib.Path.is_file", return_value=False), mock.patch("sys.stdout", out):
            with self.assertRaises(SystemExit) as caught:
                runpy.run_path(str(BOOTSTRAP))
        self.assertEqual(caught.exception.code, 13)
        self.assertEqual(yaml_subset.loads(out.getvalue())["error"]["code"], "skill_missing")

    def test_found_in_each_layout(self):
        for tool in (self.tool, self.per_skill_links(), self.whole_folder_link(), self.partial_install()):
            with self.subTest(tool=str(tool)):
                sys.path[:] = self.saved_path
                self.run_as(tool)
                self.assertEqual(Path(sys.path[0]).resolve(), self.repo / "agent-fleet-lib" / "scripts")

    def test_agrees_with_the_loader(self):
        for tool in (self.tool, self.per_skill_links(), self.whole_folder_link(), self.partial_install()):
            sys.path[:] = self.saved_path
            self.run_as(tool)
            found = skill_loader.find_skill("agent-fleet-lib", tool)
            self.assertEqual(Path(sys.path[0]).resolve(), found.resolve() / "scripts")

    def test_missing_library_prints_the_error_record_and_exits_13(self):
        (self.repo / "agent-fleet-lib" / "SKILL.md").unlink()
        out = io.StringIO()
        with mock.patch("sys.stdout", out), self.assertRaises(SystemExit) as caught:
            self.run_as(self.partial_install())
        self.assertEqual(caught.exception.code, 13)
        error = yaml_subset.loads(out.getvalue())["error"]
        self.assertIs(error["retryable"], False)
        self.assertEqual((error["code"], error["subject"]), ("skill_missing", "agent-fleet-lib"))
        self.assertIn("install the agent-fleet skills with dotagents", error["message"])
        self.assertEqual(self.saved_path, sys.path)

    def test_the_block_is_plain_readable_code(self):
        source = BOOTSTRAP.read_text(encoding="utf-8")
        self.assertNotIn(":=", source)
        self.assertNotIn("sys.exit", source)
        names = {node.id for node in ast.walk(ast.parse(source)) if isinstance(node, ast.Name)}
        self.assertEqual([name for name in names if len(name.lstrip("_")) < 2], [])
