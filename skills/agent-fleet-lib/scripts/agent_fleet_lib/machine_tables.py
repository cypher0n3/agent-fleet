"""The tables of the state machines the specification publishes so far.

Satisfies R-STATE-001 to R-STATE-004 and R-STATE-015 (closed states and transitions, final marks,
waiting states), R-STATE-007 (the published tables equal these, checked by tests/test_published_tables.py),
R-STATE-023 and R-STATE-024 (decision card), R-STATE-053 to R-STATE-055 (task), R-STATE-044 to
R-STATE-047 (backend), R-STATE-030 (uncertain wake), R-STATE-032 to R-STATE-035 (seat), R-STATE-001 to
R-STATE-004 (lock and grant).

The specification names an owning module for each table (`models.TASK`, `states.CARD`, `backends.BACKEND`,
`wake_delivery.WAKE_RECORD`, `seat_state.SEAT_STATE`, `locked_file.LOCK`, `grants.GRANT`); PUBLISHED maps
that name to the table, and the owning module imports its table from here.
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

NOTIFICATION = Machine(
    "notification",
    ("sent", "failed", "held_quiet_hours", "held_rate_limit", "dropped"),
    ("sent", "failed", "dropped"),
    [
        rule(ABSENT, ("sent", "failed", "held_quiet_hours", "held_rate_limit"), "notify"),
        rule(("held_quiet_hours", "held_rate_limit"), "sent", "gate_opened"),
        rule(("held_quiet_hours", "held_rate_limit"), "dropped", "hold_expired"),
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

PUBLISHED = {
    "seat_state.SEAT_STATE": SEAT_STATE,
    "locked_file.LOCK": LOCK,
    "grants.GRANT": GRANT,
    "backends.BACKEND": BACKEND,
    "wake_delivery.WAKE_RECORD": WAKE_RECORD,
    "models.TASK": TASK,
    "states.CARD": CARD,
    "mail.WAKE_FILE": WAKE_FILE,
    "mail.INBOX_MESSAGE": INBOX_MESSAGE,
    "board.POOL_UNIT": POOL_UNIT,
    "budget_watch_state.ALERT": ALERT,
    "budget_watch_state.READING": READING,
    "notify.NOTIFICATION": NOTIFICATION,
}
