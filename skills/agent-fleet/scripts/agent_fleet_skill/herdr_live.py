"""The live herdr seam of the agent tool: list, process info, start, and the safe send, through the herdr skill.

Satisfies R-FLEET-005 (liveness comes from herdr, never a cache) and the rule that all input goes through
`herdr_send.py`. The herdr skill is found with `require_skill("herdr")`; its `herdr_lib.runner` runs the `herdr`
command line. A test replaces this class with a fake, because a live herdr needs a server.
"""

from __future__ import annotations

import importlib
import subprocess
import sys
from collections.abc import Mapping

from agent_fleet_lib import yaml_subset
from agent_fleet_lib.errors import FleetError
from agent_fleet_lib.skill_loader import require_skill

NOT_READY = "agent_not_ready"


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

    def send(self, name: str, text: str, external: bool) -> str:
        """Send a line through `herdr_send.py prompt` without a handoff; return its `result` (`sent` is delivery)."""
        command = [sys.executable, str(self.folder / "herdr_send.py"), "prompt", name, "--text", text,
                   "--no-handoff", "--again"]
        if external:
            command += ["--external-caller", "--from", "fleet-agents"]
        done = subprocess.run(command, capture_output=True, text=True, check=False, env=dict(self.environ))
        try:
            return str(yaml_subset.loads(done.stdout).get("result", "failed"))
        except (yaml_subset.YamlError, AttributeError):
            return "failed"
