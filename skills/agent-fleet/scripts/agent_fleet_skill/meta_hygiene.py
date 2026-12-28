"""The hygiene scan: worktrees and branches that the configured layout does not allow, read live and never changed.

Satisfies R-META-007 (docs/specs/meta-repos.md#hygiene-checks): every worktree from `git worktree list` in the meta
repository and in each child, and every folder named `*_wt*`, `*_worktrees`, or `worktrees` inside the meta checkout
outside `.git` data, is allowed or flagged by `meta.worktree_layout`. The scan lists; it never removes.
"""

from __future__ import annotations

import fnmatch
import os
from pathlib import Path

from agent_fleet_lib.fleet_config import FleetConfig

from . import git_run, meta_inventory
from .meta_findings import finding, shown

PATTERNS = ("*_wt*", "*_worktrees", "worktrees")
SIBLING = "{child}_wt-"
FOLDER = "{child}_worktrees"


def listed(folder: Path) -> list[dict] | None:
    """Return the worktrees `git worktree list` gives for the repository at `folder`, the main one first.

    Each is `{path, branch, prunable}`; None means git cannot list them.
    """
    code, text = git_run.result(folder, "worktree", "list", "--porcelain")
    if code:
        return None
    found: list[dict] = []
    for line in text.splitlines():
        key, _, value = line.partition(" ")
        if key == "worktree":
            found.append({"path": Path(value), "branch": None, "prunable": False})
        elif key == "branch":
            found[-1]["branch"] = value
        elif key == "prunable":
            found[-1]["prunable"] = True
    return found


def ignored(root: Path, relative: str) -> bool:
    """Whether the meta checkout's git ignores the path `relative` to it."""
    return git_run.succeeds(root, "check-ignore", "-q", "--", relative)


def _place(root: Path, item: meta_inventory.Child, where: Path, layout: str) -> tuple[str, str] | None:
    """Return the rule and detail that flag a worktree of `item` at `where`, or None when the layout allows it."""
    if where.is_relative_to(item.folder.resolve()):
        return "worktree_in_child", "a worktree sits inside the child submodule"
    inside = where.is_relative_to(root)
    if layout == meta_inventory.LAYOUTS[0]:
        if where.parent == root / FOLDER.format(child=item.name):
            return None
        detail = f"a worktree of {item.name} must be directly inside {FOLDER.format(child=item.name)}/"
    else:
        if not inside and where.parent == root.parent and where.name.startswith(SIBLING.format(child=item.name)):
            return None
        detail = f"a worktree of {item.name} must be at ../{SIBLING.format(child=item.name)}<agent>-<unit>"
    return "worktree_misplaced", detail


def _worktrees(root: Path, config: FleetConfig, found: list[dict], registered: set[Path]) -> None:
    layout = meta_inventory.layout(config)
    for item in meta_inventory.children(config):
        if not item.initialized:
            continue
        rows = listed(item.folder)
        if rows is None:
            found.append(finding("child_unlistable", item.name, "wrong", item.path,
                                 "git cannot list the worktrees of the child", repo=item.name))
            continue
        for row in rows[1:]:
            where = row["path"].resolve() if row["path"].exists() else row["path"]
            registered.add(where)
            flagged = _place(root, item, where, layout)
            if row["prunable"] or not row["path"].exists():
                flagged = ("worktree_missing", "the registered worktree's folder is missing")
            if flagged:
                found.append(finding(flagged[0], item.name, "wrong", shown(root, where), flagged[1], repo=item.name))


def _meta(root: Path, found: list[dict], registered: set[Path]) -> None:
    rows = listed(root) or []
    for row in rows[1:]:
        where = row["path"].resolve() if row["path"].exists() else row["path"]
        registered.add(where)
        found.append(finding("meta_worktree", root.name, "wrong", shown(root, where),
                             "the meta repository has no worktrees", repo=root.name))
    for branch in git_run.lines(root, "for-each-ref", "--format=%(refname:short)", "refs/heads"):
        if branch != meta_inventory.DEFAULT_BRANCH:
            found.append(finding("meta_branch", root.name, "wrong", branch,
                                 "the meta repository has no branch besides main", repo=root.name))


def _folders(root: Path) -> list[Path]:
    """Return the folders inside the meta checkout whose names match a worktree pattern, outside `.git` data."""
    matches: list[Path] = []
    for here, names, _files in os.walk(root, followlinks=False):
        names[:] = sorted(name for name in names if name != ".git")
        for name in list(names):
            if any(fnmatch.fnmatch(name, pattern) for pattern in PATTERNS):
                matches.append(Path(here) / name)
                names.remove(name)
    return matches


def _folder_findings(root: Path, config: FleetConfig, registered: set[Path], found: list[dict]) -> None:
    layout = meta_inventory.layout(config)
    homes = {root / FOLDER.format(child=item.name): item for item in meta_inventory.children(config)}
    for folder in _folders(root):
        item = homes.get(folder) if layout == meta_inventory.LAYOUTS[0] else None
        if item is None:
            if folder.resolve() not in registered:
                found.append(finding("stray_worktree_folder", root.name, "wrong", shown(root, folder),
                                     "a folder named like a worktree folder is not where the layout puts one",
                                     repo=root.name))
            continue
        if not ignored(root, f"{folder.name}/probe"):
            found.append(finding("worktrees_not_ignored", item.name, "wrong", folder.name,
                                 f"the meta .gitignore does not list {folder.name}/", repo=item.name))
        for entry in sorted(folder.iterdir()):
            if entry.is_dir() and entry.resolve() not in registered:
                found.append(finding("folder_unlisted", item.name, "wrong", shown(root, entry),
                                     "no repository lists this folder as a worktree", repo=item.name))


def scan(config: FleetConfig) -> list[dict]:
    """Return every hygiene finding of the meta checkout, in a fixed order."""
    root = meta_inventory.meta_root(config).resolve()
    found: list[dict] = []
    registered: set[Path] = set()
    _meta(root, found, registered)
    _worktrees(root, config, found, registered)
    _folder_findings(root, config, registered, found)
    return found


def roots(config: FleetConfig) -> list[dict]:
    """Return the roots a check runs on: the meta checkout, each child's main checkout, and each allowed worktree.

    Each is `{child, path, branch, folder}`; a child that git cannot list, and a worktree the layout does not allow,
    are left out, since the hygiene scan reports them.
    """
    root = meta_inventory.meta_root(config).resolve()
    layout = meta_inventory.layout(config)
    found = [_root(root.name, ".", root, root)]
    for item in meta_inventory.children(config):
        if not item.initialized:
            continue
        found.append(_root(item.name, item.path, item.folder, item.folder))
        for row in (listed(item.folder) or [])[1:]:
            where = row["path"].resolve() if row["path"].exists() else row["path"]
            if row["path"].exists() and not row["prunable"] and _place(root, item, where, layout) is None:
                found.append(_root(item.name, shown(root, where), where, item.folder))
    return found


def _root(child: str, path: str, folder: Path, repo: Path) -> dict:
    branch = git_run.result(folder, "rev-parse", "--abbrev-ref", "HEAD")[1] or "HEAD"
    return {"child": child, "path": path, "branch": branch, "folder": folder, "repo": repo}
