"""The tidy of the wake files the daemon wrote into a captain's inbox.

Satisfies docs/specs/state-machines-agent-fleet.md#wake-file (an unread wake file moves to `read/` when its time
limit passes, `expired`, or when a newer delivery replaced it, `superseded`; a file in `read/` is deleted when it is
older than the retention days; the folder move is the whole change to the file, R-FMT-013; no file that a wake record in
`ambiguous` or `superseded` names is moved or deleted) and docs/specs/agent-fleet.md#fleet-monitor-daemon (startup and
pre-wake cleanup).

The daemon writes the `wake_read` event of each move; this module only moves and deletes files. A file that does not
parse, or that another sender wrote, is not the daemon's to tidy and is left alone.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime, timedelta
from pathlib import Path

from agent_fleet_lib import time_forms
from agent_fleet_lib.errors import FleetError
from agent_fleet_lib.fleet_config import FleetConfig
from agent_fleet_lib.machine_tables import WAKE_FILE

from . import inbox, wakes


class WakeTidy:
    """Tidies a captain's inbox of the wake files that `fleet-monitor@<fleet>` wrote."""

    def __init__(self, config: FleetConfig, fleet: str, configs: Mapping[str, FleetConfig] | None = None) -> None:
        """`config` is the default; `configs` holds each captain's own, whose inbox the tidy works in."""
        self.config, self.sender, self.configs = config, f"fleet-monitor@{fleet}", configs or {}

    def _mine(self, path: Path, unread: bool) -> inbox.Item | None:
        try:
            item = inbox.read_item(path, unread)
        except FleetError:
            return None
        return item if item.front["message_kind"] == "wake" and item.front["from"] == self.sender else None

    @staticmethod
    def _why(item: inbox.Item, moment: datetime, delivered_at: str | None) -> str | None:
        """Return `expired` or `superseded` when the unread wake file's time is up or a later wake was delivered."""
        expires = item.front.get("expires")
        if expires is not None and time_forms.parse(expires) <= moment:
            return "expired"
        if delivered_at is not None and time_forms.parse(item.front["sent"]) < time_forms.parse(delivered_at):
            return "superseded"
        return None

    def tidy(self, captain: str, moment: datetime, wakes_map: dict, delivered_at: str | None,
             retention_days: int) -> list[tuple[str, str]]:
        """Tidy the captain's inbox and return `(wake id, reason)` for each unread file moved to `read/`.

        A file is `superseded` when it was sent before `delivered_at`, the time of the captain's latest delivered
        wake. A read file older than `retention_days` is deleted.
        """
        config = self.configs.get(captain, self.config)
        paths = inbox.locate(config, config.entry_key(captain) or captain)
        if not paths.inbox.is_dir():
            return []
        with inbox.lock(paths):
            moved = self._expire(paths, moment, wakes_map, delivered_at)
            self._prune(paths, moment - timedelta(days=retention_days), wakes_map)
        return moved

    def _expire(self, paths: inbox.Paths, moment: datetime, wakes_map: dict,
                delivered_at: str | None) -> list[tuple[str, str]]:
        moved = []
        for path in sorted(paths.inbox.glob("*.md")):
            item = self._mine(path, True)
            if item is None or wakes.protected(wakes_map, path):
                continue
            why = self._why(item, moment, delivered_at)
            if why is not None:
                WAKE_FILE.check("unread", why, subject=item.id)
                inbox.mark_read(item, inbox.target_name(paths.read, path.name))
                moved.append((item.id, why))
        return moved

    def _prune(self, paths: inbox.Paths, cutoff: datetime, wakes_map: dict) -> None:
        for path in sorted(paths.read.glob("*.md")):
            item = self._mine(path, False)
            if item is None or wakes.protected(wakes_map, paths.inbox / path.name):
                continue
            if time_forms.parse(item.front["sent"]) < cutoff:
                WAKE_FILE.check("read", "deleted", subject=item.id)
                path.unlink()
