"""The user's task settings, kind agent-fleet-todo-settings (docs/specs/task-management.md, Settings layers).

Holds the default reference types and trackers for the task tool, the same two keys as a board's `config`.
"""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from .common import Record, RefName
from .todo import Tracker


class TodoSettingsFile(Record):
    """The whole file."""

    schema_: Literal[1] = Field(alias="schema")
    kind: Literal["agent-fleet-todo-settings"]
    ref_types: list[RefName] | None = Field(None, json_schema_extra={"uniqueItems": True})
    trackers: dict[str, Tracker] | None = None
