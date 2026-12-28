"""The evergreen pool's real port: the count of unstarted pool units, read from the board through `todos.py`.

Satisfies docs/specs/agent-fleet.md#fleet-monitor-daemon (each tick the daemon counts the unstarted pool units, the
open tasks tagged `pool` with no assignee; a task with malformed tags is not counted). The board is read as the
reasons are, so a board that does not parse is read from its writer's last good copy.
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

from . import pool_tasks
from .board_source import TodosBoard

PENDING = ("--status", "pending", "--all")


class TodosPool:
    """Counts the unstarted pool units of the boards, each listed with its pending tasks (`PENDING`)."""

    def __init__(self, board: TodosBoard, boards: Sequence[Path] = ()) -> None:
        self.board, self.boards = board, tuple(dict.fromkeys(boards)) or (board.board,)

    def unstarted(self) -> int:
        """Return the number of unstarted pool units; raise `BoardUnreadable` when no copy of the board reads."""
        items = [item for path in self.boards for item in self.board.read(path)[0]]
        return sum(1 for item in items if isinstance(item, dict) and pool_tasks.is_unstarted(item))
