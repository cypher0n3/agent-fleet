"""The live herdr seam of the agent tool: list, process info, start, and the safe send, through the herdr skill.

Satisfies R-FLEET-005 (liveness comes from herdr, never a cache) and the rule that all input goes through
`herdr_send.py`. The herdr skill is found with `require_skill("herdr")`; its `herdr_lib.runner` runs the `herdr`
command line. A test replaces this class with a fake, because a live herdr needs a server.
"""

from __future__ import annotations

import importlib
import shlex
import subprocess
import sys
import time
from collections.abc import Callable, Mapping
from pathlib import Path

from agent_fleet_lib import yaml_subset
from agent_fleet_lib.errors import FleetError
from agent_fleet_lib.skill_loader import require_skill

NOT_READY = "agent_not_ready"
EXIT_TRIES = 30
EXIT_PAUSE = 1.0
SCREEN_LINES = 200
HOME_TRIES = 10
HOME_PAUSE = 0.3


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

    def workspaces(self) -> list[dict]:
        """Return herdr's workspace rows, each with its id and label."""
        return list(self.runner.list_workspaces(self.herdr))

    def at_prompt(self, pane: str) -> bool | None:
        """Return whether the pane is at a shell prompt (`shell_pid` equals `foreground_process_group_id`), or None."""
        info = self.info(pane)
        shell, foreground = info.get("shell_pid"), info.get("foreground_process_group_id")
        return None if shell is None or foreground is None else shell == foreground

    def info(self, pane: str) -> dict:
        """Return herdr's `process_info` of the pane (`shell_pid`, `foreground_process_group_id`, the processes)."""
        found = self.herdr.run(["pane", "process-info", "--pane", pane]).get("result", {}).get("process_info")
        return found if isinstance(found, dict) else {}

    def _folder(self, pane: str) -> Path | None:
        """Return the working folder of the pane's foreground process, resolved, or None when herdr gives none."""
        info = self.info(pane)
        group = info.get("foreground_process_group_id")
        found = [item.get("cwd") for item in info.get("foreground_processes") or []
                 if isinstance(item, dict) and item.get("pid") == group and item.get("cwd")]
        return Path(str(found[0])).resolve() if found else None

    def enter_home(self, pane: str, home: Path) -> bool:
        """Make the pane's folder `home` (`herdr pane run PANE 'cd HOME'`), and return whether herdr then reports it."""
        if self._folder(pane) == home.resolve():
            return True
        self.herdr.run(["pane", "run", pane, f"cd {shlex.quote(str(home))}"])
        for attempt in range(HOME_TRIES):
            if attempt:
                time.sleep(HOME_PAUSE)
            if self._folder(pane) == home.resolve():
                return True
        return False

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

    def ready_to_exit(self, name: str, wait: int = 0) -> str:
        """Return `ready` when the agent is idle or done, its input box is empty, and no dialog shows; else why not.

        `wait` seconds are given for a working agent to finish its turn; nothing interrupts it.
        """
        return self._herdr_send(["check", name, "--wait", str(wait), "--disable-working"])

    def screen(self, pane: str, source: str = "recent-unwrapped") -> list[str]:
        """Return the lines of the pane's terminal (`recent-unwrapped` by default, or `visible`)."""
        return self.herdr.read_text(["pane", "read", pane, "--source", source, "--lines", str(SCREEN_LINES)]
                                    ).splitlines()

    def tab_create(self, workspace: str, home: Path, label: str) -> tuple[str, str]:
        """Create a tab in the workspace whose shell starts in `home`; return its root pane id and its tab id."""
        found = self.herdr.run(["tab", "create", "--workspace", workspace, "--cwd", str(home), "--label", label])
        result = found.get("result", {})
        return str(result["root_pane"]["pane_id"]), str(result["tab"]["tab_id"])

    def rename(self, name: str) -> str:
        """Name the agent with `herdr agent rename` (a TUI with no `naming`); return `renamed` or `failed`."""
        try:
            self.herdr.run(["agent", "rename", name, name])
        except FleetError:
            return "failed"
        return "renamed"

    def offline(self, name: str, pane: str, watch: Callable[[], None] | None = None) -> bool:
        """Wait up to the exit-clear bound for the pane to be at a shell prompt and herdr to release the name.

        `watch` runs on every poll and may raise to stop the wait.
        """
        for attempt in range(EXIT_TRIES):
            if attempt:
                time.sleep(EXIT_PAUSE)
            if watch:
                watch()
            if self.at_prompt(pane) is True and not any(
                    str(row.get("name") or "").lower() == name.lower() for row in self.agents()):
                return True
        return False
