"""The host-wide backend registry, kind agent-fleet-backend-registry (docs/specs/fleet-budget.md, Backend Registry).

Configuration only: a backend's status is state and lives in `seats.yaml` (contracts/seats.py).
Rules the tool checks, not the model: names unique; a `local` entry holds `endpoint` and a non-empty `models`;
`harnesses` only on a `cloud` entry; each `lane_limits` `holder` (the fleet name) unique; no entry holds credentials
or account identifiers.
"""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import Field

from .common import Record, Text

BackendName = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_-]{0,31}$")]
Ruling = Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9._-]*:U-([0-9a-f]{2})+$", description="`<log-id>:U-<hex>`.")]


class Load(Record):
    """How a backend's load is read: a type, a path, and a metric."""

    type: Literal["prometheus", "ollama_ps"]
    path: Text
    metric: Text | None = None


class LaneLimit(Record):
    """A limit on how many agents may use the lanes of a backend at once."""

    holder: Text
    lanes: int = Field(ge=0)
    agents: int | None = Field(None, ge=0)
    ruling: Ruling | None = None


class Backend(Record):
    """One backend entry: its name, type, lanes, endpoint, models, and load."""

    name: BackendName
    type: Literal["local", "cloud"]
    lanes: int = Field(ge=1)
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
