"""Reading the task board for the tools that only look at it: kickoff and the meta tool.

Satisfies R-FLEET-015 (the agent's and its lane's items come from the board), R-FLEET-028 (a task names its
`repos`), R-STATE-053 (the task states), and docs/specs/file-formats-task-management.md#file-layout (the file is
kind `agent-fleet-todo`, with `todos` holding tasks that may hold `subtasks`). The `task-management` skill owns the
file and its checked writer; nothing here changes a task's status or history, and a file in an old format is refused
by the shared header check before it is parsed.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

from agent_fleet_lib import file_check, yaml_subset
from agent_fleet_lib.errors import FleetError
from agent_fleet_lib.fileio import read_text
from agent_fleet_lib.fleet_config import FleetConfig

KIND = "agent-fleet-todo"
OPEN_STATUSES = ("pending", "in_progress", "blocked", "in_review")
PRIORITIES = ("critical", "high", "medium", "low")
POOL_TAG = "pool"


def default_path(config: FleetConfig) -> Path:
    """Return the default board, `{root}/_data/todos.yaml` under the work root."""
    return config.work_root / config.root / "_data" / "todos.yaml"


def _invalid(path: Path, message: str) -> FleetError:
    return FleetError("file_invalid", f"{path}: {message}", subject=str(path))


def parse(text: str, path: Path) -> dict:
    """Return the mapping of a board's text after the header check; the text is never changed."""
    file_check.check_text(text, path, KIND)
    try:
        data = yaml_subset.loads(text)
    except yaml_subset.YamlError as error:
        raise FleetError("yaml_invalid", f"{path}: {error}", subject=str(path), line=error.line) from error
    if not isinstance(data, dict) or not isinstance(data.get("todos", []), list):
        raise _invalid(path, "`todos` must be a list of tasks")
    return data


def walk(tasks: list, path: Path) -> Iterator[dict]:
    """Yield each task of `tasks` and then its subtasks, depth first; a malformed task is `file_invalid`."""
    for task in tasks:
        if not isinstance(task, dict) or not isinstance(task.get("id"), str):
            raise _invalid(path, "every task is a mapping with an `id`")
        yield task
        subtasks = task.get("subtasks", [])
        if not isinstance(subtasks, list):
            raise _invalid(path, f"`subtasks` of {task['id']} must be a list")
        yield from walk(subtasks, path)


def load(path: Path) -> list[dict]:
    """Return every task of the board, subtasks included, flat and in file order."""
    return list(walk(parse(read_text(path), path).get("todos", []), path))


def assignee_name(task: dict) -> str:
    """Return the assignee's name, or an empty string when the task has none; a bare name is accepted."""
    assignee = task.get("assignee")
    name = assignee.get("name") if isinstance(assignee, dict) else assignee
    return name if isinstance(name, str) else ""


def claimant_name(task: dict) -> str:
    """Return the name of the agent that holds the task's claim, or an empty string."""
    claim = task.get("claim")
    by = claim.get("by") if isinstance(claim, dict) else None
    name = by.get("name") if isinstance(by, dict) else None
    return name if isinstance(name, str) else ""


def is_open(task: dict) -> bool:
    """Whether the task's status is one of the four open states."""
    return task.get("status") in OPEN_STATUSES


def repos_of(task: dict) -> list[str]:
    """Return the names in the task's `repos` list, none for a missing or wrong-typed value."""
    found = task.get("repos")
    return [name for name in found if isinstance(name, str)] if isinstance(found, list) else []


def rank(task: dict) -> tuple[int, str, str]:
    """Return the sort key of a task: priority from critical to low (unknown as medium), creation time, then id."""
    priority = task.get("priority")
    place = PRIORITIES.index(priority) if priority in PRIORITIES else PRIORITIES.index("medium")
    return place, str(task.get("created") or "~"), str(task["id"])


def mine(tasks: list[dict], names: set[str]) -> list[dict]:
    """Return the open tasks assigned to one of `names` (lowercase), most urgent first."""
    return sorted((task for task in tasks if is_open(task) and assignee_name(task).lower() in names), key=rank)


def pool(tasks: list[dict]) -> list[dict]:
    """Return the open, unassigned tasks tagged `pool`: the evergreen units that are not started."""
    return [task for task in tasks if task.get("status") == "pending" and not assignee_name(task)
            and isinstance(task.get("tags"), list) and POOL_TAG in task["tags"]]
