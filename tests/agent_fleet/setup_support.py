"""Helpers of the setup check tests: a scripted host (commands and answers), and a runner of the check."""

import io
import json
from datetime import datetime, timezone

from agent_fleet_lib import yaml_subset

from .support import FleetCase, load

cli_run, setup_cli, setup_probe = load("cli_run"), load("setup_cli"), load("setup_probe")
setup_check, setup_context = load("setup_check"), load("setup_context")


class FakeHost:
    """A stand-in for the host: it says which commands exist and what each command prints.

    The real host has herdr, systemd, and launchd (or not), and answers by the machine the test runs on; a test
    must say what each one answers.
    """

    def __init__(self, found=("herdr", "systemctl", "systemd-analyze", "claude"), system="Linux", answers=None):
        self.found, self.system, self.answers, self.calls = set(found), system, dict(answers or {}), []
        self.now = datetime(2026, 12, 27, 10, 0, tzinfo=timezone.utc)

    def run(self, argv, limit, _environ):
        """Record the call and return the scripted outcome, or a failure."""
        self.calls.append((argv, limit))
        return self.answers.get(" ".join(argv), setup_probe.Outcome(1, "not scripted"))

    def find(self, command, _environ):
        """Return a path for the commands this host has."""
        return f"/bin/{command}" if command in self.found else None

    @property
    def host(self):
        """The seams as the check takes them."""
        return setup_probe.Host(self.run, self.find, lambda: self.system, lambda: self.now)


def herdr_answer(agents=(), spaces=()):
    """Return the answers of `herdr agent list` and `herdr workspace list`."""
    return {"herdr agent list": setup_probe.Outcome(0, json.dumps({"result": {"agents": list(agents)}})),
            "herdr workspace list": setup_probe.Outcome(0, json.dumps({"result": {"workspaces": list(spaces)}}))}


def ok(text=""):
    """Return a command that succeeded."""
    return setup_probe.Outcome(0, text)


class Report:
    """What one check printed: its status, the YAML document, and the error block after it."""

    def __init__(self, status, out, err):
        self.status, self.out, self.err = status, out, err
        lines = out.splitlines(keepends=True)
        cut = next((index for index, line in enumerate(lines) if line.startswith(("error: [", "Summary: "))),
                   len(lines))
        self.text, self.block = "".join(lines[:cut]), [line.rstrip("\n") for line in lines[cut:]]

    @property
    def doc(self):
        """The YAML document."""
        return yaml_subset.loads(self.text)

    def items(self, area=None):
        """The listed items, of one area when given."""
        return [found for found in self.doc.get("items", []) if area in (None, found["area"])]

    def one(self, item_id):
        """Return the one listed item with this id."""
        found = [entry for entry in self.items() if entry["id"] == item_id]
        assert len(found) == 1, (item_id, [entry["id"] for entry in self.items()])
        return found[0]

    def status_of(self, item_id):
        """Return the status of the listed item with this id."""
        return self.one(item_id)["status"]


class SetupCase(FleetCase):
    """A scratch work root with a fleet configuration, and a runner of the setup check against a scripted host."""

    def setUp(self):
        super().setUp()
        self.fake = self.ctx = self.document = None

    def check(self, *argv, fake=None, env=None, cwd=None):
        """Run the check with these switches against the scripted host and return the report."""
        fake = fake or FakeHost(answers=herdr_answer())
        self.fake = fake
        out, err = io.StringIO(), io.StringIO()
        process = cli_run.Process(self.env if env is None else env, cwd or self.dir, lambda: self.now,
                                  io.StringIO(), lambda pane: None, lambda _environ: None)
        status = setup_cli.main(list(argv), out, err, process, fake.host)
        return Report(status, out.getvalue(), err.getvalue())

    def write_config(self, text):
        """Replace the tracked configuration."""
        (self.dir / "agents" / "fleet-config.yaml").write_text(text.replace("DEFS", str(self.defs)), encoding="utf-8")

    def items(self, dry_run=False, fake=None, env=None, flag=None, fleet=None, skills_root=None):
        """Run the check in process and return every item by id; the context stays in `self.ctx`."""
        fake = fake or FakeHost(answers=herdr_answer())
        self.fake, environ, notes = fake, self.env if env is None else env, []
        config, error, refused = setup_check.load(flag, fleet, environ, self.dir, notes, dry_run)
        self.ctx = setup_context.Context(config, environ, fake.host, dry_run, notes,
                                         *([skills_root] if skills_root else []))
        self.document, found = setup_check.check(self.ctx, flag, error, refused, True)
        ids = [entry["id"] for entry in found]
        assert len(ids) == len(set(ids)), ids
        return {entry["id"]: entry for entry in found}
