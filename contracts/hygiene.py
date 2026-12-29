"""The repository hygiene result, kind agent-fleet-hygiene (docs/specs/fleet-monitor.md, Quartermaster).

Written by `repo_hygiene.py` to the file `--result` names. `branches` and `worktrees` are the counts of
`git for-each-ref refs/heads` and `git worktree list` (the main worktree included); `over_cap` is true when a
count passes its cap.
"""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from .common import Instant, Record, Text


class Repository(Record):
    work_area: Text
    repository: Text
    branches: int = Field(ge=0)
    worktrees: int = Field(ge=0)
    branch_cap: int = Field(ge=1)
    worktree_cap: int = Field(ge=1)
    over_cap: bool


class HygieneFile(Record):
    """The whole file."""

    schema_: Literal[1] = Field(alias="schema")
    kind: Literal["agent-fleet-hygiene"]
    generated_at: Instant
    repositories: list[Repository]
