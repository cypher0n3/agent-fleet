"""The task board, kind agent-fleet-todo (docs/specs/task-management.md, File and Validation).

`priority` is an integer from 0 to 9, lower is higher, and 0 means do this now; an absent priority reads as 5.
Rules that tie fields together (a reason exactly when cancelled, `replaced_by` exactly when superseded or duplicate,
a status equal to the last history entry) are checked by models.check_task, not here. A task has no `created`, no
claim, and no backdating marks: its creation time is its first history entry, and its claim is the last history
entry while the task is `in_progress`. A subtask has exactly a task's shape, nested at any depth.
Generated ids are `T-` and a lowercase hex counter in digit pairs (`T-01`, ..., `T-ff`, `T-0100`), drawn from one
file-wide counter, `meta.last_id` (the bare hex counter, written quoted, never reduced, subtasks included); an id
imported with `--id` may be any non-empty text, and the tool checks that ids are unique and that an id in `T-` form is
none above the counter. A task's path (`T-0f/T-14`) is computed for display and never stored. `directed_by` marks \
owner-directed work: the source of the user's words.
"""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from .common import Date, EvidenceWhere, HexId, Identity, Instant, Record, RefName, Text

Status = Literal["pending", "in_progress", "blocked", "in_review", "done", "cancelled", "superseded", "duplicate"]


class Tracker(Record):
    """An issue tracker: its type and address."""

    type: Literal["github", "gitlab", "jira", "other"]
    url: Text | None = None


class BoardConfig(Record):
    """The board's settings; only ref_types and trackers."""

    ref_types: list[RefName] | None = Field(None, json_schema_extra={"uniqueItems": True})
    trackers: dict[str, Tracker] | None = None


class Meta(Record):
    """The todo file's title, dates, and last id counter."""

    title: Text | None = None
    created: Instant
    updated: Instant
    last_id: HexId = Field(json_schema_extra={"x-id-counter": True},
                           description="The highest task counter assigned, subtasks included; 00 before any.")


class DirectedBy(Record):
    """The source of the user's words that directed the task; an agent sets it only when it can quote the user."""

    text: Text
    where: EvidenceWhere
    when: Instant


class Ref(Record):
    """A reference to an item in a tracker."""

    type: RefName
    tracker: RefName | None = None
    id: Text
    url: Text | None = None


class HistoryEntry(Record):
    """One status change of a task, with its time and actor."""

    status: Status
    at: Instant
    actor: Identity
    reopen: Literal[True] | None = None


class Assignee(Identity):
    """An identity record. A task goes to a human, an agent, or a lane (`type` `lane`, `name` the lane, no `harness`).
    `requires_human_review` is valid for an agent assignee only (checked by the tool)."""

    requires_human_review: bool | None = None


class GateRun(Record):
    """One gate run of a child: its commit, command, exit status, and time."""

    child: Text
    commit: Text
    command: Text
    exit_status: int
    at: Instant


class GateRequest(Record):
    """One request to run a child's gate, and whether it passed."""

    child: Text
    commit: Text
    request: Text
    passed: bool
    at: Instant


class Task(Record):
    """One task: its id, title, description, priority, dependencies, and acceptance criteria."""

    id: Text | None = None
    title: Text
    description: str | None = None
    priority: int | None = Field(None, ge=0, le=9)
    depends_on: list[Text] | None = None
    acceptance_criteria: list[Text] | None = None
    tags: list[Text] | None = None
    repos: list[Text] | None = Field(None, json_schema_extra={"uniqueItems": True})
    lands_together: Literal[True] | None = None
    refs: list[Ref] | None = None
    due: Date | None = None
    subtasks: list[Task] | None = None
    gate_evidence: list[GateRun | GateRequest] | None = None
    status: Status
    status_history: list[HistoryEntry]
    blocked_reason: Text | None = None
    reason: Text | None = None
    replaced_by: Text | None = None
    assignee: Assignee | None = None
    directed_by: DirectedBy | None = None


class TodoFile(Record):
    """The whole file."""

    schema_: Literal[1] = Field(alias="schema")
    kind: Literal["agent-fleet-todo"]
    meta: Meta
    config: BoardConfig | None = None
    todos: list[Task]
