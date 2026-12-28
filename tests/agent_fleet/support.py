"""Shared helpers of the agent-fleet tests: a scratch work root with a fleet configuration, a clock, a runner."""

import importlib
import io
import shutil
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from agent_fleet_lib import fleet_config, yaml_subset


def load(name):
    """Return the module `agent_fleet_skill.<name>`; imported by name because the package path is set at run time."""
    return importlib.import_module(f"agent_fleet_skill.{name}")


SCRIPTS_TOOL = Path(__file__).resolve().parents[2] / "skills" / "agent-fleet" / "scripts"
mail, mail_cli, inbox = load("mail"), load("mail_cli"), load("inbox")
entries, roles, tuis, fleet_agents_cli = load("entries"), load("roles"), load("tuis"), load("fleet_agents_cli")
wakes, duties = load("wakes"), load("duties")

ZONE = timezone(timedelta(hours=-5))
START = datetime(2026, 12, 27, 10, 0, 0, tzinfo=ZONE)
HEADER = "schema: 1\nkind: agent-fleet-config\nfleet: demo\n"
CONFIG = HEADER + """agents:
  Captain:
    purpose: Leads.
    tui: claude
    role: captain
  worker1:
    purpose: Builds.
    tui: claude
    role: builder
  worker2:
    purpose: Builds.
    tui: claude
    lane: crew
    role: builder
  worker3:
    purpose: Builds.
    tui: claude
    lane: crew
    role: builder
agent_types:
  source: DEFS
"""


def with_block(block, text=CONFIG):
    """Return the configuration `text` with `block` (top-level keys) placed before `agent_types`, the schema's last."""
    return text.replace("agent_types:", block + "agent_types:")


class FakeHerdr:
    """A stand-in for the live herdr seam: a real one needs a server, so a test says what herdr answers."""

    def __init__(self, rows=(), prompt=True, ready=True, sent="sent", check="ready", offline=True, renamed="renamed"):
        self.rows, self.calls = list(rows), []
        self.says = {"prompt": prompt, "ready": ready, "sent": sent, "check": check, "offline": offline,
                     "renamed": renamed}

    def agents(self):
        """Return the rows herdr lists."""
        return self.rows

    def at_prompt(self, pane):
        """Return whether the pane is at a shell prompt."""
        self.calls.append(("at_prompt", pane))
        return self.says["prompt"]

    def start(self, name, tui, pane, args, timeout_ms):
        """Record the start and return whether the agent got ready."""
        self.calls.append(("start", name, tui, pane, args, timeout_ms))
        return self.says["ready"]

    def send(self, name, text, external, *, exit_line=False, again=True):
        """Record the send and return its result; an exit send is recorded with its flags."""
        self.calls.append(("send", name, text, external, *((exit_line, again) if exit_line else ())))
        return self.says["sent"]

    def ready_to_exit(self, name):
        """Record the check and return what it found."""
        self.calls.append(("ready_to_exit", name))
        return self.says["check"]

    def rename(self, name):
        """Record the rename and return its result."""
        self.calls.append(("rename", name))
        return self.says["renamed"]

    def offline(self, name, pane):
        """Record the wait and return whether the pane went offline (a list answers one wait at a time)."""
        self.calls.append(("offline", name, pane))
        gone = self.says["offline"]
        return gone.pop(0) if isinstance(gone, list) else gone


def allow_start(*_given):
    """A seat-start check that allows every start, standing in for the budget and allocation modules."""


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


class FleetCase(unittest.TestCase):
    """A scratch work root with a fleet configuration, a clock the test moves, and a runner for `agent_mail`."""

    config_text = CONFIG

    def setUp(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp)
        self.dir = Path(tmp).resolve()
        (self.dir / "agents").mkdir()
        self.defs = self.dir / "defs"
        self.defs.mkdir()
        for name in {role["subagent"] for role in roles.shipped().values() if role["subagent"]}:
            (self.defs / f"{name}.md").write_text(f"---\nname: {name}\n---\n", encoding="utf-8")
        text = self.config_text.replace("DEFS", str(self.defs))
        (self.dir / "agents" / "fleet-config.yaml").write_text(text, encoding="utf-8")
        self.now = START
        self.tool_calls = []
        self.env = {"HOME": str(self.dir), "XDG_CONFIG_HOME": str(self.dir / "xdg"), "AGENT_WORK_ROOT": str(self.dir)}
        self.config = fleet_config.load(None, self.env, self.dir)

    def tick(self, **delta):
        """Move the clock forward."""
        self.now += timedelta(**delta)

    def entry(self, *argv, **kwargs):
        """Run `fleet_agents.py` with the fixed clock and return the run."""
        return self.call("entry", *argv, tool=fleet_agents_cli, **kwargs)

    def agent(self, *argv, rows=(), herdr=None, **kwargs):
        """Run `fleet_agents.py agent` against these herdr rows, or the given fake herdr."""
        return self.call("agent", *argv, tool=fleet_agents_cli, herdr=herdr or FakeHerdr(rows), **kwargs)

    def run_tool(self, script, argv, _environ):
        """Stand in for another tool's command line: record the call and print nothing."""
        self.tool_calls.append((script.name, argv))
        return {}

    def call(self, *argv, env=None, cwd=None, stdin=None, tool=mail_cli, herdr=None, **seams):
        """Run a tool's command line, `agent_mail.py` unless `tool` says otherwise, with the fixed clock.

        `seams` may give `pane_name`, `seat_start`, and `notional_gate`, each a stand-in for what the tool calls out to.
        """
        out, err = io.StringIO(), io.StringIO()
        process = mail_cli.Process(self.env if env is None else env, cwd or self.dir, lambda: self.now,
                                   stdin or io.StringIO(), seams.get("pane_name", lambda pane: None),
                                   lambda _environ: herdr,
                                   load("cli_run").Tools(seams.get("seat_start", allow_start), self.run_tool,
                                                         *[seams[key] for key in ("notional_gate",) if key in seams]))
        status = tool.main(list(argv), out, err, process)
        return Run(status, out.getvalue(), err.getvalue())

    def ok(self, *argv, **kwargs):
        """Run a command that must succeed and return the run."""
        run = self.call(*argv, **kwargs)
        self.assertEqual(run.status, 0, run.out)
        return run

    def send(self, to="worker1", text="hello", more=(), **kwargs):
        """Send a message from the captain and return the run."""
        return self.ok("send", to, "--text", text, "--from", "Captain", *more, **kwargs)

    def home(self, name="worker1"):
        """Return the inbox folder of an agent."""
        return inbox.locate(self.config, name).inbox
