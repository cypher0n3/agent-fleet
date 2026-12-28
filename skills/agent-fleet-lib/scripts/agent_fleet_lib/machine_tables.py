"""The tables of the state machines the specification publishes so far.

Satisfies R-STATE-001 to R-STATE-004 and R-STATE-015 (closed states and transitions, final marks,
waiting states), R-STATE-007 (the published tables equal these, checked by tests/test_published_tables.py),
R-STATE-023 and R-STATE-024 (decision card), R-STATE-053 to R-STATE-055 (task), R-STATE-041 (claim), R-STATE-044 to
R-STATE-047 (backend), R-STATE-030 (uncertain wake), R-STATE-032 to R-STATE-035 (seat), R-STATE-001 to
R-STATE-004 (lock and grant), R-STATE-014 to R-STATE-021 (the herdr skill's send outcome, saved message, and
deliverer), R-STATE-027 to R-STATE-029 (no-idle check), R-STATE-060 to R-STATE-063 (routine duties),
R-STATE-015 (daemon health, wake tick).

The specification names an owning module for each table (`models.TASK`, `states.CARD`, `backends.BACKEND`,
`wake_delivery.WAKE_RECORD`, `seat_state.SEAT_STATE`, `locked_file.LOCK`, `grants.GRANT`, `noidle.CHECK`,
`degraded.DAEMON`, `wake_cycle.WAKE_TICK`, `reasons.ROUTINE_DUTIES`);
PUBLISHED maps that name to the table, and the owning module imports its table from here.
"""

from __future__ import annotations

from .machine import ABSENT, ANY, Machine, rule

SEAT_STATE = Machine(
    "seat_state",
    ("working", "ready", "blocked", "unknown"),
    (),
    [rule(ANY, ANY, "read")],
)

LOCK = Machine(
    "lock",
    ("free", "held", "stale", "breaking"),
    (),
    [
        rule("free", "held", "acquire"),
        rule("held", "free", "release"),
        rule("held", "stale", "age_exceeds_limit"),
        rule("stale", "breaking", "waiter_claims_breaker"),
        rule("breaking", "free", "sidecar_removed"),
        rule("breaking", "held", "breaker_acquires"),
    ],
)

GRANT = Machine(
    "grant",
    ("granted", "started", "expired", "revoked"),
    ("expired", "revoked"),
    [
        rule("granted", "started", "first_use"),
        rule("granted", "expired", "window_end"),
        rule("granted", "revoked", "operator_removes"),
        rule("started", "expired", "window_end"),
        rule("started", "revoked", "operator_removes"),
    ],
)

BACKEND = Machine(
    "backend",
    ("available", "reserved", "away", "suspect"),
    (),
    [
        rule(("available", "reserved", "away"), "reserved", "operator_reserves"),
        rule(("available", "reserved"), "away", "operator_reports_away"),
        rule("away", "away", "reported_away_again"),
        rule("away", "available", "away_until_passed"),
        rule(("available", "reserved", "away"), "suspect", "marked_suspect"),
        rule("suspect", "available", "health_check_passed"),
        rule("suspect", "suspect", "health_check_failed"),
        rule(("reserved", "away"), "available", "operator_releases"),
    ],
    waiting={
        "away": "the time away_until passes",
        "suspect": "a health check passes, or an operator acts",
    },
)

WAKE_RECORD = Machine(
    "wake_record",
    ("ambiguous", "acknowledged", "superseded", "abandoned"),
    ("acknowledged", "abandoned"),
    [
        rule(ABSENT, "ambiguous", "send_ambiguous"),
        rule("ambiguous", "acknowledged", "retry_delivered_same_reasons"),
        rule("ambiguous", "superseded", "different_reasons"),
        rule(("ambiguous", "superseded"), "acknowledged", "ack"),
        rule(("ambiguous", "superseded"), "abandoned", "actor_removed"),
        rule(("ambiguous", "superseded"), "abandoned", "retention_expired"),
    ],
    waiting={
        "ambiguous": "a retry delivers, an acknowledgement arrives, or a different reason set replaces it",
        "superseded": "an acknowledgement arrives, or the retention period ends",
    },
)

