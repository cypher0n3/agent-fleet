"""Shared helpers of the decision-log tests: a scratch folder, a fixed clock, and a runner for the command line."""

import importlib
import io
import shutil
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from agent_fleet_lib import yaml_subset


def load(name):
    """Return the module `decision_log_lib.<name>`; imported by name because the package path is set at run time."""
    return importlib.import_module(f"decision_log_lib.{name}")


cli = load("cli")

ZONE = timezone(timedelta(hours=-5))
START = datetime(2026, 12, 27, 10, 0, 0, tzinfo=ZONE)
ENV = {"FLEET_MONITOR_FLEET": "alpha", "HERDR_PANE_ID": "w1:p1"}


class Run:
    """What one command printed and its exit status."""

    def __init__(self, status, out, err):
        self.status, self.out, self.err = status, out, err

    @property
    def doc(self):
        """The YAML document on standard output."""
        return yaml_subset.loads(self.out)

    @property
    def notes(self):
        """The note records of the document."""
        return self.doc.get("notes", [])

    @property
    def error(self):
        """The error record of the document."""
        return self.doc["error"]


class LogCase(unittest.TestCase):
    """A scratch folder, a log path inside it, and a clock the test moves."""

    def setUp(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp)
        self.dir = Path(tmp)
        self.path = self.dir / "decisions.yaml"
        self.now = START
        # A call outside an agent's folder names who acts; a test sets None to leave `--by` out.
        self.by = "operator@alpha"
        self.env = {**ENV, "HOME": str(self.dir), "XDG_CONFIG_HOME": str(self.dir / "xdg-config")}

    def install_agents(self, fleet_line="fleet: alpha\n"):
        """Make a work root here with agents `coder` and `ada`, both of type coder; return the home of `ada`."""
        (self.dir / "defs").mkdir(exist_ok=True)
        (self.dir / "defs" / "coder.md").write_text("---\nname: coder\n---\n", encoding="utf-8")
        home = self.dir / "agents" / "ada"
        home.mkdir(parents=True, exist_ok=True)
        (self.dir / "agents" / "fleet-config.yaml").write_text(
            "schema: 1\nkind: agent-fleet-config\n" + fleet_line + f"agent_types:\n  source: {self.dir / 'defs'}\n"
            "agents:\n  coder:\n    purpose: Builds.\n    kind: claude\n    type: coder\n"
            "  ada:\n    purpose: Builds.\n    kind: claude\n    type: coder\n", encoding="utf-8")
        return home

    def tick(self, **delta):
        """Move the clock forward."""
        self.now += timedelta(**delta)

    def run_log(self, *argv, env=None, cwd=None, path=True, stdin=None):
        """Run the command line with the fixed clock; `--file` is the scratch log unless `path` is False."""
        out, err = io.StringIO(), io.StringIO()
        who = [] if self.by is None or argv[:1] == ("help",) or "--by" in argv else ["--by", self.by]
        full = [*(["--file", str(self.path)] if path else []), *who, *argv]
        status = cli.main(full, out, err, environ=self.env if env is None else env, cwd=cwd or self.dir,
                          clock=lambda: self.now, stdin=stdin or io.StringIO())
        return Run(status, out.getvalue(), err.getvalue())

    def ok(self, *argv, **kwargs):
        """Run a command that must succeed and return the run."""
        run = self.run_log(*argv, **kwargs)
        self.assertEqual(run.status, 0, run.out)
        return run

    def init(self):
        """Create the log."""
        return self.ok("init", "--title", "T")

    def decision(self, *given):
        """Add a decision with two options and a recommendation; the first argument is the question."""
        question, extra = (given[0], given[1:]) if given else ("Which db?", ())
        return self.ok("add", question, "--option", "Postgres", "--option", "SQLite", "--recommend", "A",
                       "--reason", "fits", *extra)

    def question(self, *given):
        """Add a question card; the first argument is the question."""
        question, extra = (given[0], given[1:]) if given else ("Why?", ())
        return self.ok("add", question, "--type", "question", "--owner", "operator", "--context", "ctx", *extra)

    def answer(self, *given):
        """Answer a card with a quote; the first argument is the letter."""
        letter, extra = (given[0], given[1:]) if given else ("A", ())
        note = [] if "--note" in extra else ["--note", "ok"]
        return self.ok("answer", letter, "--evidence", "yes", *note, *extra)

    def body(self):
        """Return the stored log body."""
        text = self.path.read_text(encoding="utf-8")
        return yaml_subset.loads(text)

    def card(self, letter):
        """Return one stored card."""
        return next(card for card in self.body()["cards"] if card["letter"] == letter)
