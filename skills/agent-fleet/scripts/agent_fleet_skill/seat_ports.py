"""The seat watcher's real ports: herdr's listings and its event stream, and the list writer.

Satisfies docs/specs/agent-fleet.md#tooling-placement (the watcher subscribes through the herdr skill's event-stream
client, `herdr_lib/events.py`, and diffs `herdr agent list`; a failed listing is herdr unreachable and a failed
subscription or stream is a dropped stream, and neither stops the watcher) and docs/specs/state-machines-agent-fleet.md
(the watcher's degraded states).

Shapes checked against herdr 0.9.5: `agent list` rows hold `name`, `pane_id`, `workspace_id`, `agent`,
`agent_status`, `interactive_ready`, `agent_session`, and `terminal_title`; `pane list` rows hold `pane_id`;
`pane process-info --pane ID` gives `result.process_info` with `foreground_process_group_id` and `shell_pid`; an event
is `{event: <kind with underscores>, data: {type, ...}}` whose data holds `pane_id` and `workspace_id`, and
`pane_agent_detected` adds `released` and `final_status`.
"""

from __future__ import annotations

import importlib
from collections.abc import Mapping
from pathlib import Path
from types import ModuleType

from agent_fleet_lib.errors import FleetError

from .daemon_ports import HerdrDown
from .herdr_ports import Kit, load_kit


class StreamDown(Exception):
    """The event subscription could not start, or the stream failed."""


class HerdrStream:
    """An open event subscription whose failure is a `StreamDown`."""

    def __init__(self, stream: object) -> None:
        self.stream = stream

    def next(self, timeout: float) -> dict | None:
        """Return the next event, or None when none comes within `timeout` seconds."""
        try:
            return self.stream.next(timeout)
        except FleetError as error:
            raise StreamDown(error.message) from error

    def close(self) -> None:
        """Close the subscription."""
        self.stream.close()


class HerdrSeats:
    """What the watcher asks of herdr: the agent listing, the pane listing, and an event subscription."""

    def __init__(self, kit: Kit, events: ModuleType, environ: Mapping[str, str]) -> None:
        self.kit, self.events, self.environ = kit, events, environ
        self.runner = kit.runner.HerdrRunner(environ)

    def agents(self) -> list[dict]:
        """Return the rows of `herdr agent list`."""
        try:
            return self.kit.runner.list_agents(self.runner)
        except FleetError as error:
            raise HerdrDown(error.message) from error

    def panes(self) -> set[str]:
        """Return the ids of the panes `herdr pane list` shows."""
        try:
            return {row["pane_id"] for row in self.runner.run(["pane", "list"])["result"]["panes"]}
        except (FleetError, KeyError, TypeError) as error:
            raise HerdrDown(str(error)) from error

    def process(self, pane: str) -> str | None:
        """Return `shell` when the pane's foreground process group is its shell, else `other`; None when unreadable."""
        try:
            info = self.runner.run(["pane", "process-info", "--pane", pane])["result"]["process_info"]
            return "shell" if info["foreground_process_group_id"] == info["shell_pid"] else "other"
        except (FleetError, KeyError, TypeError):
            return None

    def screen(self, pane: str) -> str | None:
        """Return the visible screen of the pane, or None when it cannot be read."""
        try:
            return self.runner.read_text(["pane", "read", pane, "--source", "visible"])
        except FleetError:
            return None

    def subscribe(self) -> HerdrStream:
        """Subscribe to the seat events; a failure is a `StreamDown`."""
        home = Path(self.environ.get("HOME", "").strip() or Path.home())
        try:
            return HerdrStream(self.events.subscribe(self.events.socket_path(self.environ, home)))
        except FleetError as error:
            raise StreamDown(error.message) from error


def load_events(tool_file: str | Path | None = None) -> tuple[Kit, ModuleType]:
    """Find the herdr skill from the tool's own location; return its runner kit and its event-stream module."""
    kit, _scripts = load_kit(tool_file)
    return kit, importlib.import_module("herdr_lib.events")
