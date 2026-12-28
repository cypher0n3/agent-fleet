"""Shared helpers of the `fleet_meta.py` tests: a work root with a real meta repository, a board, and the tool."""

import os
from unittest import mock

from agent_fleet_lib import yaml_subset

from . import git_support
from .support import FleetCase, load, with_block

meta_cli = load("meta_cli")
IGNORE = "app_worktrees/\nlib_worktrees/\nlocal/\n"
GATE = "just ci"
BLOCK = "meta:\n  path: meta\n  owner_questions: questions\n  gates:\n    app: just ci\n    lib: just ci\n"


def task(identifier, repos=("app",), **fields):
    """Return a board task that touches `repos`."""
    return {"id": identifier, "title": f"Unit {identifier}", "status": "in_progress", "priority": "medium",
            "repos": list(repos), **fields}


class MetaCase(FleetCase):
    """A work root whose `meta/` is a real repository with the children `app` and `lib`."""

    config_text = with_block(BLOCK)
    gitignore = IGNORE

    def setUp(self):
        super().setUp()
        patch = mock.patch.dict(os.environ, git_support.IDENTITY)
        patch.start()
        self.addCleanup(patch.stop)
        self.meta = git_support.make_meta(self.dir / "meta", gitignore=self.gitignore)
        self.sources = self.dir / "meta_sources"
        self.board_path = self.dir / "agents" / "_data" / "todos.yaml"
        self.write_board(task("U1"))

    def write_board(self, *tasks):
        """Write the default board."""
        self.board_path.parent.mkdir(parents=True, exist_ok=True)
        self.board_path.write_text(yaml_subset.dumps({
            "schema": 1, "kind": "agent-fleet-todo", "meta": {"created": "2026-12-27T09:00:00-05:00"},
            "todos": list(tasks)}), encoding="utf-8")

    def board_task(self, identifier="U1"):
        """Return the task `identifier` as the board file now holds it."""
        data = yaml_subset.loads(self.board_path.read_text(encoding="utf-8"))
        return next(item for item in data["todos"] if item["id"] == identifier)

    def tool(self, *argv, **kwargs):
        """Run `fleet_meta.py` and return the run."""
        return self.call(*argv, tool=meta_cli, **kwargs)

    def land(self, child="app", name="change.txt"):
        """Commit on the child's `main` at its origin, fetch it into the checkout, and return the commit."""
        commit = git_support.commit(self.sources / child, name, f"{name}\n", f"change {child}")
        git_support.git(self.meta / child, "fetch", "-q", "origin")
        return commit

    def side(self, child="app", name="side.txt"):
        """Commit in the child's checkout on a branch that is not its target branch, and return the commit."""
        git_support.git(self.meta / child, "switch", "-q", "-c", f"side-{name}")
        return git_support.commit(self.meta / child, name, "x\n", f"side {child}")

    def record(self, child, commit, unit="U1", command=GATE, status="0"):
        """Record passing gate evidence through the tool."""
        return self.tool("evidence", "--unit", unit, "--child", child, "--commit", commit, "--gate-command", command,
                         "--exit-status", status)

    def green(self, *children, unit="U1"):
        """Land one commit in each child and record passing evidence; return the commits by child."""
        commits = {}
        for child in children:
            commits[child] = self.land(child)
            self.assertEqual(self.record(child, commits[child], unit).status, 0)
        return commits

    def code(self, run):
        """Return the error code of a run that failed."""
        return run.doc["error"]["code"]

    def refused(self, run, code):
        """Assert that a run ended in the error `code` with a nonzero status, and return its error record."""
        self.assertNotEqual(run.status, 0, run.out)
        self.assertEqual(run.doc["error"]["code"], code, run.out)
        return run.doc["error"]
