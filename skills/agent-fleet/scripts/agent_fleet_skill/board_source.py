"""The board as a wake-reason source: `todos.py` run as a subprocess, its YAML output read.

Satisfies R-STATE-018 and docs/specs/agent-fleet.md (a ready, actionable task is the reason `work_pending`; the board
is read through the task tool and never parsed by the daemon itself), and the board's last good copy
(docs/specs/agent-fleet.md#board-and-state-writes): after every good read the board file is copied into the state
folder, and a board that no longer reads is read from that copy until it does.

The reason's subject is the id of the highest-priority ready task, which the list order puts first. A task is ready
when it is `pending` and is unassigned or assigned to the captain.
"""

from __future__ import annotations

import shutil
import sys
from collections.abc import Mapping
from datetime import datetime
from pathlib import Path

from agent_fleet_lib import yaml_subset

from .daemon_ports import BoardUnreadable, Reasons
from .herdr_ports import Run, system_run

LAST_GOOD = "board.last-good.yaml"


class TodosBoard:
    """Reads the ready work of a captain from the board file."""

    def __init__(self, script: Path, board: Path, folder: Path, environ: Mapping[str, str],
                 run: Run = system_run) -> None:
        self.script, self.board, self.copy = script, board, folder / LAST_GOOD
        self.environ, self.run = environ, run

    def _list(self, path: Path) -> list[dict] | None:
        argv = [sys.executable, str(self.script), "list", "--file", str(path), "--status", "pending", "--all"]
        status, out = self.run(argv, None, self.environ)
        try:
            document = yaml_subset.loads(out)
        except yaml_subset.YamlError:
            return None
        items = document.get("items") if isinstance(document, dict) else None
        return items if not status and isinstance(items, list) else None

    def reasons(self, captain: str, moment: datetime, working: bool) -> Reasons:
        """Return `work_pending` for a ready task; raise `BoardUnreadable` naming the board when none can be read."""
        del moment, working
        items = self._list(self.board)
        if items is not None:
            self.copy.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(self.board, self.copy)
        elif self.copy.is_file():
            items = self._list(self.copy)
        if items is None:
            raise BoardUnreadable(str(self.board))
        ready = [item for item in items
                 if str(item.get("assignee", captain)).partition("@")[0].casefold() == captain.casefold()]
        return Reasons([{"code": "work_pending", "subject": str(ready[0]["id"])}] if ready else [])