_TASK_FINAL = ("done", "cancelled", "superseded", "duplicate")
_TASK_NOT_DONE = ("cancelled", "superseded", "duplicate")

TASK = Machine(
    "task",
    ("pending", "in_progress", "blocked", "in_review", *_TASK_FINAL),
    _TASK_FINAL,
    [
        rule("pending", ("in_progress", "blocked", *_TASK_FINAL), "status_set"),
        rule("in_progress", ("in_review", "done", "blocked", "pending", *_TASK_NOT_DONE), "status_set"),
        rule("blocked", ("pending", "in_progress", *_TASK_NOT_DONE), "status_set"),
        rule("in_review", ("done", "in_progress"), "status_set"),
        rule(_TASK_FINAL, "pending", "reopen", guarded=True),
    ],
    waiting={
        "blocked": "an operator or the captain changes its status",
        "in_review": "the reviewer's verdict moves it to done or back to in_progress",
    },
)

CLAIM = Machine(
    "claim",
    ("unclaimed", "claimed"),
    (),
    [
        rule("unclaimed", "claimed", "start"),
        rule("claimed", "claimed", "same_claimant_starts_again"),
        rule("claimed", "unclaimed", "status_leaves_in_progress"),
    ],
    waiting={"claimed": "the status leaves in_progress, which clears the claim"},
)

_CARD_FINAL = ("answered", "withdrawn", "superseded", "duplicate")

CARD = Machine(
    "card",
    ("open", "interim", "deferred", *_CARD_FINAL),
    _CARD_FINAL,
    [
        rule("open", ("interim", "deferred", *_CARD_FINAL), "status_set"),
        rule("interim", _CARD_FINAL, "status_set"),
        rule("deferred", ("open", "answered", "withdrawn", "superseded"), "status_set"),
        rule("answered", "superseded", "superseded", guarded=True),
    ],
    waiting={
        "interim": "the owner answers, or the card is withdrawn, superseded, or marked duplicate",
        "deferred": "the time revisit_at passes, after which the card is reported as due",
    },
)

_SEND_OUTCOMES = ("sent", "queued", "refused_retryable", "refused_permanent", "target_missing", "target_invalid",
                  "message_dead", "usage_error", "not_in_herdr", "herdr_error", "invalid_input", "uncertain")

SEND_OUTCOME = Machine(
    "send_outcome",
    ("attempt", *_SEND_OUTCOMES),
    _SEND_OUTCOMES,
    [
        rule("attempt", "sent", "claim_send_mark_sent"),
        rule("attempt", "queued", "wait_ran_out_with_handoff"),
        rule("attempt", "refused_retryable", "check_refused_retryable"),
        rule("attempt", "refused_permanent", "check_refused_permanent"),
        rule("attempt", "target_missing", "no_agent_found"),
        rule("attempt", "target_invalid", "target_cannot_be_used"),
        rule("attempt", "message_dead", "saved_message_died"),
        rule("attempt", "usage_error", "bad_usage"),
        rule("attempt", "not_in_herdr", "not_in_herdr"),
        rule("attempt", "herdr_error", "herdr_command_failed"),
        rule("attempt", "invalid_input", "bad_input"),
        rule("attempt", "uncertain", "send_failed_after_typing_began"),
    ],
)

_SAVED_FINAL = ("sent", "dead_unsent", "dead_possibly_delivered", "dropped")

