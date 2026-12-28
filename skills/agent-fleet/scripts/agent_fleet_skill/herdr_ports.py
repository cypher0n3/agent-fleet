"""The daemon's real ports to herdr: the fleet reader through the herdr skill's runner, and the sender through
`herdr_send.py`.

Satisfies R-STATE-018 and docs/specs/agent-fleet.md#fleet-monitor-daemon (the captain's seat state, input box and
compacting state come from herdr; a send is `herdr_send.py prompt` with `--external-caller`, `--no-handoff`, and
`--wait 0`, and its report's `outcome`, `reason`, `retryable`, `stop`, `kept`, `message_id` and exit status decide
what the daemon does, never its wording), R-FLEET-005 (liveness comes from `herdr agent list` on every tick, never
a cache), and the startup and recovery sweep (`herdr_send.py pending drop --target NAME --from fleet-monitor@FLEET`).

The herdr skill is found with `require_skill`. Its runner gives `agent list` rows with `name`, `pane_id`, `agent`,
`cwd`, and `workspace_id`, and `agent get` gives `agent_status` and `interactive_ready`; the input box is read from the
visible screen with the skill's profiles and `detect.classify`, which names a refusal in its error code. The herdr
skill reads no compacting sign, so `Observation.compacting` stays False here.
"""

from __future__ import annotations

import hashlib
import importlib
import subprocess
import sys
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from types import ModuleType

from agent_fleet_lib import yaml_subset
from agent_fleet_lib.errors import FleetError
from agent_fleet_lib.fleet_config import FleetConfig
from agent_fleet_lib.skill_loader import require_skill

from . import inbox, wakes
from .daemon_ports import HerdrDown, Observation, SendReport

STATUS = {"idle": "ready", "done": "ready", "working": "working", "blocked": "blocked"}
DRAFT = ("typed_text",)
Run = Callable[[list[str], str | None, Mapping[str, str]], tuple[int, str]]


@dataclass(frozen=True)
class Kit:
    """The parts of the herdr skill's library the reader uses."""

    runner: ModuleType
    detect: ModuleType
    profiles: ModuleType


def load_kit(tool_file: str | Path | None = None) -> tuple[Kit, Path]:
    """Find the herdr skill from the tool's own location; return its library and its scripts folder."""
    scripts = require_skill("herdr", tool_file)
    return Kit(*(importlib.import_module(f"herdr_lib.{name}") for name in ("runner", "detect", "profiles"))), scripts


def system_run(argv: list[str], text: str | None, environ: Mapping[str, str]) -> tuple[int, str]:
    """Run a command, feeding it `text` on standard input, and return its exit status and standard output."""
    done = subprocess.run(argv, input=text, capture_output=True, text=True, check=False, env=dict(environ))
    return done.returncode, done.stdout


class HerdrFleetReader:
    """Reads each captain's seat from herdr: its state, input box, and whether it exists."""

    def __init__(self, kit: Kit, environ: Mapping[str, str]) -> None:
        self.kit, self.runner = kit, kit.runner.HerdrRunner(environ)

    def read(self, captains: tuple[str, ...]) -> dict[str, Observation | None]:
        """Return an observation for each captain, or None for one that herdr does not list by that name."""
        try:
            rows = self.kit.runner.list_agents(self.runner)
            seen: dict[str, Observation | None] = {}
            for captain in captains:
                row = next((item for item in rows if str(item.get("name", "")).casefold() == captain.casefold()),
                           None)
                seen[captain] = None if row is None else self._observe(row)
        except FleetError as error:
            raise HerdrDown(error.message) from error
        return seen

    def _observe(self, row: dict) -> Observation:
        pane = row["pane_id"]
        agent = self.kit.runner.get_agent(self.runner, pane)
        state = STATUS.get(agent.get("agent_status"), "unknown")
        if state in ("blocked", "unknown") or agent.get("interactive_ready") is False:
            return Observation("blocked" if state == "blocked" else "unknown")
        profile = self.kit.profiles.profile_for(row.get("agent"), None)
        if profile is None:
            return Observation(state, "unverified", "no_profile")
        faint = bool(profile.faint_is_suggestion)
        argv = ["pane", "read", pane, "--source", "visible", *(["--ansi"] if faint else [])]
        screen = self.kit.detect.screen_lines(self.runner.read_text(argv), faint)
        try:
            self.kit.detect.classify(screen, profile)
        except FleetError as error:
            if error.code in DRAFT:
                return Observation(state, "draft", draft_hash=hashlib.sha256(
                    "\n".join(map(str, screen)).encode("utf-8")).hexdigest())
            return Observation(state, "unverified", "no_frame")
        return Observation(state)


class HerdrSender:
    """Sends a wake through `herdr_send.py` and drops what the daemon left saved."""

    def __init__(self, scripts: Path, environ: Mapping[str, str], fleet: str, config: FleetConfig,
                 run: Run = system_run) -> None:
        self.script = str(scripts / "herdr_send.py")
        self.environ, self.fleet, self.config, self.run = environ, fleet, config, run
        self.sender = f"fleet-monitor@{fleet}"

    def _compose(self, captain: str, reasons: list[dict], moment: datetime, retry_id: str | None,
                 reminder: str) -> wakes.Composed:
        key = self.config.entry_key(captain) or captain
        draft = wakes.Draft(reasons, reminder and reminder + "\n", wakes.INLINE_LIMIT)
        paths = inbox.ensure(self.config, key, False, [])
        composed = wakes.compose(paths, moment, "fleet-monitor", f"{key.lower()}@{self.fleet}", draft)
        if retry_id is None or composed.form == "file":
            return composed
        tokens = ", ".join(wakes.token(item) for item in reasons)
        return wakes.Composed(retry_id, "inline", None, f"WAKE: {tokens}\nWake id: {retry_id}\n{draft.text}", reasons)

    def _prompt(self, target: str, text: str) -> tuple[int, dict | None]:
        argv = [sys.executable, self.script, "prompt", target, "-", "--from", self.sender, "--external-caller",
                "--no-handoff", "--wait", "0"]
        status, out = self.run(argv, text, self.environ)
        try:
            report = yaml_subset.loads(out)
        except yaml_subset.YamlError:
            report = None
        return status, report if isinstance(report, dict) and "outcome" in report else None

    def notify(self, admiral: str, text: str) -> str | None:
        """Send an admiral a note; return None when it was sent, else the outcome the send ended with."""
        _, report = self._prompt(admiral, text)
        return None if report is not None and report["outcome"] == "sent" else (
            "herdr_error" if report is None else str(report["outcome"]))

    def send(self, captain: str, reasons: list[dict], moment: datetime, retry_id: str | None = None,
             reminder: str = "") -> SendReport:
        """Compose the wake, send it, and turn the report into a `SendReport`."""
        composed = self._compose(captain, reasons, moment, retry_id, reminder)
        status, report = self._prompt(captain, composed.text)
        if report is None:
            return SendReport("herdr_error", composed, exit_code=status)
        reason = report.get("reason")
        return SendReport(str(report["outcome"]), composed, reason if isinstance(reason, str) else None,
                          report.get("retryable") is True, report.get("stop") is True, report.get("kept") is True,
                          status)

    def sweep(self, captain: str) -> None:
        """Drop the messages this daemon left saved for the captain; a failure is left for the next tick."""
        self.run([sys.executable, self.script, "pending", "drop", "--target", captain, "--from", self.sender],
                 None, self.environ)
