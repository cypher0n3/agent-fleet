"""The captain no-idle check: its record in `checks`, the outcome window, and the escalation ladder.

Satisfies R-STATE-027 to R-STATE-029 and docs/specs/state-machines-agent-fleet.md#captain-no-idle-check (one record
per captain in `checks`, keyed `captain:<captain>`, moved only by the published `noidle.CHECK` table), and
docs/specs/agent-fleet.md#outcome-checks and #escalation-ladder (a check opens for a delivered captain wake while the
fleet is below its minimum and not full; at the first tick at or after `due_at` a visible outcome resets it and
otherwise a miss is counted once per window, with the rungs reminder, admiral, operator).

This module is pure: it changes the records handed to it and returns the events to write and the card work to do.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta

from agent_fleet_lib import time_forms
from agent_fleet_lib.machine_tables import CHECK

SCOPE = "captain"
LIVE = ("window_open", "reprompt_owed", "admiral_notified", "operator_card_open", "hung_before_wake")
WINDOWED = ("window_open", "admiral_notified", "operator_card_open")
RESETS = {"board": "board", "notional": "notional", "blocked_card": "blocked_card", "motion": "motion",
          "minimum_working": "minimum_working", "fleet_full": "fleet_full"}
HUNG = "hung_unwoken"
REMINDER = ("No idleness (agent-fleet skill rule): refill the board from directed sources, queue labeled notional "
            "work on local seats or within a cloud allowance, or record a blocked card and escalate. "
            "Your last wake had no visible outcome within its window.")


def key(subject: str, scope: str = SCOPE) -> str:
    """Return the `checks` key of a check: `captain:<captain>`, `duty:<holder>`, or `admiral_duty:<holder>`."""
    return f"{scope}:{subject}"


@dataclass
class Verdict:
    """What one settling of a check asks the daemon to do: events to write and card and admiral work."""

    events: list[tuple[str, str, dict]] = field(default_factory=list)
    card: str | None = None
    admiral: bool = False


ALERT_PREFIX = {"duty": "quartermaster-alert", "admiral_duty": "admiral-alert"}


def card_key(scope: str, subject: str, now: datetime) -> str:
    """Return the key of the operator card or alert of a check: `no-idle:<captain>`, or the holder's alert key.

    A duty alert's key ends in the compact local time the episode began (`quartermaster-alert:<name>:<stamp>`).
    """
    if scope == SCOPE:
        return f"no-idle:{subject}"
    return f"{ALERT_PREFIX[scope]}:{subject}:{time_forms.compact_local(now)}"


def _new(captain: str, reason: str, scope: str) -> dict:
    return {"scope": scope, "subject": captain, "state": "no_check", "trigger_reason": reason, "wake_ids": [],
            "miss_count": 0, "rung": "none", "card": "none", "card_key": None}


def _window(record: dict, now: datetime, window: timedelta) -> None:
    record.update(wake_at=time_forms.format_instant(now), due_at=time_forms.format_instant(now + window))


@dataclass(frozen=True)
class Delivery:
    """A delivered wake as the check sees it: its reason, its id, and the board digest taken at the wake."""

    reason: str
    wake_id: str
    digest: str = ""


def delivered(checks: dict, captain: str, wake: Delivery, now: datetime, window: timedelta,
              scope: str = SCOPE) -> None:
    """Record a delivered, eligible wake: open the check, join it, or start the second window."""
    record = checks.get(key(captain, scope))
    if record is None:
        record = checks[key(captain, scope)] = _new(captain, wake.reason, scope)
        CHECK.transition(record, "window_open", subject=key(captain, scope))
        _window(record, now, window)
        record["digest"] = wake.digest
    elif record["state"] == "reprompt_owed":
        CHECK.transition(record, "window_open", subject=key(captain, scope))
        _window(record, now, window)
    if wake.wake_id not in record["wake_ids"]:
        record["wake_ids"].append(wake.wake_id)


def reminder(checks: dict, captain: str, text: str = REMINDER) -> str:
    """Return the firmer reminder owed on the next captain wake, or an empty text; `text` is the policy's wording."""
    record = checks.get(key(captain))
    return text if record is not None and record["state"] == "reprompt_owed" else ""


