"""The fleet policy, kind agent-fleet-policy (docs/specs/fleet-monitor.md, Policy Format, Features, Liveness;
docs/specs/fleet-budget.md, Pools in Policy).

Rules that tie fields together are checked by the tool, not here:
- A fleet policy requires `wake_delay_minutes`, `captains`, `gates`, `stall`, `prompting`, `evergreen`, and
  `hang_watch`; a budget-only policy (a non-empty `quartermasters` list, no `captains`, no `admiral`) takes each from \
its
  default, so the schema leaves them optional. A default applies only when the key is absent.
- argv is a list of non-empty strings with the executable first. A policy names an agent by its name only; the
  tools resolve every agent inbox from the layout.
- A workspace is matched by its id or its label; when both are set and name different workspaces the tool warns
  each tick naming both (Captain Lookup and Seat Names, fleet-monitor.md).
- An acting admiral is listed in `captains` like any captain; the `admiral` record holds only `name` and
  `urgent_push`. `urgent_push` on a role wins over the top-level `urgent_push`.
- A duty holds `name`, `at` (a non-empty list), `result_file`, and `max_age_minutes`; duty names are unique.
- `quartermasters` is an ordered list of agent names that may include a captain's own name; an empty list means
  the admiral, and an empty list with no admiral means the captain. The `quartermaster` record holds only the
  role's own `urgent_push`.
- `spills_to` goes with a non-empty `models`, and `models` is refused without it; `members` entries each hold at
  least one key; pool names are unique; `allowance` requires a non-empty `cheap_models`, and `cheap_models` is a
  subset of `allowed_models` when both are set.
- `budget.grants` is refused. Budget watching and the pace check-in run when the policy declares pools; hygiene
  and seat watch always run in a fleet policy; a budget-only policy runs no hygiene and no seat watch.
- Operator-only budget keys are refused from inside a herdr pane.
- `prepend` and `append` wrap the wake body: the global text is outermost and the recipient text sits next to the
  body.
"""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from .common import AbsolutePath, Clock, Date, Record, RefName, Text

Argv = list[Text]
Channel = Literal["urgent_notes", "fyi_notes", "monitor_desktop", "push"]


class Window(Record):
    """From `start` up to but not including `end`; passes midnight when `start` is later than `end`."""

    start: Clock
    end: Clock


class Captain(Record):
    """One captain's name, work area, and workspaces."""

    name: RefName
    work_area: AbsolutePath
    workspace_id: Text | None = None
    workspace_label: Text | None = None
    worker_workspace_id: Text | None = None
    worker_workspace_label: Text | None = None
    admiral: RefName | None = None


class Admiral(Record):
    """The admiral's name and urgent push setting."""

    name: RefName
    urgent_push: Argv | None = None


class Quartermaster(Record):
    """A quartermaster's urgent push setting."""

    urgent_push: Argv | None = None


class Send(Record):
    """The settings for sending to a seat."""

    profile_drift_seconds: int | None = Field(None, ge=1)


class Subagents(Record):
    """The settings for subagents that wait."""

    waiting_seconds: int | None = Field(None, ge=0)


class Gates(Record):
    """The gate that holds a wake until enough other agents are working."""

    min_other_agents_working: int | None = Field(None, ge=0)


class Stall(Record):
    """When a seat counts as stalled: its seconds, hash lines, and evidence lines."""

    seconds: int | None = Field(None, ge=60)
    hash_lines: int | None = Field(None, ge=1)
    evidence_lines: int | None = Field(None, ge=1)


class HangWatch(Record):
    """How many missed ticks make a seat count as hung."""

    miss_ticks: int | None = Field(None, ge=1)


class Prompting(Record):
    """The settings for prompting a seat: its cooldown and stuck-input ticks."""

    cooldown_seconds: int | None = Field(None, ge=0)
    stuck_input_ticks: int | None = Field(None, ge=1)


class NoIdle(Record):
    """The window in which an outcome must follow to avoid an idle report."""

    outcome_window_minutes: int | None = Field(None, ge=1)


class Evergreen(Record):
    """The least number of units that must be queued."""

    min_units: int | None = Field(None, ge=0)


class Duty(Record):
    """One scheduled duty: its name, time, result file, and maximum age."""

    name: RefName
    at: list[Clock]
    result_file: Text
    max_age_minutes: int = Field(ge=1)


