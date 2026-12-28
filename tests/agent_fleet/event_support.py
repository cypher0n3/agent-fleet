"""Shared helpers of the event log and monitor state tests: a scratch work root, a state folder, and a runner."""

import importlib
import io
import shutil
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from agent_fleet_lib import fleet_config, yaml_subset

from . import support


def load(name):
    """Return the module `agent_fleet_skill.<name>`."""
    return importlib.import_module(f"agent_fleet_skill.{name}")


event_cli, event_writer, event_names = load("event_cli"), load("event_writer"), load("event_names")
monitor_state, acknowledge, state_paths = load("monitor_state"), load("acknowledge"), load("state_paths")

ZONE = timezone(timedelta(hours=-5))
START = datetime(2026, 12, 27, 10, 0, 0, tzinfo=ZONE)


class EventCase(unittest.TestCase):
    """A scratch work root with a fleet configuration, a state folder under it, and a clock the test moves."""

    def setUp(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp)
        self.dir = Path(tmp).resolve()
        (self.dir / "agents").mkdir()
        (self.dir / "agents" / "fleet-config.yaml").write_text(support.CONFIG, encoding="utf-8")
        self.now = START
        self.env = {"HOME": str(self.dir), "XDG_CONFIG_HOME": str(self.dir / "xdg"),
                    "XDG_STATE_HOME": str(self.dir / "state"), "AGENT_WORK_ROOT": str(self.dir)}
        self.config = fleet_config.load(None, self.env, self.dir)
        self.log = state_paths.event_log_file(self.env, "demo")
        self.state = state_paths.state_file(self.env, "demo")

    def tick(self, **delta):
        """Move the clock forward."""
        self.now += timedelta(**delta)

    def stamp(self):
        """Return the clock in the stored form."""
        return self.now.isoformat(timespec="seconds")

    def call(self, *argv, env=None, cwd=None, stdin=None):
        """Run the command line with the fixed clock and return the run."""
        out, err = io.StringIO(), io.StringIO()
        process = event_cli.Process(self.env if env is None else env, cwd or self.dir, lambda: self.now,
                                    stdin or io.StringIO())
        status = event_cli.main(list(argv), out, err, process)
        return support.Run(status, out.getvalue(), err.getvalue())

    def ok(self, *argv, **kwargs):
        """Run a command that must succeed and return the run."""
        run = self.call(*argv, **kwargs)
        self.assertEqual(run.status, 0, run.out)
        return run

    def events(self):
        """Return the entries of the event log, or none when it does not exist."""
        return yaml_subset.loads(self.log.read_text(encoding="utf-8"))["events"] if self.log.exists() else []

    def stored(self):
        """Return the body of the state file."""
        return monitor_state.load(self.state)

    def seed(self, change):
        """Start the state file and apply `change` as the daemon, which owns the wake and check keys."""
        monitor_state.update(self.state, "fleet_monitor", change, self.stamp())

    def wake(self, wake_id="w1", state="ambiguous", code="work_pending"):
        """Add an uncertain wake record; a `routine_duties` code makes it a duty wake."""
        record = {"actor": "captain@demo", "role": "captain", "reasons": [{"code": code, "subject": "t1"}],
                  "form": "inline", "file": None, "first_attempt_at": self.stamp(), "state": state}
        self.seed(lambda body: body["wakes"].update({wake_id: record}))

    def check(self, key="duty:quartermaster", wake_ids=("w1",), **fields):
        """Add a no-idle check record."""
        record = {"scope": "duty", "subject": "quartermaster", "state": "window_open", "wake_ids": list(wake_ids),
                  "miss_count": 0, "rung": "none", "card": "none", "wake_at": self.stamp(), **fields}
        self.seed(lambda body: body["checks"].update({key: record}))
