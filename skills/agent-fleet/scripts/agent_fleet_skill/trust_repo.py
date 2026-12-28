"""The main checkout of a home: the folder the trust switch asks the TUI's own record about.

Satisfies docs/specs/fleet-config.md#the-trust-switch (The main checkout): `git rev-parse --show-toplevel
--path-format=absolute --git-common-dir` in the home, then `git worktree list --porcelain` against that common
directory. The main checkout is the first entry of the list, and the home's top-level folder must itself be an entry.
A bare repository, a home outside a repository, a failed git command, or a missing git program has none.
"""

from __future__ import annotations

import subprocess
from pathlib import Path


def _git(*argv: str, cwd: Path | None = None) -> list[str] | None:
    try:
        done = subprocess.run(["git", *argv], capture_output=True, text=True, check=False, cwd=cwd)
    except OSError:
        return None
    return None if done.returncode else done.stdout.splitlines()


def _worktrees(common: str) -> list[str] | None:
    """Return the worktree paths of the repository whose common directory is `common`, or None for a bare one."""
    found = _git(f"--git-dir={common}", "worktree", "list", "--porcelain")
    if found is None or "bare" in found:
        return None
    return [line.split(" ", 1)[1] for line in found if line.startswith("worktree ")]


def main_checkout(home: Path) -> Path | None:
    """Return the main checkout of the repository holding `home`, or None when the home has no usable one."""
    paths = _git("rev-parse", "--show-toplevel", "--path-format=absolute", "--git-common-dir", cwd=home)
    if paths is None or len(paths) != 2:
        return None
    worktrees = _worktrees(paths[1])
    if not worktrees or paths[0] not in worktrees:
        return None
    return Path(worktrees[0])
