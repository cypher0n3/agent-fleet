"""Running git in a folder: the one place the fleet tools call `git`.

Satisfies R-META-001 and R-META-007 (git is read live and never cached), and the rule that a value taken from a file,
such as a branch name in `.gitmodules`, never becomes a git option (the callers check it first and pass `--`).
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

from agent_fleet_lib.errors import FleetError

SHOWN = 400


def _run(folder: Path, args: tuple[str, ...]) -> subprocess.CompletedProcess:
    environment = {**os.environ, "LC_ALL": "C", "GIT_TERMINAL_PROMPT": "0"}
    try:
        return subprocess.run(["git", "-C", str(folder), *args], capture_output=True, text=True, check=False,
                              env=environment, stdin=subprocess.DEVNULL)
    except OSError as error:
        raise FleetError("git_failed", f"git cannot run: {error}", subject=str(folder)) from error


def result(folder: Path, *args: str) -> tuple[int, str]:
    """Run `git -C folder args` and return its exit status and its standard output without the final line break."""
    done = _run(folder, args)
    return done.returncode, done.stdout.rstrip("\n")


def succeeds(folder: Path, *args: str) -> bool:
    """Whether `git -C folder args` exits with status 0."""
    return not result(folder, *args)[0]


def output(folder: Path, *args: str) -> str:
    """Return the standard output of `git -C folder args`; a failure is `git_failed` with git's own words."""
    done = _run(folder, args)
    if done.returncode:
        words = (done.stderr or done.stdout).strip()[:SHOWN]
        raise FleetError("git_failed", f"git {' '.join(args[:2])} failed in {folder}: {words}", subject=str(folder),
                         command=["git", *args])
    return done.stdout.rstrip("\n")


def lines(folder: Path, *args: str) -> list[str]:
    """Return the lines of `output`, none for an empty answer."""
    text = output(folder, *args)
    return text.split("\n") if text else []
