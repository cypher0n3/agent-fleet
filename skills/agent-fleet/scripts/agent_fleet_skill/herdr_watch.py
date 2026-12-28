"""The hang watch's real port: what herdr shows of a captain's watched seats, and the TUI kinds' stall settings.

Satisfies docs/specs/agent-fleet.md#fleet-monitor-daemon (the hang watch tracks the non-captain agents of the captain's
`worker_workspace_id` by name, reads each pane's output tail, and falls back to a pane herdr still lists but shows no
agent for, kept only while the pane's foreground process group is not its shell, by `herdr pane process-info`).

Shapes checked against herdr 0.9.5: `agent list` rows hold `name`, `pane_id`, `agent`, `agent_status`, and
`workspace_id`; `pane list` rows hold the same without `name`, and without `agent` for a pane with no agent;
`pane process-info --pane ID` gives `result.process_info` with `foreground_process_group_id` and `shell_pid`; and
`pane read ID --source recent-unwrapped --lines N` prints the tail.

The watch list is `watch_list`: `listed` reads the file and `drop` runs `fleet-monitor-policy watch remove`. A listed
`pane:<id>` entry is looked up by its pane id and appears in the scan under that entry.
"""

from __future__ import annotations

import re
from collections.abc import Collection, Mapping
from typing import Protocol

from agent_fleet_lib.errors import FleetError

from .daemon_ports import HerdrDown
from .hang_watch import Kind, Scan, Sighting
from .watch_list import PREFIX
from .herdr_ports import Kit

TAIL_LINES = "50"


class Lists(Protocol):
    """The hang watch list: what a captain lists, and the writer that removes an entry."""

    def read(self, captain: str) -> list[str]:
        """Return the captain's entries."""

    def remove(self, captain: str, entry: str) -> str | None:
        """Remove an entry; return None when done, else the error text."""


def kind_of(settings: Mapping | None) -> Kind:
    """Return the stall settings of one configured TUI: `verified`, `stall_ignore` and `blocked_pattern`."""
    settings = settings or {}
    try:
        ignore = tuple(re.compile(text) for text in settings.get("stall_ignore", ()))
        blocked = re.compile(settings["blocked_pattern"]) if settings.get("blocked_pattern") else None
    except re.error:
        return Kind()
    return Kind(settings.get("verified") is True, ignore, blocked)


class Runs(Protocol):
    """The part of the herdr skill's runner that reads a control command's result."""

    def run(self, argv: list[str]) -> dict:
        """Run a herdr control command and return its parsed result."""


def pane_at_shell(runner: Runs, pane: str) -> bool | None:
    """Return whether the pane's foreground process group is its shell, or None when herdr cannot say."""
    try:
        info = runner.run(["pane", "process-info", "--pane", pane])["result"]["process_info"]
        return info["foreground_process_group_id"] == info["shell_pid"]
    except (FleetError, KeyError, TypeError):
        return None


class HerdrWatcher:
    """Scans a captain's worker workspace through the herdr skill's runner."""

    def __init__(self, kit: Kit, environ: Mapping[str, str], workspaces: Mapping[str, str],
                 tuis: Mapping[str, Mapping], captains: Collection[str], lists: Lists) -> None:
        self.kit, self.runner = kit, kit.runner.HerdrRunner(environ)
        self.workspaces, self.tuis, self.lists = workspaces, tuis, lists
        self.captains = {name.casefold() for name in captains}

    def listed(self, captain: str) -> list[str]:
        """Return the captain's entries of the hang watch list."""
        return self.lists.read(captain)

    def drop(self, captain: str, name: str) -> str | None:
        """Remove an entry through the list's writer."""
        return self.lists.remove(captain, name)

    def kind(self, tui: str | None) -> Kind:
        """Return the stall settings of a kind."""
        return kind_of(self.tuis.get(tui or ""))

    def _tail(self, pane: str) -> str | None:
        try:
            return self.runner.read_text(["pane", "read", pane, "--source", "recent-unwrapped", "--lines", TAIL_LINES])
        except FleetError:
            return None

    def scan(self, captain: str, listed: list[str], panes: list[str]) -> Scan:
        """Return the agents in the captain's scope, the tracked panes shown elsewhere, and the agentless ones."""
        try:
            rows = self.kit.runner.list_agents(self.runner)
            layout = self.runner.run(["pane", "list"])["result"]["panes"] if panes else []
        except FleetError as error:
            raise HerdrDown(error.message) from error
        workspace, agents, named = self.workspaces.get(captain), {}, set()
        for row in rows:
            name = str(row.get("name", "")).lower()
            entry = next((item for item in (name, PREFIX + row["pane_id"]) if item in listed), None)
            if entry is None and not (workspace is not None and row.get("workspace_id") == workspace
                                      and name not in self.captains):
                continue
            named.add(row["pane_id"])
            tail = self._tail(row["pane_id"])
            if tail is not None:
                agents[entry or name] = Sighting(row["pane_id"], str(row.get("agent_status", "unknown")),
                                                 row.get("agent"), tail)
        shown = {row["pane_id"] for row in rows}
        elsewhere = frozenset(pane for pane in panes if pane in shown and pane not in named)
        bare = {}
        for row in layout:
            pane = row["pane_id"]
            tail = self._tail(pane) if pane in panes and pane not in shown else None
            if tail is not None:
                shell = pane_at_shell(self.runner, pane)
                bare[pane] = Sighting(pane, str(row.get("agent_status", "unknown")), None, tail, shell)
        return Scan(agents, elsewhere, bare)
