"""The meta repository and its children, read live from `.gitmodules` each time and never stored.

Satisfies R-META-001 (the children are the `[submodule]` entries of `<meta.path>/.gitmodules`; a child's name is the
last component of its `path`; two children with one name are a configuration error naming both; an entry missing
from the working tree is `initialized: false`), and docs/specs/meta-repos.md#inventory (the target branch is the
`branch` value of the entry, else `main`; a branch that starts with `-` or that `git check-ref-format --branch`
rejects is `invalid_branch` before any git call uses it; a fetch names an explicit refspec after `--`, so a
`.gitmodules` value never becomes a git option).
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from agent_fleet_lib.errors import FleetError, remedy
from agent_fleet_lib.fleet_config import FleetConfig

from . import git_run

GITMODULES = ".gitmodules"
DEFAULT_BRANCH = "main"
LAYOUTS = ("child-worktrees-in-meta", "siblings")


@dataclass(frozen=True)
class Child:
    """One child: its name, its path under the meta checkout, whether it is checked out, and its target branch."""

    name: str
    path: str
    folder: Path
    initialized: bool
    branch: str

    def record(self) -> dict:
        """Return the record the inventory prints."""
        return {"name": self.name, "path": self.path, "initialized": self.initialized,
                "target_branch": self.branch}


def meta_block(config: FleetConfig) -> dict | None:
    """Return the `meta` block of the configuration, or None for a fleet that is not a meta fleet."""
    block = config.body.get("meta")
    return block if isinstance(block, dict) else None


def require_block(config: FleetConfig) -> dict:
    """Return the `meta` block; a fleet without one is refused with `config_missing`."""
    block = meta_block(config)
    if block is None:
        raise FleetError("config_missing", "the fleet configuration has no `meta` block", subject="meta",
                         remedies=[remedy("add the meta block to the fleet configuration")])
    return block


def meta_root(config: FleetConfig) -> Path:
    """Return the meta checkout: `meta.path` under the work root."""
    return config.work_root / str(require_block(config)["path"])


def layout(config: FleetConfig) -> str:
    """Return `meta.worktree_layout`, which defaults to `child-worktrees-in-meta`."""
    return str(require_block(config).get("worktree_layout", LAYOUTS[0]))


def gates(config: FleetConfig) -> dict:
    """Return `meta.gates`, a map from child name to its landing gate command; empty when unset."""
    found = require_block(config).get("gates", {})
    return found if isinstance(found, dict) else {}


def check_branch(branch: str, subject: str) -> str:
    """Return `branch` once it is safe to hand to git; a leading `-` or a rejected name is `invalid_branch`."""
    if branch.startswith("-") or "@{" in branch or git_run.result(Path("."), "check-ref-format", "--branch", branch)[0]:
        raise FleetError("invalid_branch", f"{subject}: {branch!r} is not a usable branch name", subject=subject)
    return branch


def _entries(root: Path) -> list[tuple[str, str]]:
    """Return the `(name, path)` of every `[submodule]` entry of the meta checkout's `.gitmodules`."""
    if not (root / GITMODULES).is_file():
        return []
    code, text = git_run.result(root, "config", "--file", GITMODULES, "--get-regexp", r"^submodule\..*\.path$")
    found = []
    for line in text.splitlines() if not code else []:
        key, _, path = line.partition(" ")
        found.append((key[len("submodule."):-len(".path")], path))
    return found


def _branch_of(root: Path, entry: str) -> str:
    code, text = git_run.result(root, "config", "--file", GITMODULES, "--get", f"submodule.{entry}.branch")
    return check_branch(text if not code and text else DEFAULT_BRANCH, entry)


def children(config: FleetConfig) -> list[Child]:
    """Return the children in `.gitmodules` order; a path outside the meta checkout or a repeated name is refused."""
    root = meta_root(config)
    found: dict[str, Child] = {}
    for entry, path in _entries(root):
        if PurePosixPath(path).is_absolute() or ".." in PurePosixPath(path).parts:
            raise FleetError("config_invalid", f"the submodule {entry!r} has the path {path!r} outside the meta "
                             "checkout", subject=entry)
        name = PurePosixPath(path).name
        if name in found:
            raise FleetError("config_invalid", f"the children {found[name].path!r} and {path!r} are both named "
                             f"{name!r}", subject=name, paths=[found[name].path, path])
        folder = root / path
        found[name] = Child(name, path, folder, (folder / ".git").exists(), _branch_of(root, entry))
    return list(found.values())


def child(config: FleetConfig, name: str) -> Child:
    """Return the child called `name`, or raise `config_invalid` listing the known children."""
    known = children(config)
    for item in known:
        if item.name == name:
            return item
    raise FleetError("config_invalid", f"{name!r} is not a child of the meta repository", subject=name,
                     candidates=[item.name for item in known])


def tip(item: Child) -> str:
    """Return the commit at the tip of the child's target branch, after a fetch when the child has an `origin`.

    The tip is `origin/<branch>` when there is an `origin` remote, else the local branch.
    """
    check_branch(item.branch, item.name)
    if not git_run.result(item.folder, "remote", "get-url", "origin")[0]:
        git_run.output(item.folder, "fetch", "--quiet", "--", "origin",
                       f"refs/heads/{item.branch}:refs/remotes/origin/{item.branch}")
        return git_run.output(item.folder, "rev-parse", "--verify", f"refs/remotes/origin/{item.branch}^{{commit}}")
    return git_run.output(item.folder, "rev-parse", "--verify", f"refs/heads/{item.branch}^{{commit}}")


def require_initialized(item: Child) -> Child:
    """Return `item` when it is checked out; an uninitialized child is `child_uninitialized` with the sync recipe."""
    if not item.initialized:
        raise FleetError("child_uninitialized", f"the child {item.name!r} is not initialized", subject=item.name,
                         remedies=[remedy("sync the submodules", ["just", "sync"])])
    return item
