"""The tables of the state machines the specification publishes so far.

Satisfies R-STATE-001 to R-STATE-004 and R-STATE-015 (closed states and transitions, final marks,
waiting states), R-STATE-007 (the published tables equal these, checked by tests/test_published_tables.py),
R-STATE-023 and R-STATE-024 (decision card), R-STATE-053 to R-STATE-055 (task), R-STATE-041 (claim), R-STATE-044 to
R-STATE-047 (backend), R-STATE-030 (uncertain wake), R-STATE-032 to R-STATE-035 (seat), R-STATE-001 to
R-STATE-004 (lock and grant), R-STATE-014 to R-STATE-021 (the herdr skill's send outcome, saved message, and
deliverer).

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

PUBLISHED = {
    "seat_state.SEAT_STATE": SEAT_STATE,
    "locked_file.LOCK": LOCK,
    "grants.GRANT": GRANT,
    "backends.BACKEND": BACKEND,
    "wake_delivery.WAKE_RECORD": WAKE_RECORD,
    "models.TASK": TASK,
    "claims.CLAIM": CLAIM,
    "states.CARD": CARD,
    "outcomes.SEND_OUTCOME": SEND_OUTCOME,
    "pending.SAVED_MESSAGE": SAVED_MESSAGE,
    "handoff.DELIVERER": DELIVERER,
}