SAVED_MESSAGE = Machine(
    "saved_message",
    ("waiting", "claimed", *_SAVED_FINAL),
    _SAVED_FINAL,
    [
        rule(ABSENT, "waiting", "save"),
        rule("waiting", "claimed", "claim"),
        rule("claimed", "sent", "send_ok"),
        rule("claimed", "dead_possibly_delivered", "send_error"),
        rule("claimed", "dead_possibly_delivered", "stale_claim"),
        rule("waiting", "dead_unsent", "expired"),
        rule("waiting", "dead_unsent", "target_gone"),
        rule("waiting", "dead_unsent", "failed_hard"),
        rule("waiting", "dead_unsent", "sender_name_cutover"),
        rule("waiting", "dropped", "drop"),
    ],
    waiting={
        "waiting": "the deliverer or the next prompt sends it, it expires, or it is dropped",
        "claimed": "the claim is older than 60 seconds, after which a sweep applies interrupted_during_send",
    },
)

DELIVERER = Machine(
    "deliverer",
    ("idle", "running"),
    (),
    [
        rule("idle", "running", "handoff_started"),
        rule("running", "idle", "nothing_waiting"),
    ],
    waiting={"running": "no message is waiting"},
)

WAKE_FILE = Machine(
    "wake_file",
    ("unread", "read", "expired", "superseded", "deleted"),
    ("deleted",),
    [
        rule(ABSENT, "unread", "written"),
        rule("unread", "read", "captain_reads"),
        rule("unread", "superseded", "newer_delivery"),
        rule("unread", "expired", "ttl_passed"),
        rule("unread", "deleted", "undelivered_and_not_ambiguous"),
        rule(("read", "superseded", "expired"), "deleted", "retention_passed"),
    ],
    waiting={"unread": "the captain reads it, the next delivery supersedes it, or its time limit passes"},
)

INBOX_MESSAGE = Machine(
    "inbox_message",
    ("unread", "read", "removed"),
    ("removed",),
    [
        rule(ABSENT, "unread", "written"),
        rule("unread", "read", "read_command"),
        rule("unread", "read", "delete_command"),
        rule(("unread", "read"), "removed", "delete_force"),
    ],
)

CHECK = Machine(
    "check",
    ("no_check", "window_open", "reprompt_owed", "admiral_notified", "operator_card_open", "hung_before_wake",
     "reset"),
    ("reset",),
    [
        rule("no_check", "window_open", "eligible_wake_delivered"),
        rule("window_open", "reset", "outcome_seen"),
        rule("window_open", "reset", "fleet_full"),
        rule("window_open", "reset", "minimum_working"),
        rule("window_open", "reprompt_owed", "window_passed_miss_1"),
        rule("reprompt_owed", "window_open", "violation_wake_delivered"),
        rule("window_open", "admiral_notified", "window_passed_miss_2_with_admiral"),
        rule(("window_open", "admiral_notified"), "operator_card_open", "window_passed_miss_3"),
        rule(("window_open", "admiral_notified"), "operator_card_open", "window_passed_miss_2_without_admiral"),
        rule(("window_open", "admiral_notified"), "operator_card_open", "pane_hung"),
        rule("no_check", "hung_before_wake", "hung_one_window"),
        rule("hung_before_wake", "operator_card_open", "card_opened"),
        rule(("operator_card_open", "hung_before_wake", "admiral_notified", "reprompt_owed"), "reset", "outcome_seen"),
        rule(("operator_card_open", "hung_before_wake", "admiral_notified", "reprompt_owed"), "reset", "fleet_full"),
        rule(("operator_card_open", "hung_before_wake", "admiral_notified", "reprompt_owed"), "reset",
             "minimum_working"),
    ],
    waiting={
        "window_open": "the window passes or an outcome is seen",
        "reprompt_owed": "a wake delivers the reminder",
        "admiral_notified": "the next window passes or an outcome is seen",
        "operator_card_open": "an outcome is seen, or the operator answers the card",
        "hung_before_wake": "the card opens or an outcome is seen",
    },
)

