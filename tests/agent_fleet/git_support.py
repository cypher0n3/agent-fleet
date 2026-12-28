"""Real git repositories for the tests: a throwaway repository, a child, and a meta repository with submodules.

Satisfies R-IMPL-005 (a dependency is run for real as a test instance with throwaway data): the tests run the
installed `git` against folders under a temporary directory and never read the user's own git configuration.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

IDENTITY = {"GIT_AUTHOR_NAME": "Test", "GIT_AUTHOR_EMAIL": "test@example.com", "GIT_COMMITTER_NAME": "Test",
            "GIT_COMMITTER_EMAIL": "test@example.com", "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_CONFIG_SYSTEM": os.devnull, "GIT_TERMINAL_PROMPT": "0"}


def git(folder: Path, *args: str, check: bool = True) -> str:
    """Run `git -C folder args` with a fixed identity and return its standard output without the final line break."""
    done = subprocess.run(["git", "-c", "protocol.file.allow=always", "-C", str(folder), *args], capture_output=True,
                          text=True, check=False, env={**os.environ, **IDENTITY})
    if check and done.returncode:
        raise AssertionError(f"git {' '.join(args)} failed: {done.stderr}")
    return done.stdout.rstrip("\n")


def commit(folder: Path, name: str = "file.txt", text: str = "x\n", message: str = "work") -> str:
    """Write a file, commit it, and return the new commit."""
    (folder / name).write_text(text, encoding="utf-8")
    git(folder, "add", name)
    git(folder, "commit", "-q", "-m", message)
    return git(folder, "rev-parse", "HEAD")


def init(folder: Path, branch: str = "main") -> Path:
    """Create a repository with one commit on `branch`."""
    folder.mkdir(parents=True, exist_ok=True)
    git(folder, "init", "-q", "-b", branch)
    commit(folder, "README.md", "hello\n", "start")
    return folder


def make_meta(root: Path, children: tuple[str, ...] = ("app", "lib"), gitignore: str = "") -> Path:
    """Create a meta repository at `root` whose submodules are the new repositories `children`."""
    init(root)
    (root / ".gitignore").write_text(gitignore, encoding="utf-8")
    sources = root.parent / f"{root.name}_sources"
    for name in children:
        init(sources / name)
        git(root, "submodule", "add", "-q", str(sources / name), name)
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "add children")
    return root
