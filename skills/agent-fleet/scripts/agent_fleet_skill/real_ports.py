"""The daemon's real ports: herdr, the task board, and the sender, built from the fleet's files.

Satisfies docs/specs/agent-fleet.md#fleet-monitor-daemon (the daemon reads herdr through the herdr skill, the board
through `todos.py`, and sends through `herdr_send.py`; the board path is the policy's `work.todos`, which wins when
set). A skill that is not installed is a `skill_missing` error that names it; a policy with no `work.todos` is a
`config_invalid` error.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from pathlib import Path

from agent_fleet_lib import fleet_config, yaml_subset
from agent_fleet_lib.errors import FleetError
from agent_fleet_lib.skill_loader import require_skill

from . import state_paths
from .board_source import TodosBoard
from .daemon_ports import Clock, Ports
from .herdr_ports import HerdrFleetReader, HerdrSender, load_kit


def board_path(environ: Mapping[str, str], fleet: str, config: fleet_config.FleetConfig) -> Path:
    """Return the board file the policy names in `work.todos`, relative to the work root when not absolute."""
    path = fleet_config.config_folder(environ) / "fleets" / fleet / "policy.yaml"
    try:
        document = yaml_subset.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, yaml_subset.YamlError) as error:
        raise FleetError("config_invalid", f"{path} cannot be read: {error}", subject=str(path)) from error
    work = document.get("work") if isinstance(document, dict) else None
    named = work.get("todos") if isinstance(work, dict) else None
    if not isinstance(named, str) or not named:
        raise FleetError("config_invalid", f"{path} must set work.todos, the fleet's board", subject=str(path))
    return config.work_root / os.path.expanduser(named)


def assemble(environ: Mapping[str, str], fleet: str, clock: Clock, tool_file: str | Path | None) -> Ports:
    """Return the real ports of `fleet`, the sibling skills found from the tool at `tool_file`."""
    config = fleet_config.load(None, environ, Path.cwd(), fleet)
    kit, herdr_scripts = load_kit(tool_file)
    todos = require_skill("task-management", tool_file) / "todos.py"
    folder = state_paths.state_folder(environ, fleet)
    board = TodosBoard(todos, board_path(environ, fleet, config), folder, environ)
    return Ports(HerdrFleetReader(kit, environ), board, HerdrSender(herdr_scripts, environ, fleet, config), clock)


def build(environ: Mapping[str, str], fleet: str, clock: Clock) -> Ports:
    """Return the real ports of `fleet`, the sibling skills found from the running tool."""
    return assemble(environ, fleet, clock, None)
