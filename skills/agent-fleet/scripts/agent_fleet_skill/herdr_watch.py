"""The hang watch's real port: what herdr shows of a captain's watched seats, and the TUI kinds' stall settings.

Satisfies docs/specs/agent-fleet.md#fleet-monitor-daemon (the hang watch tracks the non-captain agents of the captain's
`worker_workspace_id` by name, reads each pane's output tail, and falls back to a pane herdr still lists but shows no
agent for, kept only while the pane's foreground process group is not its shell, by `herdr pane process-info`).

Shapes checked against herdr 0.9.5: `agent list` rows hold `name`, `pane_id`, `agent`, `agent_status`, and
`workspace_id`; `pane list` rows hold the same without `name`, and without `agent` for a pane with no agent;
`pane process-info --pane ID` gives `result.process_info` with `foreground_process_group_id` and `shell_pid`; and
`pane read ID --source recent-unwrapped --lines N` prints the tail.

The hang watch list file (`hang_watch.yaml`) has no published format yet, so `listed` is empty and `drop` reports that
there is no writer; the watch covers the worker workspace until the policy tool's list is built.
"""

from __future__ import annotations

import re
from collections.abc import Collection, Mapping

from agent_fleet_lib.errors import FleetError

from .daemon_ports import HerdrDown
from .hang_watch import Kind, Scan, Sighting
from .herdr_ports import Kit

TAIL_LINES = "50"
NO_WRITER = "the hang watch list has no writer yet"


def kind_of(settings: Mapping | None) -> Kind:
    """Return the stall settings of one configured TUI: `verified`, `stall_ignore` and `blocked_pattern`."""
    settings = settings or {}
    try:
        ignore = tuple(re.compile(text) for text in settings.get("stall_ignore", ()))
        blocked = re.compile(settings["blocked_pattern"]) if settings.get("blocked_pattern") else None
    except re.error:
        return Kind()
    return Kind(settings.get("verified") is True, ignore, blocked)


class HerdrWatcher:
    """Scans a captain's worker workspace through the herdr skill's runner."""

    def __init__(self, kit: Kit, environ: Mapping[str, str], workspaces: Mapping[str, str],
                 tuis: Mapping[str, Mapping], captains: Collection[str]) -> None:
        self.kit, self.runner = kit, kit.runner.HerdrRunner(environ)
        self.workspaces, self.tuis = workspaces, tuis
        self.captains = {name.casefold() for name in captains}

    def listed(self, captain: str) -> list[str]:
        """Return no names: the list file has no published format yet."""
        del captain
        return []

    def drop(self, captain: str, name: str) -> str | None:
        """Report that no writer exists for the list."""
        del captain, name
        return NO_WRITER

    def kind(self, tui: str | None) -> Kind:
        """Return the stall settings of a kind."""
        return kind_of(self.tuis.get(tui or ""))

    def _tail(self, pane: str) -> str | None:
        try:
            return self.runner.read_text(["pane", "read", pane, "--source", "recent-unwrapped", "--lines", TAIL_LINES])
        except FleetError:
            return None

    def _at_shell(self, pane: str) -> bool | None:
        try:
            info = self.runner.run(["pane", "process-info", "--pane", pane])["result"]["process_info"]
            return info["foreground_process_group_id"] == info["shell_pid"]
        except (FleetError, KeyError, TypeError):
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
            name = str(row.get("name", ""))
            in_scope = name in listed or (workspace is not None and row.get("workspace_id") == workspace
                                          and name.casefold() not in self.captains)
            if not in_scope:
                continue
            named.add(row["pane_id"])
            tail = self._tail(row["pane_id"])
            if tail is not None:
                agents[name] = Sighting(row["pane_id"], str(row.get("agent_status", "unknown")), row.get("agent"), tail)
        shown = {row["pane_id"] for row in rows}
        elsewhere = frozenset(pane for pane in panes if pane in shown and pane not in named)
        bare = {}
        for row in layout:
            pane = row["pane_id"]
            tail = self._tail(pane) if pane in panes and pane not in shown else None
            if tail is not None:
                bare[pane] = Sighting(pane, str(row.get("agent_status", "unknown")), None, tail, self._at_shell(pane))
        return Scan(agents, elsewhere, bare)
