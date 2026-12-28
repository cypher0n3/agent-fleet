"""Shared fakes for the herdr tests: a fake of the herdr command line, a clock, and a ready-made context.

Satisfies R-IMPL-005 (tests run a fake of the herdr command line and the clock, never a server or a real wait).
"""

from __future__ import annotations

import argparse
import contextlib
import io
import random
import tempfile
import unittest
from pathlib import Path

from herdr_lib.context import Context
from agent_fleet_lib.errors import FleetError

FIXTURES = Path(__file__).resolve().parent / "fixtures"
EPOCH = 1_800_000_000.0


def fixture(name: str) -> str:
    """Return the text of a captured screen."""
    return (FIXTURES / name).read_text(encoding="utf-8")


def agent(pane: str = "w1:p2", name: str = "worker", kind: str = "claude", status: str = "idle", seq: int = 1,
          **extra: object) -> dict:
    """Return one `herdr agent list` row."""
    return {"pane_id": pane, "name": name, "agent": kind, "agent_status": status, "interactive_ready": True,
            "state_change_seq": seq, "workspace_id": pane.split(":")[0], **extra}


class FakeClock:
    """A clock that only moves when something sleeps."""

    def __init__(self) -> None:
        self.now = EPOCH
        self.sleeps: list[float] = []

    def time(self) -> float:
        """Return the current fake time."""
        return self.now

    def sleep(self, seconds: float) -> None:
        """Move the clock on without waiting."""
        self.sleeps.append(seconds)
        self.now += seconds


class FakeHerdr:
    """The herdr command line, answering from a list of agents and a queue of screens for each pane."""

    dialog = "Allow this command?\n  1. Yes\n  2. No"

    def __init__(self, agents: list[dict] | None = None, screens: dict[str, list[str]] | None = None) -> None:
        self.agents = agents if agents is not None else [agent()]
        self.screens = {pane: list(items) for pane, items in (screens or {}).items()}
        self.workspaces = [{"workspace_id": "w1", "label": "Demo"}]
        self.sent: list[list[str]] = []
        self.reads: list[list[str]] = []
        self.fail: dict[str, str] = {}
        self.agent_get_hook = None

    def _check(self, argv: list[str]) -> None:
        for prefix, message in self.fail.items():
            if " ".join(argv).startswith(prefix):
                raise FleetError("herdr_error", message)

    def run(self, argv: list[str]) -> dict:
        """Answer a control command with its parsed JSON."""
        self._check(argv)
        if argv[:2] == ["agent", "list"]:
            return {"result": {"agents": self.agents}}
        if argv[:2] == ["workspace", "list"]:
            return {"result": {"workspaces": self.workspaces}}
        if argv[:2] == ["agent", "get"]:
            found = next((row for row in self.agents if row["pane_id"] == argv[2]), None)
            if self.agent_get_hook:
                self.agent_get_hook(found)
            return {"result": {"agent": found}} if found else {"result": {}}
        raise AssertionError(f"unexpected herdr command {argv}")

    def read_text(self, argv: list[str]) -> str:
        """Answer a command that prints text: a screen read or an agent read."""
        self._check(argv)
        self.reads.append(argv)
        if argv[0] == "agent":
            return self.dialog
        queue = self.screens.get(argv[2], [""])
        return queue.pop(0) if len(queue) > 1 else queue[0]

    def send(self, argv: list[str]) -> None:
        """Record a command that sends."""
        self._check(argv)
        self.sent.append(argv)


class HerdrCase(unittest.TestCase):
    """A test case with a state folder, a fake herdr, a fake clock, and a context."""

    def setUp(self) -> None:
        stack = contextlib.ExitStack()
        self.addCleanup(stack.close)
        self.root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        self.state = self.root / "state"
        self.clock = FakeClock()
        self.herdr = FakeHerdr(screens={"w1:p2": [fixture("claude_empty.ansi")]})
        self.spawned: list[list[str]] = []
        self.environ = {"HERDR_ENV": "1", "HERDR_PANE_ID": "w1:p1", "HERDR_WORKSPACE_ID": "w1",
                        "HERDR_SEND_STATE_DIR": str(self.state), "HOME": str(self.root)}
        self.ctx = self.make_context()

    def make_context(self, **changes: object) -> Context:
        """Return a context over the fakes; `changes` replace its fields."""
        fields: dict = {"environ": self.environ, "cwd": self.root, "runner": self.herdr, "stdin": io.StringIO(""),
                        "clock": self.clock.time, "sleep": self.clock.sleep, "rng": random.Random(7),
                        "spawn": lambda argv, log: self.spawned.append(argv)}
        fields.update(changes)
        return Context(**fields)

    def set_screen(self, name: str, pane: str = "w1:p2") -> None:
        """Make the pane show the captured screen `name`."""
        self.herdr.screens[pane] = [fixture(name)]


FLEET_CONFIG = """schema: 1
kind: agent-fleet-config
fleet: demo
agent_types:
  source: {types}
agents:
  Worker:
    purpose: Builds.
    kind: claude
    role: builder
    type: builder
  Captain:
    purpose: Leads.
    kind: claude
    type: leader
"""


def write_fleet(case: HerdrCase, home: str = "Worker") -> None:
    """Write a fleet of two agents under the case's folder and make the context run from `home`'s folder."""
    agents = case.root / "agents"
    for name in ("Worker", "Captain"):
        (agents / name).mkdir(parents=True, exist_ok=True)
    types = case.root / "agent_sources"
    types.mkdir(exist_ok=True)
    for name in ("builder", "leader"):
        (types / f"{name}.md").write_text(f"---\nname: {name}\n---\n", encoding="utf-8")
    (agents / "fleet-config.yaml").write_text(FLEET_CONFIG.format(types=types), encoding="utf-8")
    case.ctx = case.make_context(cwd=agents / home)


def prompt_args(**changes: object):
    """Return the namespace of a `prompt` call, with every switch present."""
    base = {"target": "worker", "text": "Please review the change carefully.", "file": None, "stdin": None,
            "from_": "captain@demo", "reply": False, "no_header": False, "external_caller": False, "tui": None,
            "expect_tui": None, "disable_working": False, "raw_fallback": False, "wait": None, "interval": None,
            "no_handoff": False, "again": False, "dry_run": False, "config": None, "fleet": None, "pane": None,
            "all": False, "ids": None, "action": None}
    base.update(changes)
    return argparse.Namespace(**base)
