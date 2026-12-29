"""The host-wide backend registry, kind agent-fleet-backend-registry (docs/specs/fleet-budget.md, Backends and
Backend Status).

Rules the tool checks, not the model: names unique; a `local` entry holds `endpoint` and a non-empty `models`;
`harnesses` only on a `cloud` entry; `reserved_for` required (and only) while `reserved`; `away_until` required while
`away`; `suspect_since` while `suspect`; each `lane_limits` `holder` unique; no entry holds credentials or account
identifiers.
"""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import Field

from .common import Instant, Record, Text

BackendName = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_-]{0,31}$")]
Ruling = Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9._-]*:[0-9]+$", description="`<log-id>:<number>`.")]


class Load(Record):
    type: Literal["prometheus", "ollama_ps"]
    path: Text
    metric: Text | None = None


class LaneLimit(Record):
    holder: Text
    lanes: int = Field(ge=0)
    agents: int | None = Field(None, ge=0)
    ruling: Ruling | None = None


class Backend(Record):
    name: BackendName
    type: Literal["local", "cloud"]
    lanes: int = Field(ge=1)
    status: Literal["available", "reserved", "away", "suspect"]
    reserved_for: Text | None = None
    away_until: Instant | None = None
    suspect_since: Instant | None = None
    last_check_at: Instant | None = None
    consecutive_failures: int | None = Field(None, ge=0)
    set_by: Text | None = None
    set_at: Instant | None = None
    endpoint: Text | None = None
    models: list[Text] | None = None
    load: Load | None = None
    harnesses: list[Text] | None = None
    notes: str | None = Field(None, max_length=500)
    lane_limits: list[LaneLimit] | None = None


class BackendRegistryFile(Record):
    """The whole file."""

    schema_: Literal[1] = Field(alias="schema")
    kind: Literal["agent-fleet-backend-registry"]
    backends: list[Backend]
