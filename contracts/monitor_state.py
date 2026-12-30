"""The monitor state, kind agent-fleet-monitor-state (docs/specs/fleet-monitor.md, Monitor State).

One file per fleet; each top-level key has one owning module that writes it under the file's lock. A key is
absent until its owner first writes it, except `meta`. Rules that tie fields together are checked by the tool,
not here:
- `daemon.backoff_seconds` only in `backing_off`; `run.clean_stop` only ever true, absent until an orderly stop.
- A seat's `blocked_cause` is stored only in `blocked` and `unknown_cause` only in `unknown`; `herdr_status` only
  when herdr's string is none of `working`, `idle`, `done`, `blocked`, `unknown`; `session` is `known` with an
  `id`, `pending` with a `since`, or `unknown` (Seat Session, fleet-config.md).
- A captain's `stuck.draft_hash` and `ticks` are absent in `clear`, and `card_key` is only in `card_open`.
- A degraded record's `component` and `condition` pair is `<component>.<condition>[.<subject>]` as its map key;
  `send` holds `profile_drift` only; `end_condition` is only on `hung_pane`, `missing_captain`, and
  `board_unparsable`, whose `subject` is the captain name.
- A check's `notified_at` is set when the operator rung has sent its urgent notification; `digest` is absent for a
  duty check.
- `pressure.calm_since` is only on a Linux hold and `calm_samples` only on a macOS hold.
- A wake's `file` is only for form `file`, and its `unconfirmed` only for state `ambiguous`.
- A queue item's key is its task id; `message_id` and `unconfirmed` are only on a `sending` item, and `target` is a \
seat name or a
  lane written `+<lane>`.
- An `ok` reading holds `type`, `used`, `start`, `resets`, `drift`, and `early_reset`, and `used` is a percent of
  the window (0 to 1000) for `used_percent`, else an amount; an `unreadable` reading holds `error`.
Map keys (`name@fleet`, `<scope>:<subject>`, pool names, ids) cannot be pattern-checked in the schema subset.
"""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from .common import AbsolutePath, Instant, MessageId, Record, Text

Level = Literal["emergency", "urgent", "fyi"]
CheckState = Literal["no_check", "window_open", "reprompt_owed", "admiral_notified", "operator_notified",
                     "hung_before_wake", "reset"]


class Meta(Record):
    """The monitor state file's creation and update times."""

    created: Instant
    updated: Instant


class Heartbeat(Record):
    """The monitor's last heartbeat and when the next tick is due."""

    at: Instant
    next_tick_due: Instant


class Daemon(Record):
    """The state of the monitor daemon, since when, and its backoff."""

    state: Literal["starting", "running", "backing_off", "stopped"]
    since: Instant
    backoff_seconds: int | None = Field(None, ge=1)


class Run(Record):
    """One run of the monitor: its id, start, and whether it stopped cleanly."""

    id: Text
    started_at: Instant
    clean_stop: Literal[True] | None = None


class FeatureStart(Record):
    """When a monitor feature last started."""

    last_start_at: Instant


class Features(Record):
    """The start times of each monitor feature."""

    budget_watch: FeatureStart | None = None
    budget_check_in: FeatureStart | None = None
    hygiene: FeatureStart | None = None
    seat_watch: FeatureStart | None = None


class Session(Record):
    """The state and id of a seat's session."""

    state: Literal["known", "pending", "unknown"]
    id: Text | None = None
    since: Instant | None = None


class SeatWatch(Record):
    """How many times in a row a seat was missing."""

    misses: int = Field(ge=0)


class Seat(Record):
    """The watched state of one seat: its state, cause, herdr status, and output hash."""

    state: Literal["working", "ready", "blocked", "unknown"]
    blocked_cause: Literal["dialog", "screen_pattern", "idle_with_work"] | None = None
    unknown_cause: Literal["unclassified", "missing_field", "pane_without_agent"] | None = None
    herdr_status: Text | None = None
    output_hash: Text | None = None
    since: Instant | None = None
    pane: Text | None = None
    harness: Text | None = None
    session: Session | None = None
    watch: SeatWatch | None = None


