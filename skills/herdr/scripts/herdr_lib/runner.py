"""Running the `herdr` command line: the one seam between this skill and a herdr server.

Satisfies R-IMPL-005 (a test runs a fake of the herdr command line, never a server), R-STATE-016 (a failed herdr
command is the outcome `herdr_error`), R-FLEET-005 (liveness comes from `herdr agent list`, never a cache).
Control commands print JSON, which this module reads; it prints none.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from collections.abc import Mapping

from agent_fleet_lib.errors import FleetError

from .outcomes import refuse


class HerdrRunner:
    """Run herdr commands and return what they print."""

    def __init__(self, environ: Mapping[str, str] | None = None) -> None:
        self.environ = dict(environ) if environ is not None else None

    def _exec(self, argv: list[str]) -> str:
        path = (self.environ or {}).get("PATH")
        herdr = shutil.which("herdr", path=path)
        if not herdr:
            raise refuse("herdr_error", "herdr is not on the PATH")
        try:
            done = subprocess.run([herdr, *argv], capture_output=True, text=True, check=False, env=self.environ)
        except (OSError, subprocess.SubprocessError) as error:
            raise refuse("herdr_error", f"failed to run herdr: {error}") from error
        if done.returncode:
            raise refuse("herdr_error", done.stderr.strip() or done.stdout.strip() or "the herdr command failed")
        return done.stdout

    def run(self, argv: list[str]) -> dict:
        """Run a control command and return its parsed JSON result."""
        text = self._exec(argv)
        try:
            result = json.loads(text)
        except ValueError as error:
            raise refuse("herdr_error", f"herdr printed text that is not JSON: {error}") from error
        if not isinstance(result, dict):
            raise refuse("herdr_error", "herdr printed JSON that is not an object")
        return result

    def read_text(self, argv: list[str]) -> str:
        """Run a command that prints plain text, such as `pane read`, and return it."""
        return self._exec(argv)

    def send(self, argv: list[str]) -> None:
        """Run a command whose output is not read; only its exit status counts."""
        self._exec(argv)


def list_agents(runner: HerdrRunner) -> list[dict]:
    """Return the live agents from `herdr agent list`."""
    return _result(runner, ["agent", "list"]).get("agents", [])


def list_workspaces(runner: HerdrRunner) -> list[dict]:
    """Return the workspaces from `herdr workspace list`, which herdr gives as a list or under `workspaces`."""
    result = _result(runner, ["workspace", "list"])
    return result.get("workspaces", [])


def get_agent(runner: HerdrRunner, pane_id: str) -> dict:
    """Return `herdr agent get` for the pane, or raise `herdr_error` when it holds no agent data."""
    agent = _result(runner, ["agent", "get", pane_id]).get("agent")
    if not agent:
        raise refuse("herdr_error", "herdr returned no agent data")
    return agent


def _result(runner: HerdrRunner, argv: list[str]) -> dict:
    result = runner.run(argv).get("result", {})
    if not isinstance(result, dict):
        raise FleetError("herdr_error", f"herdr {' '.join(argv)} returned an unexpected result", subject=argv)
    return result
