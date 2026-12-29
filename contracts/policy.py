"""The fleet policy, kind agent-fleet-policy (docs/specs/fleet-monitor.md, Policy Format, Features, Liveness;
docs/specs/fleet-budget.md, Pools in Policy).

Rules that tie fields together are checked by the tool, not here:
- A fleet policy requires `tick_seconds`, `captains`, `work`, `gates`, `stall`, `prompting`, `evergreen`, `log`,
  and `hang_watch`; a budget-only policy (a `quartermaster` section, no `captains`, no `admiral`) takes each from
  its default, so the schema leaves them optional. A default applies only when the key is absent.
- argv is a list of non-empty strings with the executable first; an inbox is the path of a directory.
- A captain sets `quartermaster` with `quartermaster_inbox`, and `admiral` with `admiral_inbox`, both or neither;
  `workspace_id` is used only when `workspace_label` is absent.
- On the admiral, `work_area`, `workspace_id`, and `worker_workspace_id` are set together for an acting captain.
- A duty holds exactly one of `every_minutes` or `at` (a non-empty list); duty names are unique.
- `prompt` holds the fixed keys below and the dynamic keys `duty:<name>`, with `<name>` a configured
  `schedule.duties[].name`; the schema subset has no pattern-keyed maps, so `prompt` accepts any extra string
  key and the tool refuses a `duty:` key for an unconfigured duty and any other unknown key.
- `spills_to` goes with a non-empty `models`, and `models` is refused without it; `members` entries each hold at
  least one key; pool names are unique; `fleet_override` may only lower the allowance and is refused on a pool
  with no allowance; `allowance` requires a non-empty `cheap_models`.
- `budget.grants` is refused; features `budget_watch`, `budget_check_in` default on only when the policy
  declares pools, and a budget-only policy that turns on `hygiene` or `seat_watch` is refused.
- Operator-only budget keys are refused from inside a herdr pane; `liveness.watchdog_seconds` is restart-only.
- `title_max` and `body_max` are characters; `meter.timeout_seconds` defaults per the members' TUI definitions, else 10.
"""

from __future__ import annotations

from typing import Literal

from pydantic import ConfigDict, Field

from .common import AbsolutePath, Clock, Date, Record, RefName, Text

Argv = list[Text]
Inbox = AbsolutePath


class QuietWindow(Record):
    """From `start` up to but not including `end`; passes midnight when `start` is later than `end`."""

    start: Clock
    end: Clock


class Hygiene(Record):
    branch_cap: int | None = Field(None, ge=1)
    worktree_cap: int | None = Field(None, ge=1)


class EventLog(Record):
    max_entries: int | None = Field(None, ge=100)


class Captain(Record):
    name: RefName
    work_area: AbsolutePath
    inbox: Inbox | None = None
    workspace_id: Text | None = None
    workspace_label: Text | None = None
    worker_workspace_id: Text | None = None
    quartermaster: RefName | None = None
    quartermaster_inbox: Inbox | None = None
    admiral: RefName | None = None
    admiral_inbox: Inbox | None = None


class Admiral(Record):
    name: RefName
    inbox: Inbox
    operator_inbox: Inbox
    urgent_push: Argv | None = None
    work_area: AbsolutePath | None = None
    workspace_id: Text | None = None
    worker_workspace_id: Text | None = None
    workspace_label: Text | None = None
    hygiene: Hygiene | None = None
    event_log: EventLog | None = None


class Quartermaster(Record):
    name: RefName
    inbox: Inbox
    operator_inbox: Inbox
    urgent_push: Argv | None = None
    hygiene: Hygiene | None = None
    event_log: EventLog | None = None


class Send(Record):
    profile_drift_seconds: int | None = Field(None, ge=1)


class Subagents(Record):
    waiting_seconds: int | None = Field(None, ge=0)


class Work(Record):
    todos: Text | None = None
    statuses: list[Text] | None = None
    assignee_types: list[Text] | None = None


class Gates(Record):
    min_other_agents_working: int | None = Field(None, ge=0)


class Stall(Record):
    seconds: int | None = Field(None, ge=60)
    hash_lines: int | None = Field(None, ge=1)
    evidence_lines: int | None = Field(None, ge=1)


class HangWatch(Record):
    file: Text | None = None
    min_minutes_between_wakes: int | None = Field(None, ge=1)
    miss_ticks: int | None = Field(None, ge=1)


class Prompting(Record):
    cooldown_seconds: int | None = Field(None, ge=0)
    max_prompts_per_hour: int | None = Field(None, ge=1)
    duty_seconds: int | None = Field(None, ge=60)
    check_in_delay_bound_seconds: int | None = Field(None, ge=60)
    stuck_input_ticks: int | None = Field(None, ge=1)
    wake_file_ttl_seconds: int | None = Field(None, ge=1)
    wake_file_retention_days: int | None = Field(None, ge=1)


class NoIdle(Record):
    outcome_window_minutes: int | None = Field(None, ge=1)
    missing_captain_refire_hours: int | None = Field(None, ge=1)


class Evergreen(Record):
    min_units: int | None = Field(None, ge=0)


class Duty(Record):
    name: RefName
    result_file: Text
    max_age_minutes: int = Field(ge=1)
    every_minutes: int | None = Field(None, ge=1)
    at: list[Clock] | None = None


