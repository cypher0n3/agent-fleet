"""The fleet configuration, kind agent-fleet-config (docs/specs/fleet-config.md, File Format), and the thin
pointer file `fleets.yaml`, kind agent-fleet-fleets.

Rules that need another file or a key comparison are checked by the tool, not here: a name is unique ignoring
case; `harness`, `captain`, and `backend` name existing entries; `paths.agents` and `meta.path` are relative and
never escape the work root; `paths.inboxes` placeholders; `fleet` holds no `@` and equals the `fleets.yaml` key; \
`relays`
keys are `name@fleet` addresses unique ignoring case. A role is any name; the closed fleet-role list is code.
Map keys (agent names, relay addresses, fleet names, `meta.gates`) cannot be pattern-checked in the schema subset.
"""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import Field

from .common import Record, Text

Name = Annotated[str, Field(pattern=r"^[A-Za-z][A-Za-z0-9_-]{0,31}$")]
Strings = list[Text]
UNIQUE = {"uniqueItems": True}


class Paths(Record):
    """Repoints a standard path; a value is absolute, starts `~/`, or is relative to the work root, and `inboxes` is a
    template relative to the work root with the placeholders `{Name}`, `{name}`, and `{root}`. `agents` is the
    fleet's agents folder, default `agents`, relative to the work root and never absolute or escaping it; the
    placeholder `{root}` stands for it."""

    agents: Text | None = None
    todos: Text | None = None
    inboxes: Text | None = None
    work_log: Text | None = None
    decision_log: Text | None = None
    backend_registry: Text | None = None


class Agent(Record):
    """One agent of the fleet: its purpose, harness, role, lifetime, captain, and lane."""

    purpose: str = Field(min_length=1, max_length=300)
    harness: Text
    role: Text | None = None
    lifetime: Literal["persistent", "on-call"] | None = None
    captain: Name | None = None
    lane: Name | None = None
    model: Text | None = None
    effort: Text | None = None
    backend: Text | Annotated[Strings, Field(json_schema_extra=UNIQUE)] | None = None


class Meta(Record):
    """The meta repository settings: its path, worktree layout, and gates."""

    path: Text
    worktree_layout: Literal["child-worktrees-in-meta", "siblings"] | None = None
    gates: dict[str, Text] | None = None


class Setup(Record):
    """The setup choices for the envoy, the fleet monitor, and agent relaunch."""

    envoy: Literal["declined"] | None = None
    fleet_monitor: Literal["declined"] | None = None
    agent_relaunch: Literal["declined"] | None = None


class HostLoad(Record):
    """The host's load limits for this fleet (docs/specs/fleet-config.md, File Format)."""

    work_hours_max_working: int | None = Field(None, ge=1)
    heavy_run_lock: bool | None = None
    min_free_gb: float | None = Field(None, ge=0)


class FleetConfigFile(Record):
    """The whole file."""

    schema_: Literal[1] = Field(alias="schema")
    kind: Literal["agent-fleet-config"]
    fleet: Text | None = None
    paths: Paths | None = None
    agents: dict[str, Agent] | None = None
    relays: dict[str, Text] | None = Field(None, description="Map of `agent@fleet` to the scope it may relay.")
    meta: Meta | None = None
    setup: Setup | None = None
    host_load: HostLoad | None = None


class FleetEntry(Record):
    """Where one fleet's folder is."""

    folder: Text


class FleetsFile(Record):
    """The whole `fleets.yaml`: the one stable place every fleet's files are found from."""

    schema_: Literal[1] = Field(alias="schema")
    kind: Literal["agent-fleet-fleets"]
    fleets: dict[str, FleetEntry]
