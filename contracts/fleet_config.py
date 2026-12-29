"""The fleet configuration, kind agent-fleet-config (docs/specs/fleet-config.md, File Format).

Rules that need another file or a key comparison are checked by the tool, not here: a name is unique ignoring
case; `harness`, `role`, `captain`, and `backend` name existing entries; `root` and `meta.path` are relative and never
escape the work root; `layout` placeholders; `work_log.root` is absolute or starts `~/`; `fleet` holds no `@`;
`relays` are unique ignoring case; `meta.pin_owner` is an agent name or `captain`; `args` hold no credentials.
Map keys (agent, harness, and role names, `meta.gates`) cannot be pattern-checked in the schema subset.
"""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import Field

from .common import Record, Text

Name = Annotated[str, Field(pattern=r"^[A-Za-z][A-Za-z0-9_-]{0,31}$")]
Address = Annotated[str, Field(pattern=r"^[A-Za-z][A-Za-z0-9_-]{0,31}@[A-Za-z][A-Za-z0-9_-]{0,31}$",
                                json_schema_extra={"x-format": "address"})]
Strings = list[Text]
Unique = {"uniqueItems": True}


class Layout(Record):
    agents_file: Text | None = None
    inbox: Text | None = None


class Launch(Record):
    command: Strings
    env: dict[str, Text] | None = None
    final_args: Strings | None = None


class SettingArgs(Record):
    model: Strings | None = None
    effort: Strings | None = None
    backend: Strings | None = None


class QuitLine(Record):
    session: Text
    herdr: bool | None = None


class CurrentFile(Record):
    file: Text
    model: Text
    effort: Text


class CurrentScreen(Record):
    screen: Text


class Trust(Record):
    step: Literal["none", "prompt_per_folder", "trusted_workspaces"]
    record: Text | None = None
    form: Literal["claude_json", "codex_toml", "grok_toml", "cursor_marker", "trusted_list"] | None = None


class SessionFiles(Record):
    transcripts: Text
    running: Text
    memory: Text | None = None


class Harness(Record):
    command: Text | None = None
    launch: Launch | None = None
    start_args: Strings | None = None
    session_args: Strings | None = None
    setting_args: SettingArgs | None = None
    ready: Text | None = None
    title: Text | None = None
    naming: Text | None = None
    quit: Text | None = None
    quit_line: QuitLine | None = None
    exit_prompt: Text | None = None
    blocked_pattern: Text | None = None
    current: CurrentFile | CurrentScreen | None = None
    bang: bool | None = None
    trust: Trust | None = None
    verified: bool | None = None
    goal_loop: bool | None = None
    worker_only: bool | None = None
    stall_ignore: Strings | None = None
    stall_ignore_reason: Text | None = None
    compacting: Text | None = None
    session_scope: Literal["start_folder", "global"] | None = None
    session_files: SessionFiles | None = None
    meter_timeout_seconds: int | None = Field(None, ge=1)


class Agent(Record):
    purpose: str = Field(min_length=1, max_length=300)
    harness: Text
    role: Text | None = None
    lifetime: Literal["persistent", "on-call"] | None = None
    captain: Name | None = None
    lane: Name | None = None
    specializations: Text | Strings | None = None
    seat_dir: Text | None = None
    model: Text | None = None
    effort: Text | None = None
    backend: Text | Annotated[Strings, Field(json_schema_extra=Unique)] | None = None
    args: list[Text] | None = None


class Role(Record):
    purpose: Text
    subagent: Text | None = None
    dispatched: bool
    read_only: bool | None = None


class Meta(Record):
    path: Text
    worktree_layout: Literal["child-worktrees-in-meta", "siblings"] | None = None
    pin_owner: Text | None = None
    owner_questions: Text | None = None
    gates: dict[str, Text] | None = None


class Setup(Record):
    envoy: Literal["declined"] | None = None
    fleet_monitor: Literal["declined"] | None = None
    agent_relaunch: Literal["declined"] | None = None


class Mail(Record):
    drain_limit: int | None = Field(None, ge=1)


class WorkLog(Record):
    root: Text | None = None


class FleetConfigFile(Record):
    """The whole file."""

    schema_: Literal[1] = Field(alias="schema")
    kind: Literal["agent-fleet-config"]
    fleet: Text | None = None
    root: Text | None = None
    layout: Layout | None = None
    harnesses: dict[str, Harness] | None = None
    agents: dict[str, Agent] | None = None
    roles: dict[str, Role] | None = None
    relays: Annotated[list[Address], Field(json_schema_extra=Unique)] | None = None
    routine_work: Annotated[list[Literal["status-report", "read-only-check", "written-plan", "skills-sync"]],
                            Field(json_schema_extra=Unique)] | None = None
    meta: Meta | None = None
    setup: Setup | None = None
    mail: Mail | None = None
    work_log: WorkLog | None = None
