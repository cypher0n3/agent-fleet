"""The live herdr seam of the agent tool: list, process info, start, and the safe send, through the herdr skill.

Satisfies R-FLEET-005 (liveness comes from herdr, never a cache) and the rule that all input goes through
`herdr_send.py`. The herdr skill is found with `require_skill("herdr")`; its `herdr_lib.runner` runs the `herdr`
command line. A test replaces this class with a fake, because a live herdr needs a server.
"""

from __future__ import annotations

import importlib
import subprocess
import sys
import time
from collections.abc import Mapping

from agent_fleet_lib import yaml_subset
from agent_fleet_lib.errors import FleetError
from agent_fleet_lib.skill_loader import require_skill

NOT_READY = "agent_not_ready"
EXIT_TRIES = 30
EXIT_PAUSE = 1.0


class Live:
    """What the tool asks herdr; every answer is read fresh."""

    def __init__(self, environ: Mapping[str, str]) -> None:
        self.environ = environ
        self.folder = require_skill("herdr")
        self.runner = importlib.import_module("herdr_lib.runner")
        self.herdr = self.runner.HerdrRunner()

    def agents(self) -> list[dict]:
        """Return herdr's agent list rows (`name`, `agent`, `cwd`, `pane_id`)."""
        return list(self.runner.list_agents(self.herdr))

    def at_prompt(self, pane: str) -> bool | None:
        """Return whether the pane is at a shell prompt (`shell_pid` equals `foreground_process_group_id`), or None."""
        info = self.herdr.run(["pane", "process-info", "--pane", pane]).get("result", {})
        shell, foreground = info.get("shell_pid"), info.get("foreground_process_group_id")
        return None if shell is None or foreground is None else shell == foreground

    def start(self, name: str, tui: str, pane: str, args: list[str], timeout_ms: int) -> bool:
        """Start the agent; return True when it is ready, False for `agent_not_ready`, else raise the herdr error."""
        argv = ["agent", "start", name, "--kind", tui, "--pane", pane, "--timeout", str(timeout_ms)]
        try:
            self.herdr.run([*argv, "--", *args] if args else argv)
        except FleetError as error:
            if NOT_READY in f"{error.code} {error.message}":
                return False
            raise
        return True

    def _herdr_send(self, command: list[str]) -> str:
        done = subprocess.run([sys.executable, str(self.folder / "herdr_send.py"), *command], capture_output=True,
                              text=True, check=False, env=dict(self.environ))
        try:
            return str(yaml_subset.loads(done.stdout).get("result", "failed"))
        except (yaml_subset.YamlError, AttributeError):
            return "failed"

    def send(self, name: str, text: str, external: bool, *, exit_line: bool = False, again: bool = True) -> str:
        """Send a line through `herdr_send.py prompt` without a handoff; return its `result` (`sent` is delivery).

        The exit line also passes `--wait 0 --disable-working`; `again` lets a repeated line be typed.
        """
        command = ["prompt", name, "--text", text, "--no-handoff", *(["--again"] if again else []),
                   *(["--wait", "0", "--disable-working"] if exit_line else [])]
        return self._herdr_send(command + (["--external-caller", "--from", "fleet-agents"] if external else []))

    def ready_to_exit(self, name: str) -> str:
        """Return `ready` when the agent is idle or done, its input box is empty, and no dialog shows; else why not."""
        return self._herdr_send(["check", name, "--wait", "0", "--disable-working"])

    def rename(self, name: str) -> str:
        """Name the agent with `herdr agent rename` (a TUI with no `naming`); return `renamed` or `failed`."""
        try:
            self.herdr.run(["agent", "rename", name, name])
        except FleetError:
            return "failed"
        return "renamed"

    def offline(self, name: str, pane: str) -> bool:
        """Wait up to the exit-clear bound for the pane to be at a shell prompt and herdr to release the name."""
        for attempt in range(EXIT_TRIES):
            if attempt:
                time.sleep(EXIT_PAUSE)
            if self.at_prompt(pane) is True and not any(
                    str(row.get("name") or "").lower() == name.lower() for row in self.agents()):
                return True
        return False
