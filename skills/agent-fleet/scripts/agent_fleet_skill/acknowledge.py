"""What `event_log.py ack` stores in the monitor state file, and what `exception` stores.

Satisfies OQ-17f and R-FMT-031 (one `ack WAKE_ID [--outcome CODE]` command records receipt at once; the outcome comes
with it or later, the latest wins, and the same outcome again changes and appends nothing), R-STATE-026 (the stored
state is the truth, so no tool reads the log back), R-STATE-030 (an uncertain wake record moves to `acknowledged`),
R-STATE-027 (a duty check ends on a counted duty outcome), and docs/specs/agent-fleet.md#outcome-checks (an outcome
counts only when it names a wake of the check and was recorded after that wake, and `none_needed` does not count for
a flagged duty wake; a captain's ack is never an outcome of its own).

The records gain the optional fields `outcome` (the latest ack outcome, on a wake record and on a check), `flagged`
(on a check, set by the daemon when its duty wake carried a flag needing action), and `reset_outcome` (on a check
that a duty outcome ended); the specification lists no home for a stored outcome (see the milestone report).
"""

from __future__ import annotations

from agent_fleet_lib import time_forms
from agent_fleet_lib.machine_tables import CHECK, WAKE_RECORD

DUTY_OUTCOMES = ("acted", "escalated", "none_needed")
OPEN_WAKE_STATES = ("ambiguous", "superseded")


def targets(body: dict, wake_id: str) -> tuple[dict | None, dict[str, dict]]:
    """Return the wake record of `wake_id`, and the checks that cover it, by key."""
    checks = {key: check for key, check in body["checks"].items() if wake_id in check["wake_ids"]}
    return body["wakes"].get(wake_id), checks


def is_repeat(body: dict, wake_id: str, outcome: str | None) -> bool:
    """Return whether this ack states an outcome that every record of the wake already holds."""
    wake, checks = targets(body, wake_id)
    found = [*([wake] if wake else []), *checks.values()]
    return (outcome is not None and bool(found) and all(item.get("outcome") == outcome for item in found)
            and (wake is None or wake["state"] not in OPEN_WAKE_STATES))


def _counts(check: dict, outcome: str | None, at: str) -> bool:
    """Return whether the outcome ends the check: a duty outcome, after the wake, and not `none_needed` on a flag."""
    return (outcome in DUTY_OUTCOMES and check["scope"] != "captain" and "reset" in CHECK.allowed(check["state"])
            and ("wake_at" not in check or time_forms.parse(at) >= time_forms.parse(check["wake_at"]))
            and not (outcome == "none_needed" and check.get("flagged", False)))


def apply(body: dict, wake_id: str, outcome: str | None, at: str) -> dict:
    """Store the ack in the wake record and the checks of `wake_id`; return what it matched and set."""
    wake, checks = targets(body, wake_id)
    matched: dict = {"wake": None, "checks": {}}
    if wake is not None:
        if wake["state"] in OPEN_WAKE_STATES:
            WAKE_RECORD.transition(wake, "acknowledged", subject=wake_id)
        if outcome is not None and wake["state"] != "abandoned":
            wake["outcome"] = outcome
        matched["wake"] = wake["state"]
    for key, check in checks.items():
        if outcome is not None:
            check["outcome"] = outcome
        if _counts(check, outcome, at):
            CHECK.transition(check, "reset", subject=key)
            check["reset_outcome"] = f"duty_{outcome}"
        matched["checks"][key] = check["state"]
    return matched


def record_exception(body: dict, exception_id: str, target: str, wrapper_error: str, result: str, at: str) -> None:
    """Store one send exception under its id; a repeated id replaces the record, which keeps its latest delivery."""
    body["send_exceptions"][exception_id] = {
        "target": target, "wrapper_error": wrapper_error, "result": result, "at": at}