DAEMON = Machine(
    "daemon",
    ("starting", "running", "backing_off", "stopped"),
    (),
    [
        rule("starting", "running", "first_tick_done"),
        rule("running", "backing_off", "herdr_unavailable"),
        rule("backing_off", "running", "herdr_available"),
        rule(("starting", "running", "backing_off"), "stopped", "exit"),
        rule("stopped", "starting", "start"),
    ],
    waiting={"starting": "the first tick completes", "backing_off": "herdr answers again"},
)

_TICK_RESULTS = ("captain_missing", "captain_missing_backoff", "send_backoff", "board_unreadable", "skipped",
                 "delivered", "not_delivered", "error")

WAKE_TICK = Machine(
    "wake_tick",
    ("tick_start", *_TICK_RESULTS),
    _TICK_RESULTS,
    [
        rule("tick_start", "captain_missing", "lookup_found_no_seat"),
        rule("tick_start", "captain_missing_backoff", "lookup_backing_off"),
        rule("tick_start", "send_backoff", "send_backing_off"),
        rule("tick_start", "board_unreadable", "board_read_failed"),
        rule("tick_start", "skipped", "precondition_failed"),
        rule("tick_start", "delivered", "send_sent"),
        rule("tick_start", "not_delivered", "send_not_sent"),
        rule("tick_start", "error", "tick_error"),
    ],
)

ROUTINE_DUTIES = Machine(
    "routine_duties",
    ("idle", "due", "delivered"),
    (),
    [
        rule("idle", "due", "cadence_period_passed"),
        rule("due", "delivered", "routine_duties_wake_delivered"),
        rule("delivered", "idle", "wake_stamped"),
    ],
    waiting={"due": "delivery", "delivered": "the cadence period"},
)

EPISODE = Machine(
    "episode",
    ("missing", "found_closing", "closed"),
    ("closed",),
    [
        rule(ABSENT, "missing", "note_missing"),
        rule(ABSENT, "missing", "pane_bad"),
        rule("missing", "missing", "refire_due"),
        rule("missing", "found_closing", "lookup_succeeded"),
        rule("missing", "found_closing", "wake_delivered"),
        rule("found_closing", "closed", "all_cards_closed"),
    ],
    waiting={"missing": "the lookup succeeds or a wake is delivered, depending on end_condition",
             "found_closing": "every card closes, retried each tick"},
)

STUCK_INPUT = Machine(
    "stuck_input",
    ("clear", "counting", "card_open"),
    (),
    [
        rule("clear", "counting", "draft_seen"),
        rule("counting", "card_open", "same_draft_ticks_reached"),
        rule("counting", "clear", "box_empty"),
        rule("card_open", "counting", "draft_changed"),
        rule("card_open", "clear", "box_empty"),
    ],
    waiting={"counting": "the draft reaches the limit prompting.stuck_input_ticks, or the box becomes empty",
             "card_open": "the box reads empty, or the draft changes"},
)

WATCH = Machine(
    "watch",
    ("watched", "missing", "dropped", "released", "forgotten"),
    ("forgotten",),
    [
        rule(ABSENT, "watched", "seat_new"),
        rule("watched", "missing", "name_absent"),
        rule("missing", "missing", "name_absent"),
        rule("missing", "watched", "name_present"),
        rule("missing", "dropped", "miss_ticks_reached"),
        rule("dropped", "watched", "seat_new"),
        rule("watched", "released", "seat_released"),
        rule("released", "forgotten", "pane_vanished"),
    ],
    waiting={"missing": "the name reappears or the misses reach hang_watch.miss_ticks",
             "released": "the pane vanishes"},
)

NOTIFICATION = Machine(
    "notification",
    ("sent", "failed", "held_quiet_hours", "held_rate_limit", "dropped"),
    ("sent", "failed", "dropped"),
    [
        rule(ABSENT, ("sent", "failed", "held_quiet_hours", "held_rate_limit"), "notify"),
        rule(("held_quiet_hours", "held_rate_limit"), "sent", "gate_opened"),
        rule(("held_quiet_hours", "held_rate_limit"), "dropped", "hold_expired"),
        rule("held_quiet_hours", "held_rate_limit", "rate_limit_met"),
        rule("held_quiet_hours", "dropped", "quiet_hours_drop"),
        rule(("held_quiet_hours", "held_rate_limit"), "failed", "notifier_error"),
    ],
    waiting={
        "held_quiet_hours": "the quiet hours end, or the hold ends in dropped",
        "held_rate_limit": "the rate limit window frees, or the hold ends in dropped",
    },
)

