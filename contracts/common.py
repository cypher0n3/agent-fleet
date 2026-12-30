"""Building blocks shared by the file-format contracts (docs/specs/agent-fleet-lib.md, File Envelope)."""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

Instant = Annotated[str, Field(pattern=r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}[+-]\d{2}:\d{2}$",
                               description="ISO 8601, local offset, whole seconds; never Z, never a fraction.",
                               json_schema_extra={"x-format": "instant"})]
Date = Annotated[str, Field(pattern=r"^\d{4}-\d{2}-\d{2}$")]
Text = Annotated[str, Field(min_length=1)]
RefName = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_-]{0,31}$")]
HexId = Annotated[str, Field(pattern=r"^([0-9a-f]{2})+$",
                             description="An id counter: lowercase hex in digit pairs, 00 before the first id, then 01 "
                                         "and on, widening a pair at a time (ff, then 0100).")]


def prefixed_id(prefix: str, what: str):
    """The type of an id made of a prefix letter, a hyphen, and a hex counter (`D-0f`)."""
    return Annotated[str, Field(pattern=rf"^{prefix}-([0-9a-f]{{2}})+$",
                                description=f"{what}: `{prefix}-` and a lowercase hex counter in digit pairs, from 01, "
                                            "widening a pair at a time (ff, then 0100).")]


CardId = prefixed_id("D", "A decision-log card id")
RulingId = prefixed_id("U", "A decision-log ruling id")
EntryId = prefixed_id("W", "A work-log entry id, restarting each day")
MessageId = prefixed_id("M", "A saved-message id")
Clock = Annotated[str, Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$", description="A local 24-hour HH:MM.")]
AbsolutePath = Annotated[str, Field(pattern=r"^/", description="An absolute path.")]


class Record(BaseModel):
    """A closed mapping: unknown keys are refused."""

    model_config = ConfigDict(extra="forbid")


class Identity(Record):
    """Who is assigned or acting; `harness` names a harness, a key of the harness definitions."""

    name: Text
    fleet: Text
    type: Text
    harness: Text | None = None


Scalar = str | float | bool


class EvidenceWhere(Record):
    """Where a quote of the user's words was said."""

    type: Literal["session", "pane", "channel", "file", "url"]
    ref: Text


class LastWindow(Record):
    """The result of the last closed window: its use, its target, and how far it fell short."""

    at: Instant
    used: float = Field(ge=0)
    target: float = Field(ge=0)
    short: float = Field(ge=0)
