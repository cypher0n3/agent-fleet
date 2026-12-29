"""Building blocks shared by the file-format contracts (docs/specs/agent-fleet-lib.md, File Envelope)."""

from __future__ import annotations

from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

Instant = Annotated[str, Field(pattern=r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}[+-]\d{2}:\d{2}$",
                               description="ISO 8601, local offset, whole seconds; never Z, never a fraction.",
                               json_schema_extra={"x-format": "instant"})]
Date = Annotated[str, Field(pattern=r"^\d{4}-\d{2}-\d{2}$")]
Text = Annotated[str, Field(min_length=1)]
RefName = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_-]{0,31}$")]
Clock = Annotated[str, Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$", description="A local 24-hour HH:MM.")]
AbsolutePath = Annotated[str, Field(pattern=r"^/", description="An absolute path.")]


class Record(BaseModel):
    """A closed mapping: unknown keys are refused."""

    model_config = ConfigDict(extra="forbid")


class Identity(Record):
    """Who is assigned or acting."""

    name: Text
    fleet: Text
    type: Text
    harness: Text | None = None

Scalar = str | float | bool
