"""The board as a wake-reason source: `todos.py` run as a subprocess, its YAML output read.

Satisfies R-STATE-018 and docs/specs/agent-fleet.md (a ready task, from `todos.py list --ready`, is the reason
`work_pending`; the board is read through the task tool and never parsed by the daemon itself) and
docs/specs/agent-fleet.md#board-and-state-writes (the board's writer keeps the last good copy at
`$XDG_STATE_HOME/agent-tool-good/<12 hex digits of the SHA-256 of the resolved path>-<file name>`; this source only
reads it, when the board does not parse, and says so in `Reasons.stale`).

`todos.py list --ready` lists the pending tasks whose `depends_on` are all done; this source keeps those that are
unassigned or assigned to the captain. The reason's subject is the first such task, which the list order puts highest
in priority.
"""

from __future__ import annotations

import hashlib
import sys
from collections.abc import Mapping
from datetime import datetime
from pathlib import Path

from agent_fleet_lib import yaml_subset

from .daemon_ports import BoardUnreadable, Reasons
from .herdr_ports import Run, system_run

GOOD_FOLDER = "agent-tool-good"
READY = ("--ready", "--all")


def last_good(environ: Mapping[str, str], board: Path) -> Path:
    """Return where the board's writer keeps its last good copy."""
    base = environ.get("XDG_STATE_HOME", "").strip()
    state = Path(base) if base else Path(environ.get("HOME", "").strip() or Path.home()) / ".local" / "state"
    digest = hashlib.sha256(str(board.resolve()).encode("utf-8")).hexdigest()[:12]
    return state / GOOD_FOLDER / f"{digest}-{board.name}"


class TodosBoard:
    """Reads the ready work of a captain from its board file: the captain's own in `boards`, else the default."""

    def __init__(self, script: Path, board: Path, environ: Mapping[str, str], run: Run = system_run,
                 filters: tuple[str, ...] = READY, boards: Mapping[str, Path] | None = None) -> None:
        self.script, self.board, self.copy, self.filters = script, board, last_good(environ, board), filters
        self.environ, self.run, self.boards = environ, run, dict(boards or {})

    def _list(self, path: Path) -> list[dict] | None:
        argv = [sys.executable, str(self.script), "list", "--file", str(path), *self.filters]
        status, out = self.run(argv, None, self.environ)
        try:
            document = yaml_subset.loads(out)
        except yaml_subset.YamlError:
            return None
        items = document.get("items") if isinstance(document, dict) else None
        return items if not status and isinstance(items, list) else None

    def read(self, board: Path | None = None) -> tuple[list[dict], bool]:
        """Return the tasks the filters select and whether they come from the last good copy.

        `board` is the file to read, the default board when None. Raise `BoardUnreadable` naming the board when
        neither the board nor its copy can be read.
        """
        path = board or self.board
        copy = self.copy if path == self.board else last_good(self.environ, path)
        items = self._list(path)
        stale = items is None and copy.is_file()
        if stale:
            items = self._list(copy)
        if items is None:
            raise BoardUnreadable(str(path))
        return items, stale

    def reasons(self, captain: str, moment: datetime, working: bool) -> Reasons:
        """Return `work_pending` for a ready task; raise `BoardUnreadable` naming the board when none can be read."""
        del moment, working
        items, stale = self.read(self.boards.get(captain))
        ready = [item for item in items
                 if str(item.get("assignee", captain)).partition("@")[0].casefold() == captain.casefold()]
        return Reasons([{"code": "work_pending", "subject": str(ready[0]["id"])}] if ready else [], stale=stale)
