"""Helpers that run `todos.py` in process against a throwaway board; used by the task-management tests."""

import io
import shutil
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from agent_fleet_lib import yaml_subset

from task_management import cli

ZONE = timezone(timedelta(hours=-5))
START = datetime(2026, 12, 27, 9, 0, 0, tzinfo=ZONE)


class Clock:
    """A clock that moves forward one minute at each reading."""

    def __init__(self):
        self.moment = START

    def __call__(self):
        """Return the next reading."""
        self.moment += timedelta(minutes=1)
        return self.moment


class Result:
    """The outcome of one run: the exit status, the parsed output document, and the standard error text."""

    def __init__(self, code, text, err):
        self.code, self.text, self.err = code, text, err
        self.doc = yaml_subset.loads(text) or {}

    @property
    def error(self):
        """The error record, or an empty mapping."""
        return self.doc.get("error", {})

    @property
    def notes(self):
        """The note records."""
        return self.doc.get("notes", [])


class BoardCase(unittest.TestCase):
    """A test case with a temporary folder, a skills root with agent types, a clock, and `run`."""

    def setUp(self):
        """Make the folders, the clock, and the environment; then let the case prepare its own board."""
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root)
        (self.root / "agent_sources").mkdir()
        for name in ("coder", "reviewer"):
            (self.root / "agent_sources" / f"{name}.md").write_text(f"---\nname: {name}\n---\n", encoding="utf-8")
        (self.root / "skills").mkdir()
        self.board = self.root / "todos.yaml"
        self.clock = Clock()
        self.environment = {"XDG_CONFIG_HOME": str(self.root / "config"), "AGENT_WORK_ROOT": str(self.root),
                            "TMPDIR": str(self.root / "tmp")}
        (self.root / "agents").mkdir()
        self.fleet_config(["a", "b", "c", "cap"])
        self.prepare()

    def fleet_config(self, names, lanes=None):
        """Write a fleet `demo` whose agents are `names`, each of type coder, with the lane each has in `lanes`."""
        lines = ["schema: 1", "kind: agent-fleet-config", "fleet: demo", "agents:"]
        for name in names:
            lines += [f"  {name}:", "    purpose: build", "    tui: claude", "    type: coder"]
            if lanes and name in lanes:
                lines.append(f"    lane: {lanes[name]}")
        (self.root / "agents" / "fleet-config.yaml").write_text("\n".join(lines) + "\n", encoding="utf-8")

    def prepare(self):
        """Hook for a case that starts from a board; the default starts from nothing."""

    def run_todos(self, *argv, stdin_environment=None):
        """Run the command line in process; return the exit status, the document, and standard error."""
        out, err = io.StringIO(), io.StringIO()
        environment = {**self.environment, **(stdin_environment or {})}
        code = cli.main(list(argv), out, err, environment, self.root / "skills", clock=self.clock)
        return Result(code, out.getvalue(), err.getvalue())

    def todos(self, *argv):
        """Run with the board given by `--file`, and expect success."""
        result = self.run_todos(*argv, "--file", str(self.board))
        self.assertEqual(result.code, 0, result.text)
        return result

    def refused(self, *argv, code=1):
        """Run with the board given by `--file`, and expect a refusal."""
        result = self.run_todos(*argv, "--file", str(self.board))
        self.assertNotEqual(result.code, 0, result.text)
        self.assertEqual(result.error.get("code"), code if isinstance(code, str) else result.error.get("code"))
        return result

    def init(self):
        """Create the board."""
        return self.todos("init", "--title", "Board")

    def body(self):
        """Read the board file as data."""
        data = yaml_subset.loads(self.board.read_text(encoding="utf-8"))
        return data

    def task(self, task_id, todos=None):
        """Return the task with the id, at any depth, or None."""
        for item in todos if todos is not None else self.body()["todos"]:
            if item["id"] == task_id:
                return item
            found = self.task(task_id, item.get("subtasks", [])) if item.get("subtasks") else None
            if found:
                return found
        return None
