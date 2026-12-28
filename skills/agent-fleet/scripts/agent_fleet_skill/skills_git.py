"""The git side of `skills_sync.py`: the sync target, the behind count, and a fast-forward pull of the checkout.

Satisfies R-SETUP-009 (the target is the private fork setting, else the upstream of a branch other than `main`, else
`origin/main`, with a `Note:` or `Warning:` line that says which, and a refusal that names its remedies) and the
`pull` and `behind` rules of docs/specs/moved-specifications.md#skills-sync: `pull` fetches the target and
fast-forwards with `git merge --ff-only`, and never commits, resets, stashes, or discards anything.
"""

from __future__ import annotations

import os
import subprocess
from dataclasses import dataclass
from pathlib import Path

from agent_fleet_lib.errors import FleetError, remedy

REMOTE_KEY = "skills.privateFork.remote"
BRANCH_KEY = "skills.privateFork.branch"
DEFAULT_BRANCH = "priv"
FETCH_SECONDS = 300
FORK_COMMANDS = f"git config {REMOTE_KEY} REMOTE and git config {BRANCH_KEY} BRANCH, or just private-fork-setup URL"


def git(checkout: Path, *args: str, timeout: float | None = None) -> subprocess.CompletedProcess:
    """Run `git -C checkout args` and return the finished process; a prompt for a password is never shown."""
    return subprocess.run(["git", "-C", str(checkout), *args], capture_output=True, text=True, check=False,
                          timeout=timeout, env={**os.environ, "GIT_TERMINAL_PROMPT": "0"})


def refused(cause: str, fix: str) -> FleetError:
    """Return the error of a sync that changed nothing: the cause and the remedy in one message."""
    return FleetError("sync_refused", f"{cause}; {fix}", remedies=[remedy(fix)])


def _first_line(text: str) -> str:
    return next((line.strip() for line in text.splitlines() if line.strip()), "git gave no reason")


def _config(checkout: Path, key: str) -> str | None:
    found = git(checkout, "config", "--local", "--get", key)
    return found.stdout.strip() or None if not found.returncode else None


def current_branch(checkout: Path) -> str | None:
    """Return the checked-out branch, or None on a detached HEAD."""
    found = git(checkout, "symbolic-ref", "--short", "-q", "HEAD")
    return found.stdout.strip() or None if not found.returncode else None


@dataclass(frozen=True)
class Target:
    """What the checkout follows: a remote branch, why, and whether the checkout is on the branch that follows it."""

    remote: str
    branch: str
    via: str
    on_branch: bool
    current: str | None

    @property
    def ref(self) -> str:
        """The remote-tracking ref that is compared with and pulled."""
        return f"{self.remote}/{self.branch}"

    def lines(self) -> list[str]:
        """Return the `Note:` or `Warning:` line the target needs, if any, to print on standard error."""
        if self.via == "upstream":
            return [f"Note: following {self.ref}, the upstream of {self.current}; make it explicit with "
                    f"{FORK_COMMANDS}"]
        if self.via == "origin_main" and self.current != "main":
            return [f"Warning: the count compares with {self.ref}, not with what the checkout follows"]
        return []


def target(checkout: Path) -> Target:
    """Return the target: the private fork's branch, else the upstream of a non-`main` branch, else origin/main."""
    current = current_branch(checkout)
    remote = _config(checkout, REMOTE_KEY)
    if remote:
        branch = _config(checkout, BRANCH_KEY) or DEFAULT_BRANCH
        return Target(remote, branch, "private_fork", current == branch, current)
    if current and current != "main":
        upstream = _config(checkout, f"branch.{current}.remote")
        merge = _config(checkout, f"branch.{current}.merge")
        if upstream and upstream != "." and merge and merge.startswith("refs/heads/"):
            return Target(upstream, merge.removeprefix("refs/heads/"), "upstream", True, current)
    return Target("origin", "main", "origin_main", current == "main", current)


def switch_remedy(wanted: Target) -> str:
    """Return the remedy of a checkout that is not on the target's branch."""
    if wanted.via == "origin_main":
        return (f"switch to main, set the private fork ({FORK_COMMANDS}), or give the branch an upstream "
                f"with git branch --set-upstream-to")
    return f"switch to {wanted.branch} with git switch {wanted.branch}"


def dirty(checkout: Path) -> bool:
    """Whether `git status --porcelain` shows a local change, tracked or untracked."""
    return bool(git(checkout, "status", "--porcelain").stdout.strip())


def head(checkout: Path) -> str:
    """Return the commit `HEAD` names."""
    return git(checkout, "rev-parse", "HEAD").stdout.strip()


def behind(checkout: Path, wanted: Target) -> int | None:
    """Return how many commits the target, as last fetched, is ahead of `HEAD`, or None when it cannot be counted."""
    found = git(checkout, "rev-list", "--count", f"HEAD..{wanted.ref}")
    return int(found.stdout.strip()) if not found.returncode else None


def fetch(checkout: Path, wanted: Target) -> None:
    """Fetch the target branch into its remote-tracking ref, or refuse naming the cause."""
    refspec = f"+refs/heads/{wanted.branch}:refs/remotes/{wanted.remote}/{wanted.branch}"
    fix = f"check the remote {wanted.remote} and the network, then run again"
    try:
        found = git(checkout, "fetch", "--quiet", wanted.remote, refspec, timeout=FETCH_SECONDS)
    except subprocess.TimeoutExpired as error:
        raise refused(f"git fetch of {wanted.ref} did not finish within {FETCH_SECONDS} seconds", fix) from error
    if found.returncode:
        raise refused(f"git fetch of {wanted.ref} failed: {_first_line(found.stderr)}", fix)


@dataclass(frozen=True)
class Pulled:
    """The outcome of a pull: where `HEAD` was and is."""

    old: str
    new: str

    @property
    def moved(self) -> bool:
        """Whether the pull moved `HEAD`."""
        return self.old != self.new


def require_branch(checkout: Path, wanted: Target) -> None:
    """Refuse a checkout that is on another branch than the target's, or detached."""
    if not wanted.on_branch:
        where = f"on {wanted.current}" if wanted.current else "on a detached HEAD"
        raise refused(f"the checkout {checkout} is {where}, not on the branch that follows {wanted.ref}",
                      switch_remedy(wanted))


def pull(checkout: Path, wanted: Target) -> Pulled:
    """Fetch the target and fast-forward the checkout to it; anything it cannot do changes nothing and is refused."""
    require_branch(checkout, wanted)
    fetch(checkout, wanted)
    old = head(checkout)
    if git(checkout, "merge-base", "--is-ancestor", "HEAD", wanted.ref).returncode:
        raise refused(f"the checkout has local commits that {wanted.ref} lacks",
                      f"push or move them to a branch, then reset to {wanted.ref}")
    merged = git(checkout, "merge", "--ff-only", "--quiet", wanted.ref)
    if merged.returncode:
        raise refused(f"git refused the fast-forward to {wanted.ref}: {_first_line(merged.stderr)}",
                      "commit or discard the local changes to the files the pull updates, then run again")
    return Pulled(old, head(checkout))


def changes(checkout: Path, old: str, new: str) -> tuple[list[str], list[str]]:
    """Return the one-line subjects of the commits `old..new` and the files they touched."""
    subjects = git(checkout, "log", "--format=%s", f"{old}..{new}").stdout.splitlines()
    files = git(checkout, "diff", "--name-only", old, new).stdout.splitlines()
    return subjects, files