def _reset(record: dict, outcome: str, captain: str, verdict: Verdict, event: bool = True) -> None:
    CHECK.transition(record, "reset", subject=key(captain))
    record["reset_outcome"] = RESETS[outcome]
    if event and outcome != "fleet_full":
        verdict.events.append(("checked", captain, {"captain": captain, "reason": record["trigger_reason"],
                                                    "outcome": outcome}))
    if record["card"] != "none":
        verdict.card = "close"


def _miss(record: dict, captain: str, hung: bool, with_admiral: bool, window: timedelta, now: datetime,
          verdict: Verdict) -> None:
    count = record["miss_count"] = record["miss_count"] + 1
    if hung or count >= 3 or (count == 2 and not with_admiral) or record["rung"] == "operator":
        if record["state"] != "operator_card_open":
            CHECK.transition(record, "operator_card_open", subject=key(captain, record["scope"]))
        record["rung"] = "operator"
        if record["card"] == "none":
            record.update(card="pending", card_key=card_key(record["scope"], captain, now))
            verdict.card = "open"
    elif count == 1:
        CHECK.transition(record, "reprompt_owed", subject=key(captain, record["scope"]))
        record["rung"] = "reprompt"
    else:
        CHECK.transition(record, "admiral_notified", subject=key(captain, record["scope"]))
        record["rung"] = "admiral"
        verdict.admiral = True
    if record["state"] != "reprompt_owed":
        record["due_at"] = time_forms.format_instant(now + window)
    verdict.events.append(("miss", captain, {"count": count, "captain": captain, "reason": record["trigger_reason"],
                                             "rung": record["rung"]}))


@dataclass(frozen=True)
class Sight:
    """What the daemon sees of a captain this tick: its fleet level, a visible outcome, and whether its pane is hung."""

    level: str = "below"
    outcome: str | None = None
    hung: bool = False
    with_admiral: bool = False


def settle(checks: dict, captain: str, now: datetime, window: timedelta, sight: Sight,
           scope: str = SCOPE) -> Verdict:
    """Decide the check's work for this tick and change its record; the record goes once its reset is mirrored."""
    verdict, record = Verdict(), checks.get(key(captain, scope))
    if record is None:
        return verdict
    if record["state"] == "reset":
        if record["card"] == "none":
            checks.pop(key(captain, scope))
        else:
            verdict.card = "close"
        return verdict
    cleared = "minimum_working" if sight.level == "minimum" else "fleet_full" if sight.level == "full" else None
    seen = sight.outcome or cleared
    if seen is not None:
        _reset(record, seen, captain, verdict)
    elif record["state"] in WINDOWED and now >= time_forms.parse(record["due_at"]):
        _miss(record, captain, sight.hung, sight.with_admiral, window, now, verdict)
    if record["card"] == "pending" and verdict.card is None:
        verdict.card = "open"
    return verdict


def open_hung(checks: dict, captain: str, window: timedelta, now: datetime, scope: str = SCOPE) -> Verdict:
    """Open the check of a pane that was hung one window before any wake was delivered.

    The miss event's reason is `hung_unwoken` for a captain, and `duty` or `admiral_duty` for a duty holder.
    """
    reason = HUNG if scope == SCOPE else scope
    record = checks[key(captain, scope)] = _new(captain, reason, scope)
    CHECK.transition(record, "hung_before_wake", subject=key(captain, scope))
    record.update(miss_count=1, rung="operator", card="pending", card_key=card_key(scope, captain, now))
    _window(record, now, window)
    return Verdict([("miss", captain, {"count": 1, "captain": captain, "reason": reason, "rung": "operator"})],
                   "open")


def card_opened(record: dict, captain: str) -> None:
    """Mark the check's card open; a check that was hung before any wake moves on to `operator_card_open`."""
    record["card"] = "open"
    if record["state"] == "hung_before_wake":
        CHECK.transition(record, "operator_card_open", subject=key(captain, record["scope"]))


def card_question(captain: str, record: dict) -> str:
    """Return the question of the `no-idle:<captain>` card: the captain, the wake reason and the miss count."""
    if record["trigger_reason"] == HUNG:
        return (f"The pane of captain {captain} was blocked or unknown before any delivered wake "
                f"(miss {record['miss_count']}). Inspect it.")
    return (f"Captain {captain} did not show a visible outcome for the wake reason {record['trigger_reason']} "
            f"(miss {record['miss_count']}). Inspect the captain.")