class Schedule(Record):
    duties: list[Duty] | None = None
    quiet_hours: QuietWindow | None = None


class Backups(Record):
    keep: int | None = Field(None, ge=1)


class Log(Record):
    max_entries: int | None = Field(None, ge=100)


class Backends(Record):
    registry: Text | None = None
    holders: list[Text] | None = None
    timeout_seconds: int | None = Field(None, ge=1)


class BackendCheck(Record):
    every_seconds: int | None = Field(None, ge=60)
    limit_seconds: int | None = Field(None, ge=1)


class Meter(Record):
    command: Argv
    step: float | None = Field(None, ge=0)
    timeout_seconds: int | None = Field(None, ge=1)
    max_age_seconds: int | None = Field(None, ge=1)


class Member(Record):
    name_pattern: Text | None = None
    tui: Text | None = None


class AllowedModel(Record):
    model: Text
    efforts: list[Text] | None = None


class CheapModel(Record):
    model: Text
    effort: Text | None = None


class Allowance(Record):
    reserve_percent: int | None = Field(None, ge=0, le=100)
    reset_eve_hours: int | None = Field(None, ge=0)
    cheap_models: list[CheapModel] | None = None
    burn_check_minutes: int | None = Field(None, ge=1)


class Pool(Record):
    name: RefName
    unit: Literal["percent", "amount"] | None = None
    money: bool | None = None
    window_hours: float | None = Field(None, ge=1)
    meter: Meter | None = None
    members: list[Member] | None = None
    coordinators: list[Text] | None = None
    coordination_only: bool | None = None
    shared: bool | None = None
    spills_to: Text | None = None
    models: list[Text] | None = None
    allowed_models: list[AllowedModel] | None = None
    stop_scope: Literal["workers", "all"] | None = None
    stop_mode: Literal["finish", "hard"] | None = None
    amount_alert_percents: list[float] | None = None
    allowance: Allowance | None = None
    fleet_override: Allowance | None = None


class Budget(Record):
    breach_margin_points: float | None = Field(None, ge=0)
    jump_points: float | None = Field(None, ge=0)
    restop_points: float | None = Field(None, ge=0)
    reset_near_points: float | None = Field(None, ge=0)
    reset_expiry_days: float | None = Field(None, ge=0)
    meter_down_reads: int | None = Field(None, ge=1)
    amount_alert_percents: list[float] | None = None
    over_pace_percent: int | None = Field(None, ge=0)
    behind_pace_percent: int | None = Field(None, ge=0)
    small_adjustment_max_percent: int | None = Field(None, ge=0)
    quiet_hours: QuietWindow | None = None
    quiet_days: list[Date] | None = None
    pools: list[Pool] | None = None


class Feature(Record):
    enabled: bool | None = None
    every_minutes: int | None = Field(None, ge=1)


class SeatWatchFeature(Record):
    enabled: bool | None = None


class Features(Record):
    budget_watch: Feature | None = None
    budget_check_in: Feature | None = None
    hygiene: Feature | None = None
    seat_watch: SeatWatchFeature | None = None


class Liveness(Record):
    watchdog_seconds: int | None = Field(None, ge=60)


class UrgentNotes(Record):
    per_sender_seconds: int | None = Field(None, ge=0)
    quiet_hours: Literal["send", "hold"] | None = None


class FyiNotes(Record):
    per_fleet_seconds: int | None = Field(None, ge=0)
    quiet_hours: Literal["hold", "send", "drop"] | None = None


class Notes(Record):
    title_max: int | None = Field(None, ge=1, le=200)
    body_max: int | None = Field(None, ge=1, le=400)
    urgent: UrgentNotes | None = None
    fyi: FyiNotes | None = None


class Notify(Record):
    desktop: Literal["auto", "on", "off"] | None = None
    urgency: Literal["low", "normal", "critical"] | None = None
    hung_excerpt: bool | None = None
    quiet_hours: QuietWindow | None = None
    notes: Notes | None = None


class Prompt(Record):
    """Text overrides; an absent or empty value means the built-in text."""

    model_config = ConfigDict(extra="allow")
    __pydantic_extra__: dict[str, str]

    header: str | None = None
    verify_pointer: str | None = None
    evidence_pointer: str | None = None
    backend_pointer: str | None = None
    review_pointer: str | None = None
    duties_pointer: str | None = None
    no_idle_violation: str | None = None


class PolicyFile(Record):
    """The whole file."""

    schema_: Literal[1] = Field(alias="schema")
    kind: Literal["agent-fleet-policy"]
    tick_seconds: int | None = Field(None, ge=10)
    send: Send | None = None
    subagents: Subagents | None = None
    captains: list[Captain] | None = None
    admiral: Admiral | None = None
    quartermaster: Quartermaster | None = None
    work: Work | None = None
    gates: Gates | None = None
    stall: Stall | None = None
    hang_watch: HangWatch | None = None
    prompting: Prompting | None = None
    no_idle: NoIdle | None = None
    evergreen: Evergreen | None = None
    schedule: Schedule | None = None
    backups: Backups | None = None
    log: Log | None = None
    backends: Backends | None = None
    backend_check: BackendCheck | None = None
    budget: Budget | None = None
    features: Features | None = None
    liveness: Liveness | None = None
    notify: Notify | None = None
    prompt: Prompt | None = None
