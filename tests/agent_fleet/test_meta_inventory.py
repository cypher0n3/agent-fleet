"""Tests of the meta inventory: the children from `.gitmodules`, their target branches, and the tip of a branch.

Cites R-META-001, R-META-002, docs/specs/meta-repos.md#inventory.
"""

import shutil
import tempfile
import unittest
from pathlib import Path

from agent_fleet_lib import fleet_config
from agent_fleet_lib.errors import FleetError

from . import git_support
from .support import load

meta_inventory = load("meta_inventory")
META_BLOCK = "meta:\n  path: meta\n"


class InventoryCase(unittest.TestCase):
    """A work root holding a meta repository with two children, and a configuration that names it."""

    def setUp(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp)
        self.dir = Path(tmp).resolve()
        (self.dir / "agents").mkdir()
        self.meta = git_support.make_meta(self.dir / "meta")
        self.env = {"HOME": str(self.dir), "XDG_CONFIG_HOME": str(self.dir / "xdg"), "AGENT_WORK_ROOT": str(self.dir)}

    def config(self, block=META_BLOCK):
        """Write the fleet configuration with `block` and return the loaded configuration."""
        text = f"schema: 1\nkind: agent-fleet-config\nfleet: demo\n{block}"
        (self.dir / "agents" / "fleet-config.yaml").write_text(text, encoding="utf-8")
        return fleet_config.load(None, self.env, self.dir)

    def modules(self, *settings):
        """Set `.gitmodules` keys of the meta checkout; each setting is a key and a value."""
        for key, value in settings:
            git_support.git(self.meta, "config", "--file", ".gitmodules", key, value)


class ChildrenTests(InventoryCase):
    """The children, in file order, with their branches and whether they are checked out."""

    def test_children_are_listed_with_path_branch_and_state(self):
        self.modules(("submodule.lib.branch", "develop"))
        found = meta_inventory.children(self.config())
        self.assertEqual([item.record() for item in found], [
            {"name": "app", "path": "app", "initialized": True, "target_branch": "main"},
            {"name": "lib", "path": "lib", "initialized": True, "target_branch": "develop"}])
        shutil.rmtree(self.meta / "app")
        (self.meta / "app").mkdir()
        self.assertFalse(meta_inventory.children(self.config())[0].initialized)
        self.assertEqual(meta_inventory.child(self.config(), "lib").folder, self.meta / "lib")

    def test_the_name_is_the_last_path_component_and_a_dotted_entry_name_is_read(self):
        self.modules(("submodule.my.app.path", "deep/dir/tool"))
        self.assertEqual([item.name for item in meta_inventory.children(self.config())], ["app", "lib", "tool"])

    def test_a_repository_with_no_gitmodules_has_no_children(self):
        (self.meta / ".gitmodules").unlink()
        self.assertEqual(meta_inventory.children(self.config()), [])

    def test_two_children_with_one_name_and_a_path_that_escapes_are_refused(self):
        self.modules(("submodule.twin.path", "x/app"))
        with self.assertRaises(FleetError) as caught:
            meta_inventory.children(self.config())
        self.assertEqual((caught.exception.code, caught.exception.details["paths"]),
                         ("config_invalid", ["app", "x/app"]))
        self.modules(("submodule.twin.path", "../outside"))
        with self.assertRaises(FleetError) as caught:
            meta_inventory.children(self.config())
        self.assertIn("outside", caught.exception.message)
        self.modules(("submodule.twin.path", "/abs/x"))
        with self.assertRaises(FleetError):
            meta_inventory.children(self.config())

    def test_a_branch_that_could_be_a_git_option_or_is_not_a_name_is_refused(self):
        for branch in ("--upload-pack=x", "-x", "a b", "x@{1}", "a..b"):
            with self.subTest(branch=branch):
                self.modules(("submodule.lib.branch", branch))
                with self.assertRaises(FleetError) as caught:
                    meta_inventory.children(self.config())
                self.assertEqual(caught.exception.code, "invalid_branch")

    def test_an_unknown_child_names_the_known_ones(self):
        with self.assertRaises(FleetError) as caught:
            meta_inventory.child(self.config(), "nope")
        self.assertEqual(caught.exception.candidates, ["app", "lib"])


class BlockTests(InventoryCase):
    """The `meta` block and its defaults."""

    def test_the_layout_and_gates_default(self):
        config = self.config()
        self.assertEqual((meta_inventory.layout(config), meta_inventory.gates(config)),
                         ("child-worktrees-in-meta", {}))
        self.assertEqual(meta_inventory.meta_root(config), self.dir / "meta")
        config = self.config(f"{META_BLOCK}  worktree_layout: siblings\n  gates:\n    app: just ci\n")
        self.assertEqual((meta_inventory.layout(config), meta_inventory.gates(config)),
                         ("siblings", {"app": "just ci"}))
        self.assertEqual(meta_inventory.gates(self.config(f"{META_BLOCK}  gates: x\n")), {})

    def test_a_fleet_with_no_meta_block_is_refused(self):
        config = self.config("")
        self.assertIsNone(meta_inventory.meta_block(config))
        with self.assertRaises(FleetError) as caught:
            meta_inventory.meta_root(config)
        self.assertEqual(caught.exception.code, "config_missing")


class TipTests(InventoryCase):
    """The tip of the target branch: local without an origin, fetched with one."""

    def test_without_an_origin_the_tip_is_the_local_branch(self):
        item = meta_inventory.child(self.config(), "app")
        git_support.git(item.folder, "remote", "remove", "origin")
        self.assertEqual(meta_inventory.tip(item), git_support.git(item.folder, "rev-parse", "main"))

    def test_with_an_origin_the_tip_is_fetched_first(self):
        item = meta_inventory.child(self.config(), "app")
        source = self.dir / "meta_sources" / "app"
        git_support.git(item.folder, "remote", "set-url", "origin", str(source))
        newest = git_support.commit(source, "more.txt", "m\n", "more")
        self.assertEqual(meta_inventory.tip(item), newest)
        self.assertNotEqual(git_support.git(item.folder, "rev-parse", "main"), newest)

    def test_an_origin_that_cannot_be_fetched_is_git_failed(self):
        item = meta_inventory.child(self.config(), "app")
        git_support.git(item.folder, "remote", "set-url", "origin", str(self.dir / "nowhere"))
        with self.assertRaises(FleetError) as caught:
            meta_inventory.tip(item)
        self.assertEqual(caught.exception.code, "git_failed")


if __name__ == "__main__":
    unittest.main()
