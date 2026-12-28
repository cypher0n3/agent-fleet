"""The `repos` section of kickoff: per repository, a git summary, the collisions, and the branch and worktree counts.

Satisfies R-FLEET-015 and R-FLEET-028 (in-flight repository work is summarized per declared repository under
`repos/<name>/`, so agents do not collide), R-META-001 (for a meta fleet the repositories are the meta checkout and
the children of its inventory), and docs/specs/output-contracts.md#kickoff-document (`collisions` is a list of
`task` and `assignee`, and an empty list means none).

A collision is two or more in-progress tasks that name the same repository and are held by different agents. The
counts are the plain numbers of local branches and of worktrees besides the main checkout; the caps the hygiene
counter applies to them are not read here.
"""

from __future__ import annotations

from pathlib import Path

from agent_fleet_lib.errors import FleetError
from agent_fleet_lib.fleet_config import FleetConfig

from . import board, git_run, meta_inventory

DECLARED_FOLDER = "repos"


def collisions(tasks: list[dict], repo: str) -> list[dict]:
    """Return `task` and `assignee` of each in-progress task of `repo`, when two or more agents hold such tasks."""
    held = [{"task": task["id"], "assignee": board.claimant_name(task) or board.assignee_name(task)}
            for task in tasks if task.get("status") == "in_progress" and repo in board.repos_of(task)]
    return held if len({item["assignee"].lower() for item in held}) > 1 else []


def _git_summary(folder: Path) -> dict:
    """Return the checked-out branch, the changed paths, and the branch and worktree counts of a repository."""
    branch = git_run.output(folder, "rev-parse", "--abbrev-ref", "HEAD")
    changed = len(git_run.lines(folder, "status", "--porcelain"))
    listed = [line for line in git_run.lines(folder, "worktree", "list", "--porcelain") if line.startswith("worktree ")]
    return {"state": "dirty" if changed else "clean", "branch": branch, "changed": changed,
            "branches": len(git_run.lines(folder, "for-each-ref", "--format=%(refname)", "refs/heads")),
            "worktrees": len(listed) - 1}


def _item(name: str, folder: Path, kind: str, tasks: list[dict], problems: list[FleetError]) -> dict:
    item: dict = {"name": name, "path": str(folder), "type": kind}
    if not (folder / ".git").exists():
        return {**item, "state": "uninitialized" if kind == "child" else "not_git", "collisions": []}
    try:
        item.update(_git_summary(folder))
    except FleetError as error:
        problems.append(error)
        item["state"] = "unreadable"
    return {**item, "collisions": collisions(tasks, name)}


def section(config: FleetConfig, tasks: list[dict], problems: list[FleetError]) -> dict:
    """Return the `repos` section: the layout and one summary item for each repository."""
    if meta_inventory.meta_block(config) is not None:
        root = meta_inventory.meta_root(config)
        items = [_item(root.name, root, "meta", tasks, problems)]
        items += [_item(entry.name, entry.folder, "child", tasks, problems)
                  for entry in meta_inventory.children(config)]
        return {"layout": "meta", "items": items}
    base = config.work_root / DECLARED_FOLDER
    names = sorted(path.name for path in base.iterdir() if path.is_dir()) if base.is_dir() else []
    return {"layout": "declared", "items": [_item(name, base / name, "declared", tasks, problems) for name in names]}
