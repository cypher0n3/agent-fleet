"""`wt-add`: one child worktree in the place the layout allows, and no other.

Satisfies R-META-006 (docs/specs/meta-repos.md#worktree-layout): the path is `<meta>/<child>_worktrees/<name>` under
`child-worktrees-in-meta` and `../<child>_wt-<name>` under `siblings`. The tool refuses an existing path, an
uninitialized child, and a `<child>_worktrees/` folder that git does not ignore, and it creates the branch from the
child checkout's `HEAD` when the branch does not exist.
"""

from __future__ import annotations

import re
from pathlib import Path

from agent_fleet_lib.errors import FleetError, remedy
from agent_fleet_lib.fleet_config import FleetConfig

from . import git_run, meta_hygiene, meta_inventory

NAME = re.compile(r"[a-z0-9][a-z0-9_]*(-[a-z0-9_]+)+")


def _refused(message: str, subject: str, **details: object) -> FleetError:
    return FleetError("worktree_refused", message, subject=subject, **details)


def target(config: FleetConfig, item: meta_inventory.Child, name: str) -> Path:
    """Return where the layout puts the worktree `name` of `item`."""
    root = meta_inventory.meta_root(config)
    if meta_inventory.layout(config) == meta_inventory.LAYOUTS[0]:
        return root / meta_hygiene.FOLDER.format(child=item.name) / name
    return root.parent / f"{meta_hygiene.SIBLING.format(child=item.name)}{name}"


def add(config: FleetConfig, child: str, name: str, branch: str) -> dict:
    """Create the worktree and return its record."""
    if not NAME.fullmatch(name):
        raise FleetError("invalid_input", f"{name!r} is not <agent>-<unit>: lowercase letters, digits, and a hyphen",
                         subject=name)
    meta_inventory.check_branch(branch, branch)
    item = meta_inventory.child(config, child)
    meta_inventory.require_initialized(item)
    path = target(config, item, name)
    if path.exists():
        raise _refused(f"{path} already exists", str(path))
    root = meta_inventory.meta_root(config)
    layout = meta_inventory.layout(config)
    if layout == meta_inventory.LAYOUTS[0] and not meta_hygiene.ignored(root, f"{path.parent.name}/{name}"):
        raise _refused(f"the meta .gitignore does not list {path.parent.name}/", path.parent.name,
                       remedies=[remedy(f"add {path.parent.name}/ to the meta .gitignore")])
    exists = git_run.succeeds(item.folder, "show-ref", "--verify", "--quiet", f"refs/heads/{branch}")
    path.parent.mkdir(parents=True, exist_ok=True)
    git_run.output(item.folder, "worktree", "add", *([str(path), branch] if exists else ["-b", branch, str(path)]))
    return {"child": child, "name": name, "path": str(path), "branch": branch, "layout": layout,
            "created_branch": not exists}