class SeatAnchor(Record):
    """The herdr server, pane, terminal, harness, directory, and session that anchor a seat."""

    server_instance: Text
    pane_id: Text
    terminal_id: Text
    harness: Text
    cwd: AbsolutePath
    session: Text | None = None
    unrestored: Instant | None = None


class Backoff(Record):
    """A retry delay and the time it lasts until."""

    delay_seconds: int = Field(ge=1)
    until: Instant


class CaptainBackoff(Record):
    """The backoffs for looking up a captain and for sending to it."""

    lookup: Backoff | None = None
    send: Backoff | None = None


class Pacing(Record):
    """When the captain was last woken."""

    last_wake_at: Instant


class Hold(Record):
    """The reasons the captain's wakes are held."""

    reasons: list[Text]


class Dispatch(Record):
    """When work was last pending and what was running then."""

    last_work_pending_at: Instant
    running_at_last_work_pending: int = Field(ge=0)


class RoutineDuties(Record):
    """When routine duties were first seen and last woken."""

    first_seen_at: Instant
    last_wake_at: Instant | None = None


class DutyWake(Record):
    """When a duty last woke the captain."""

    last_wake_at: Instant


class Stuck(Record):
    """A captain's stuck-input state: its draft hash, tick count, and card key."""

    state: Literal["clear", "counting", "card_open"]
    draft_hash: Text | None = None
    ticks: int | None = Field(None, ge=1)
    card_key: Text | None = None


class Captain(Record):
    """The monitor's state for one captain: its backoff, pacing, hold, dispatch, and duties."""

    state: Literal["found", "missing"]
    backoff: CaptainBackoff | None = None
    pacing: Pacing | None = None
    hold: Hold | None = None
    dispatch: Dispatch | None = None
    routine_duties: RoutineDuties | None = None
    duty_wakes: dict[str, DutyWake] | None = None
    stuck: Stuck | None = None


class Degraded(Record):
    """A component that runs degraded, with its condition, subject, detail, and end condition."""

    component: Literal["fleet-monitor", "seat-watch", "notifier", "send"]
    condition: Literal["herdr_unreachable", "old_format_file", "policy_invalid_reload", "heartbeat_stale",
                       "seat_watch_stream_dropped", "state_file_unwritable", "profile_drift", "notifier_missing",
                       "notifier_failing", "notifier_session_unreachable",
                       "hung_pane", "missing_captain",
                       "board_unparsable"]
    since: Instant
    subject: Text | None = None
    detail: Text | None = None
    end_condition: Literal["lookup", "delivery"] | None = None


class Check(Record):
    """One monitor check: its scope, subject, state, and the wakes it caused."""

    scope: Literal["captain", "duty", "admiral_duty"]
    subject: Text
    state: CheckState
    trigger_reason: Text
    wake_ids: list[Text]
    wake_at: Instant
    due_at: Instant
    digest: Text | None = None
    outcome: Text | None = None
    flagged: bool
    reset_outcome: Literal["board", "notional", "blocked_card", "motion", "fleet_full", "minimum_working",
                           "duty_acted", "duty_escalated", "duty_none_needed"] | None = None
    miss_count: int = Field(ge=0)
    rung: Literal["none", "reprompt", "admiral", "operator"]
    notified_at: Instant | None = None


class ReasonRef(Record):
    """A reason code and its subject."""

    code: Text
    subject: Text | None = None


class Wake(Record):
    """One wake of an actor: its role, reasons, form, and first attempt."""

    actor: Text
    role: Literal["captain", "quartermaster", "admiral"]
    reasons: list[ReasonRef]
    form: Literal["inline", "file"]
    file: AbsolutePath | None = None
    first_attempt_at: Instant
    state: Literal["ambiguous", "acknowledged", "superseded", "abandoned"]
    unconfirmed: Literal[True] | None = None
    outcome: Text | None = None


class HeldNote(Record):
    """A note held back from the screen, with its key, cause, level, and sender."""

    key: Text
    at: Instant
    cause: Literal["window", "rate_limit"]
    level: Level
    sender: Text
    title: Text
    body: Text
    link: Text | None = None


