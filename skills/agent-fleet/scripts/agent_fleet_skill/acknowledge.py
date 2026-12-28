"""What `event_log.py ack` stores in the monitor state file, and what `exception` stores.

Satisfies OQ-17f and R-FMT-031 (one `ack WAKE_ID [--outcome CODE]` command records receipt at once; the outcome comes
with it or later, the latest wins, and the same outcome again changes and appends nothing), R-STATE-026 (the stored
state is the truth, so no tool reads the log back), R-STATE-030 (an uncertain wake record moves to `acknowledged`),
R-STATE-027 (a duty check ends on a counted duty outcome), and docs/specs/agent-fleet.md#outcome-checks (an outcome
counts only when it names a wake of the check and was recorded after that wake, and `none_needed` does not count for
a flagged duty wake; a captain's ack is never an outcome of its own).

The check record gains the optional fields `outcome` (the latest ack outcome), `flagged`
(on a check, set by the daemon when its duty wake carried a flag needing action), and `reset_outcome` (on a check
that a duty outcome ended). The wake record's change of state and its captain outcomes are `wakes.acknowledge`'s;
it refuses the duty outcomes (`acted`, `escalated`, `none_needed`), so this module stores those on the wake record
itself (see the report).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from agent_fleet_lib import records, time_forms
from agent_fleet_lib.errors import UsageError
from agent_fleet_lib.machine_tables import CHECK

from . import wakes

DUTY_OUTCOMES = ("acted", "escalated", "none_needed")
FLAG_REASONS = ("stall_likely", "blocked")
DUTY_FLAGGED = "duty_flagged"


@dataclass(frozen=True)
class Acked:
    """What one ack did: the audit event to append (none for a repeat), the notes, and what it matched."""

    event: dict | None
    notes: list[dict]
    matched: dict


def _checks(body: dict, wake_id: str) -> dict[str, dict]:
    return {key: check for key, check in body["checks"].items() if wake_id in check["wake_ids"]}


def _counts(check: dict, outcome: str | None, at: str) -> bool:
    """Return whether the outcome ends the check: a duty outcome, after the wake, and not `none_needed` on a flag."""
    return (outcome in DUTY_OUTCOMES and check["scope"] != "captain" and "reset" in CHECK.allowed(check["state"])
            and ("wake_at" not in check or time_forms.parse(at) >= time_forms.parse(check["wake_at"]))
            and not (outcome == "none_needed" and check.get("flagged", False)))


def _is_duty_wake(body: dict, wake_id: str) -> bool | None:
    """Return whether the wake is a duty wake, from its record or else its checks, or None when neither is known."""
    stored = body["wakes"].get(wake_id)
    if stored is not None:
        return any(item["code"] == "routine_duties" for item in stored["reasons"])
    checks = _checks(body, wake_id)
    return any(check["scope"] != "captain" for check in checks.values()) if checks else None


def _check_kind(body: dict, wake_id: str, outcome: str | None) -> None:
    """Refuse an outcome of the other kind of wake with a usage error that lists the valid ones."""
    duty_wake = _is_duty_wake(body, wake_id)
    if outcome is None or duty_wake is None or (outcome in DUTY_OUTCOMES) == duty_wake:
        return
    valid = DUTY_OUTCOMES if duty_wake else wakes.OUTCOMES
    raise UsageError(f"{outcome!r} is not an outcome of a {'duty' if duty_wake else 'captain'} wake; "
                     f"use one of {', '.join(valid)}", "outcome")


def apply(body: dict, wake_id: str, outcome: str | None, actor: str | None, moment: datetime) -> Acked:
    """Store the ack in the wake record (through `wakes.acknowledge`) and in the checks that cover the wake.

    A repeated outcome, held by the wake record or, when the wake has none, by every check of it, appends nothing.
    """
    duty = outcome is not None and outcome not in wakes.OUTCOMES
    stored = body["wakes"].get(wake_id)
    _check_kind(body, wake_id, outcome)
    if duty and stored is not None and stored.get("outcome") == outcome:
        done = wakes.Acknowledged(None, [records.note("ignored", "outcome", old=outcome, new=outcome)], stored["state"])
    else:
        done = wakes.acknowledge(body["wakes"], wake_id, None if duty else outcome, actor, moment)
        if duty and done.event is not None:
            done.event["data"]["outcome"] = outcome
            if stored is not None:
                stored["outcome"] = outcome
    checks = _checks(body, wake_id)
    matched: dict = {"wake": done.state, "checks": {key: check["state"] for key, check in checks.items()}}
    if done.event is None:
        return Acked(None, done.notes, matched)
    if outcome is not None and wake_id not in body["wakes"] and checks and all(
            check.get("outcome") == outcome for check in checks.values()):
        return Acked(None, [records.note("ignored", "outcome", old=outcome, new=outcome)], matched)
    at = time_forms.format_instant(moment)
    flag = stored is not None and any(item["code"] in FLAG_REASONS for item in stored["reasons"])
    for key, check in checks.items():
        if flag or check.get("trigger_reason") == DUTY_FLAGGED:
            check["flagged"] = True
        if outcome is not None:
            check["outcome"] = outcome
        if _counts(check, outcome, at):
            CHECK.transition(check, "reset", subject=key)
            check["reset_outcome"] = f"duty_{outcome}"
        matched["checks"][key] = check["state"]
    return Acked(done.event, done.notes, matched)


def record_exception(body: dict, exception_id: str, target: str, wrapper_error: str, result: str, at: str) -> None:
    """Store one send exception under its id; a repeated id replaces the record, which keeps its latest delivery."""
    body["send_exceptions"][exception_id] = {
        "target": target, "wrapper_error": wrapper_error, "result": result, "at": at}