class Schedule(Record):
    """The scheduled duties."""

    duties: list[Duty] | None = None


class Backups(Record):
    """How many backups to keep."""

    keep: int | None = Field(None, ge=1)


class BackendCheck(Record):
    """How often a backend is checked and the limit on each check."""

    every_seconds: int | None = Field(None, ge=60)
    limit_seconds: int | None = Field(None, ge=1)


class Meter(Record):
    """The command that reads a pool's meter."""

    command: Argv


class Member(Record):
    """A pool member: a name pattern and a harness."""

    name_pattern: Text | None = None
    harness: Text | None = None


class AllowedModel(Record):
    """A model and the efforts it may run at."""

    model: Text
    efforts: list[Text] | None = None


class CheapModel(Record):
    """A model and effort counted as cheap."""

    model: Text
    effort: Text | None = None


class Allowance(Record):
    """The reserve and the cheap and allowed models of a pool."""

    reserve_percent: int | None = Field(None, ge=0, le=100)
    reserve_release_hours: int | None = Field(None, ge=0)
    cheap_models: list[CheapModel] | None = None
    allowed_models: list[AllowedModel] | None = None


class Pool(Record):
    """One budget pool: its name, unit, meter, members, and sharing."""

    name: RefName
    unit: Literal["percent", "amount"] | None = None
    money: bool | None = None
    meter: Meter | None = None
    members: list[Member] | None = None
    shared: bool | None = None
    spills_to: Text | None = None
    models: list[Text] | None = None
    stop_scope: Literal["workers", "all"] | None = None
    allowance: Allowance | None = None


class Budget(Record):
    """The budget settings: check intervals, jump points, and alert and pace percents."""

    watch_minutes: int | None = Field(None, ge=1)
    check_in_minutes: int | None = Field(None, ge=1)
    jump_points: float | None = Field(None, ge=0)
    amount_alert_percents: list[float] | None = None
    over_pace_percent: int | None = Field(None, ge=0)
    behind_pace_percent: int | None = Field(None, ge=0)
    pools: list[Pool] | None = None


class Fire(Record):
    """The channels allowed in each window for urgent and FYI alerts only; a channel left out of a window's list is
    blocked in it. The default for `quiet_hours` lists none, so urgent and FYI notes are held there."""

    work_hours: list[Channel] | None = None
    other: list[Channel] | None = None
    quiet_hours: list[Channel] | None = None


class Notify(Record):
    """`fire` governs urgent and FYI alerts. `emergency` lists the channels an emergency fires on in every window,
    bypassing `fire`; absent means both, and an empty list turns emergency notifications off."""

    fire: Fire | None = None
    emergency: list[Literal["monitor_desktop", "push"]] | None = Field(None, json_schema_extra={"uniqueItems": True})


class PromptText(Record):
    """Text added before and after a wake body; an absent or empty value adds nothing."""

    prepend: str | None = None
    append: str | None = None


class Prompt(PromptText):
    """The global pair wraps every wake; each recipient pair sits next to the wake body."""

    captain: PromptText | None = None
    quartermaster: PromptText | None = None
    admiral: PromptText | None = None


class PolicyFile(Record):
    """The whole file."""

    schema_: Literal[1] = Field(alias="schema")
    kind: Literal["agent-fleet-policy"]
    wake_delay_minutes: int | None = Field(None, ge=1)
    regular_duties_minutes: int | None = Field(None, ge=1)
    quiet_hours: Window | None = None
    work_hours: Window | None = None
    quiet_days: list[Date] | None = None
    urgent_push: Argv | None = None
    send: Send | None = None
    subagents: Subagents | None = None
    captains: list[Captain] | None = None
    admiral: Admiral | None = None
    quartermaster: Quartermaster | None = None
    quartermasters: list[RefName] | None = None
    gates: Gates | None = None
    stall: Stall | None = None
    hang_watch: HangWatch | None = None
    prompting: Prompting | None = None
    no_idle: NoIdle | None = None
    evergreen: Evergreen | None = None
    schedule: Schedule | None = None
    backups: Backups | None = None
    hygiene_cap: int | None = Field(None, ge=1)
    backend_check: BackendCheck | None = None
    budget: Budget | None = None
    notify: Notify | None = None
    prompt: Prompt | None = None