class RecentNote(Record):
    """A note shown recently, with its key, time, level, and sender."""

    key: Text
    at: Instant
    level: Level
    sender: Text


class Notes(Record):
    """The last note shown and the notes held and recently shown."""

    last_shown: Instant | None = None
    held: list[HeldNote]
    recent: list[RecentNote]


class OkReading(Record):
    """A readable meter reading of a pool: its type, amount used, and window."""

    read_at: Instant
    result: Literal["ok"]
    dry_run: Literal[True] | None = None
    type: Literal["used_percent", "used_amount", "balance_amount"]
    used: float = Field(ge=0)
    start: Instant
    resets: Instant
    drift: Literal["moved", "none"]
    early_reset: bool
    free_resets: int | None = Field(None, ge=0)
    applicable: bool | None = None
    free_expires: Instant | None = None


class UnreadableReading(Record):
    """A meter reading that could not be read, with its error."""

    read_at: Instant
    result: Literal["unreadable"]
    dry_run: Literal[True] | None = None
    error: Literal["command_failed", "command_timeout", "invalid_output"]


Reading = OkReading | UnreadableReading


class PoolReadings(Record):
    """The latest readings of a pool, by kind."""

    latest: Reading | None = None
    latest_ok: Reading | None = None
    latest_live: Reading | None = None
    latest_settled: Reading | None = None
    last_no_drift: Reading | None = None
    day_start: Reading | None = None
    recent: list[Reading]


class NotionalSeat(Record):
    """A seat counted in a pool's notional use: its harness, model, effort, backend, and use."""

    harness: Text
    model: Text
    effort: Text
    backend: Text | None = None
    started_at: Instant
    used: float


class BurnCheck(Record):
    """The start and use of a burn-rate check."""

    started_at: Instant
    used: float


class Burn(Record):
    """The measured burn rate in points per hour for a model and effort."""

    model: Text
    effort: Text | None = None
    points_per_hour: list[float]


class PoolNotional(Record):
    """A pool's notional seats, burn check, and burn rates."""

    seats: dict[str, NotionalSeat]
    burn_check: BurnCheck | None = None
    burn: list[Burn]


class QueueItem(Record):
    """One queued dispatch (docs/specs/fleet-monitor.md, Dispatch and Queue); the task's priority is read from the
    board at each drain, never stored here."""

    target: Text
    heavy: Literal[True] | None = None
    goal: Literal[True] | None = None
    queued_at: Instant
    state: Literal["queued", "sending"]
    message_id: MessageId | None = None
    unconfirmed: Literal[True] | None = None


class Pressure(Record):
    """The machine pressure state: its hold, since when, and calm samples."""

    hold: Literal["none", "dispatch", "heavy"]
    since: Instant
    calm_since: Instant | None = None
    calm_samples: int | None = Field(None, ge=1)
    reported_at: Instant | None = None
    no_signal_warned: Literal[True] | None = None


class Grant(Record):
    """A grant's status, start, and baseline."""

    status: Literal["granted", "started", "expired", "revoked"]
    started_at: Instant | None = None
    baseline: float | None = None


class MonitorStateFile(Record):
    """The whole file."""

    schema_: Literal[1] = Field(alias="schema")
    kind: Literal["agent-fleet-monitor-state"]
    meta: Meta
    heartbeat: Heartbeat | None = None
    daemon: Daemon | None = None
    run: Run | None = None
    features: Features | None = None
    seats: dict[str, Seat] | None = None
    seat_anchor: dict[str, SeatAnchor] | None = None
    captains: dict[str, Captain] | None = None
    degraded: dict[str, Degraded] | None = None
    pressure: Pressure | None = None
    queue: dict[str, QueueItem] | None = None
    checks: dict[str, Check] | None = None
    wakes: dict[str, Wake] | None = None
    notes: Notes | None = None
    readings: dict[str, PoolReadings] | None = None
    notional: dict[str, PoolNotional] | None = None
    grants: dict[str, Grant] | None = None
