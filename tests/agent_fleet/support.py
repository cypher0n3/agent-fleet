"""Shared helpers of the agent-fleet tests: a scratch work root with a fleet configuration, a clock, a runner."""

import importlib
import io
import shutil
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from agent_fleet_lib import fleet_config

from ..run_support import Run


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

    def __init__(self, rows=(), spaces=(), **says):
        self.rows, self.spaces, self.calls = list(rows), list(spaces), []
        self.says = {"prompt": True, "ready": True, "sent": "sent", "check": "ready", "offline": True,
                     "renamed": "renamed", "home": True, **says}

    def agents(self):
        """Return the rows herdr lists."""
        return self.rows

    def workspaces(self):
        """Return the workspaces herdr lists."""
        return self.spaces

    def at_prompt(self, pane):
        """Return whether the pane is at a shell prompt."""
        self.calls.append(("at_prompt", pane))
        return self.says["prompt"]

    def enter_home(self, pane, home):
        """Record the move into the home and return whether the pane's folder is now the home."""
        self.calls.append(("enter_home", pane, str(home)))
        return self.says["home"]

    def start(self, name, tui, pane, args, timeout_ms):
        """Record the start and return whether the agent got ready."""
        self.calls.append(("start", name, tui, pane, args, timeout_ms))
        if self.says.get("start_error"):
            raise self.says["start_error"]
        return self.says["ready"]

    def send(self, name, text, external, *, exit_line=False, again=True):
        """Record the send and return its result; an exit send is recorded with its flags."""
        self.calls.append(("send", name, text, external, *((exit_line, again) if exit_line else ())))
        return self.says["sent"]

    def ready_to_exit(self, name, wait=0):
        """Record the check, with its wait when it has one, and return what it found."""
        self.calls.append(("ready_to_exit", name, *((wait,) if wait else ())))
        return self.says["check"]

    def screen(self, pane, source="recent-unwrapped"):
        """Return the lines the test scripted for the pane, one list for each read, the last one repeated."""
        self.calls.append(("screen", pane, source))
        found = self.says.get("screen", [[]])
        return list(found.pop(0) if len(found) > 1 else found[0])

    def tab_create(self, workspace, home, label):
        """Record the new tab and return its root pane and tab ids."""
        self.calls.append(("tab_create", workspace, str(home), label))
        return "w1:p9", "w1:t9"

    def rename(self, name):
        """Record the rename and return its result."""
        self.calls.append(("rename", name))
        return self.says["renamed"]

    def offline(self, name, pane, watch=None):
        """Record the wait and return whether the pane went offline (a list answers one wait at a time)."""
        self.calls.append(("offline", name, pane))
        if watch:
            watch()
        gone = self.says["offline"]
        return gone.pop(0) if isinstance(gone, list) else gone


def allow_start(*_given):
    """A seat-start check that allows every start, standing in for the budget and allocation modules."""
    return load("backend_start").Start()


def chooses(backend):
    """Return a seat-start check that allows every start on `backend`."""
    return lambda *_given: load("backend_start").Start(backend)


def warns(found):
    """Return a seat-start check that allows every start and warns with `found`."""
    return lambda *_given: load("backend_start").Start(warnings=tuple(found))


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
