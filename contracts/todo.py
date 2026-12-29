"""The task board, kind agent-fleet-todo (docs/specs/task-management.md, File and Validation).

Rules that tie fields together (a reason exactly when cancelled, a claim only while in_progress, a status equal to
the last history entry) are checked by models.check_task, not here.
"""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from .common import Date, Identity, Instant, Record, RefName, Text

Status = Literal["pending", "in_progress", "blocked", "in_review", "done", "cancelled", "superseded", "duplicate"]


class Tracker(Record):
    type: Literal["github", "gitlab", "jira", "other"]
    url: Text | None = None


class BoardConfig(Record):
    """The board's settings; only ref_types and trackers."""

    ref_types: list[RefName] | None = Field(None, json_schema_extra={"uniqueItems": True})
    trackers: dict[str, Tracker] | None = None


class Meta(Record):
    title: Text | None = None
    created: Instant
    updated: Instant


class Ref(Record):
    type: RefName
    tracker: RefName | None = None
    id: Text
    url: Text | None = None


class HistoryEntry(Record):
    status: Status
    at: Instant
    actor: Identity
    reopen: Literal[True] | None = None
    historical: Literal[True] | None = None
    recorded_at: Instant | None = None


class Assignee(Identity):
    """An identity record; `requires_human_review` is valid for an agent assignee only (checked by the tool)."""

    requires_human_review: bool | None = None


class GateRun(Record):
    child: Text
    commit: Text
    command: Text
    exit_status: int
    at: Instant


class GateRequest(Record):
    child: Text
    commit: Text
    request: Text
    passed: bool
    at: Instant


class Claim(Record):
    by: Identity
    at: Instant


class Task(Record):
    id: Text | None = None
    title: Text
    description: str | None = None
    priority: Literal["low", "medium", "high", "critical"] | None = None
    depends_on: list[Text] | None = None
    files: list[Text] | None = None
    acceptance_criteria: list[Text] | None = None
    tags: list[Text] | None = None
    repos: list[Text] | None = Field(None, json_schema_extra={"uniqueItems": True})
    lands_together: Literal[True] | None = None
    refs: list[Ref] | None = None
    due: Date | None = None
    created: Instant | None = None
    historical: Literal[True] | None = None
    recorded_at: Instant | None = None
    subtasks: list[Task] | None = None
    gate_evidence: list[GateRun | GateRequest] | None = None
    status: Status
    status_history: list[HistoryEntry]
    blocked_reason: Text | None = None
    reason: Text | None = None
    superseded_by: Text | None = None
    duplicate_of: Text | None = None
    claim: Claim | None = None
    assignee: Assignee | None = None


class TodoFile(Record):
    """The whole file."""

    schema_: Literal[1] = Field(alias="schema")
    kind: Literal["agent-fleet-todo"]
    meta: Meta
    config: BoardConfig | None = None
    todos: list[Task]
