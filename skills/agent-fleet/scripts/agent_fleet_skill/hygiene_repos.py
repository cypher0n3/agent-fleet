"""The repositories a hygiene count covers and what git says about each.

Satisfies R-FLEET-028 and R-FLEET-033 and docs/specs/agent-fleet.md#tooling-placement: the repositories are the
checkouts under `repos/<name>/` of the work root, skipping a linked-worktree checkout (its `.git` is a file); in a work
root whose configuration has a `meta` block they are the children of the meta repository's `.gitmodules`
(docs/specs/meta-repos.md#inventory), and a child that is not initialized is a count that fails, with a pointer to the
`sync` recipe. A count is the number of lines `git for-each-ref refs/heads` prints and of entries `git worktree list`
prints; this module only reads.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from agent_fleet_lib.errors import FleetError, remedy
from agent_fleet_lib.fleet_config import FleetConfig

from .herdr_ports import Run

REPOS = "repos"
SUBMODULE = re.compile(r'^\s*\[submodule\s+"(?P<name>[^"]*)"\s*\]\s*$')
PATH_KEY = re.compile(r"^\s*path\s*=\s*(?P<path>.+?)\s*$")


@dataclass(frozen=True)
class Repository:
    """One repository to count: its name, its folder, and whether it is a meta child that is not initialized."""

    name: str
    folder: Path
    missing: bool = False


def declared(root: Path) -> list[Repository]:
    """Return the checkouts under `repos/` that are whole repositories, in name order."""
    folder = root / REPOS
    found = sorted(folder.iterdir()) if folder.is_dir() else []
    return [Repository(path.name, path) for path in found if (path / ".git").is_dir()]


def children(config: FleetConfig) -> list[Repository]:
    """Return the children of the meta repository's inventory, in the order `.gitmodules` lists them."""
    meta = config.work_root / str(config.value("meta.path"))
    try:
        lines = (meta / ".gitmodules").read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError) as error:
        raise FleetError("config_invalid", f"the meta repository's .gitmodules cannot be read: {error}",
                         subject="meta.path", path=str(meta / ".gitmodules")) from error
    paths = [match["path"] for match in map(PATH_KEY.match, lines) if match]
    found = [Repository(Path(path).name, meta / path, not (meta / path / ".git").exists()) for path in paths]
    names = [item.name for item in found]
    twice = sorted({name for name in names if names.count(name) > 1})
    if twice:
        raise FleetError("config_invalid", f"two children of the meta repository share the name {twice[0]!r}",
                         subject=twice[0])
    return found


def repositories(config: FleetConfig) -> list[Repository]:
    """Return what the configuration declares: the meta children, else the checkouts under `repos/`."""
    return children(config) if config.value("meta") is not None else declared(config.work_root)


def _git(run: Run, environ: Mapping[str, str], folder: Path, *arguments: str) -> list[str]:
    status, out = run(["git", "-C", str(folder), *arguments], None, environ)
    if status:
        raise FleetError("count_failed", f"`git {' '.join(arguments)}` failed in {folder} with status {status}",
                         subject=str(folder))
    return [line for line in out.splitlines() if line.strip()]


def count(run: Run, environ: Mapping[str, str], repository: Repository) -> tuple[int, int]:
    """Return the number of branches and of worktrees of a repository, from git."""
    if repository.missing:
        raise FleetError("count_failed", f"the child {repository.name} is not initialized; run the `sync` recipe",
                         subject=repository.name, remedies=[remedy("initialize the child", ["just", "sync"])])
    branches = _git(run, environ, repository.folder, "for-each-ref", "--format=%(refname)", "refs/heads")
    listed = _git(run, environ, repository.folder, "worktree", "list", "--porcelain")
    return len(branches), sum(line.startswith("worktree ") for line in listed)
