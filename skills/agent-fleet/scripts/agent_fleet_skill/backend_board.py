"""The ready tasks of a fleet's board, as the capacity view counts them.

Satisfies R-FLEET-144 (`ready_tasks` counts unblocked, unstarted, actionable tasks on the fleet's board) and R-FLEET-145
(an unreadable board is `unknown`, never `0`). A task is ready when `todos.py list --ready` lists it (pending, every
dependency done; R-TODOS-113). The board path is the policy's `work.todos`, which is read relative to the running
fleet's work root and, for another fleet, only when absolute or under `~/`.
"""

from __future__ import annotations

import os
import sys
from collections.abc import Mapping
from pathlib import Path

from agent_fleet_lib import yaml_subset
from agent_fleet_lib.errors import FleetError
from agent_fleet_lib.fleet_config import FleetConfig
from agent_fleet_lib.skill_loader import require_skill

from . import backend_policy
from .herdr_ports import Run, system_run

UNKNOWN = "unknown"


def board_file(environ: Mapping[str, str], fleet: str, current: FleetConfig | None) -> Path | None:
    """Return the board file the fleet's policy names in `work.todos`, or None when it cannot be placed."""
    try:
        document = yaml_subset.loads(backend_policy.policy_file(environ, fleet).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, yaml_subset.YamlError):
        return None
    work = document.get("work") if isinstance(document, dict) else None
    named = work.get("todos") if isinstance(work, dict) else None
    if not isinstance(named, str) or not named:
        return None
    path = Path(os.path.expanduser(named))
    if path.is_absolute():
        return path
    return current.work_root / path if current is not None and current.fleet == fleet else None


def ready_tasks(environ: Mapping[str, str], fleet: str, current: FleetConfig | None, run: Run = system_run,
                tool_file: str | None = None) -> int | str:
    """Return the number of ready tasks on the fleet's board, or `unknown`."""
    board = board_file(environ, fleet, current)
    if board is None:
        return UNKNOWN
    try:
        script = require_skill("task-management", tool_file) / "todos.py"
    except FleetError:
        return UNKNOWN
    status, out = run([sys.executable, str(script), "list", "--file", str(board), "--ready", "--all"], None, environ)
    try:
        document = yaml_subset.loads(out)
    except yaml_subset.YamlError:
        return UNKNOWN
    items = document.get("items") if isinstance(document, dict) else None
    return len(items) if not status and isinstance(items, list) else UNKNOWN