POOL_UNIT = Machine(
    "pool_unit",
    ("unstarted", "assigned", "started", "paused", "closed"),
    ("closed",),
    [
        rule("unstarted", "assigned", "captain_assigns"),
        rule("assigned", "unstarted", "assignee_removed"),
        rule("assigned", "started", "agent_starts"),
        rule("started", "paused", "task_blocked"),
        rule("paused", "started", "task_unblocked"),
        rule(("started", "paused"), "closed", "task_finished"),
        rule(("unstarted", "assigned"), "closed", "task_finished"),
    ],
)

READING = Machine(
    "reading",
    ("ok", "stale", "unknown"),
    (),
    [
        rule("ok", "stale", "age_exceeded"),
        rule("stale", "ok", "fresh_reading"),
        rule(("ok", "stale"), "unknown", "unreadable"),
        rule("unknown", "ok", "fresh_reading"),
    ],
)

ALERT = Machine(
    "alert",
    ("pending", "partly_delivered", "delivered", "abandoned"),
    ("delivered", "abandoned"),
    [
        rule("pending", "partly_delivered", "some_delivered"),
        rule(("pending", "partly_delivered"), "delivered", "all_delivered_and_logged"),
        rule(("pending", "partly_delivered"), "abandoned", "age_limit_passed"),
    ],
    waiting={
        "pending": "a delivery attempt, or abandoned after the alert's age limit",
        "partly_delivered": "the remaining recipients are retried, or abandoned after the alert's age limit",
    },
)

OPERATOR_ALERT = Machine(
    "operator_alert",
    ("open", "closed", "damaged"),
    ("closed",),
    [
        rule(ABSENT, "open", "finding_active"),
        rule("open", "closed", "finding_inactive"),
        rule("open", "closed", "operator_closes"),
        rule("open", "damaged", "schema_failed"),
        rule("damaged", "open", "repaired"),
    ],
    waiting={"open": "the finding goes inactive, or an operator closes it",
             "damaged": "an operator repairs or removes the file"},
)

PUBLISHED = {
    "seat_state.SEAT_STATE": SEAT_STATE,
    "locked_file.LOCK": LOCK,
    "grants.GRANT": GRANT,
    "alerts.ALERT": OPERATOR_ALERT,
    "backends.BACKEND": BACKEND,
    "captain_cards.STUCK_INPUT": STUCK_INPUT,
    "degraded.DAEMON": DAEMON,
    "noidle.CHECK": CHECK,
    "noidle.EPISODE": EPISODE,
    "reasons.ROUTINE_DUTIES": ROUTINE_DUTIES,
    "wake_cycle.WAKE_TICK": WAKE_TICK,
    "wake_delivery.WAKE_RECORD": WAKE_RECORD,
    "watchlist.WATCH": WATCH,
    "models.TASK": TASK,
    "claims.CLAIM": CLAIM,
    "states.CARD": CARD,
    "outcomes.SEND_OUTCOME": SEND_OUTCOME,
    "pending.SAVED_MESSAGE": SAVED_MESSAGE,
    "handoff.DELIVERER": DELIVERER,
    "mail.WAKE_FILE": WAKE_FILE,
    "mail.INBOX_MESSAGE": INBOX_MESSAGE,
    "board.POOL_UNIT": POOL_UNIT,
    "budget_watch_state.ALERT": ALERT,
    "budget_watch_state.READING": READING,
    "notify.NOTIFICATION": NOTIFICATION,
}
