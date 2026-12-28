"""The task board as the meta tool uses it: where it is, one unit on it, and the gate evidence kept on a unit.

Satisfies R-META-003 and R-META-004 (docs/specs/meta-repos.md#gate-evidence): the evidence is a `gate_evidence` list
on the unit's task; a gate entry holds `child`, `commit`, `command`, `exit_status`, and `at`, a request entry holds
`child`, `commit`, `request`, `passed: true`, and `at`, and the pin reads the latest entry of each child. The board is
`{root}/_data/todos.yaml`, or the fleet policy's `work.todos` when set; an unusable policy is refused here, since a
pin read from the wrong board could pin the wrong commit.

The write holds the board's lock, keeps the file's comments and layout, and refuses an old format before it parses.
The `task-management` skill owns the file's schema; its checked writer is not used here (see the report).
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path

from agent_fleet_lib import yaml_subset
from agent_fleet_lib.errors import FleetError
from agent_fleet_lib.fileio import read_text, write_text_atomic
from agent_fleet_lib.fleet_config import FleetConfig
from agent_fleet_lib.locked_file import locked

from . import board, kickoff_policy

EVIDENCE = "gate_evidence"


def board_path(config: FleetConfig, environ: Mapping[str, str]) -> Path:
    """Return the board in force; a policy that is unusable is refused, and a policy that is missing is not."""
    problems: list[FleetError] = []
    policy = kickoff_policy.read(config, environ, None, problems)
    for problem in problems:
        if problem.code != "config_missing":
            raise problem
    return policy.board or board.default_path(config)


def find(tasks: list[dict], unit: str) -> dict:
    """Return the task `unit`; an id the board does not hold is `unit_not_found`."""
    for task in tasks:
        if task["id"] == unit:
            return task
    raise FleetError("unit_not_found", f"the board holds no task {unit!r}", subject=unit)


def latest(task: dict, child: str) -> dict | None:
    """Return the latest evidence entry of `child` on the task, or None."""
    entries = task.get(EVIDENCE)
    found = [entry for entry in entries if isinstance(entry, dict) and entry.get("child") == child] \
        if isinstance(entries, list) else []
    return found[-1] if found else None


def append(path: Path, unit: str, entry: dict, at: str) -> int:
    """Append `entry` to the unit's `gate_evidence` under the board's lock; return how many entries it now holds."""
    with locked(path) as real:
        data = board.parse(read_text(real), real)
        task = find(list(board.walk(data.get("todos", []), real)), unit)
        if not isinstance(task.get(EVIDENCE), list):
            task[EVIDENCE] = []
        task[EVIDENCE].append(entry)
        if isinstance(data.get("meta"), dict):
            data["meta"]["updated"] = at
        write_text_atomic(real, yaml_subset.dumps(data))
        return len(task[EVIDENCE])
