"""One tick of the budget watch: read each pool, raise its alerts once, deliver them, and save the watch file.

Satisfies docs/specs/fleet-budget.md#the-watch (the tick order, one failing pool never ends the run, and a pool whose
tick fails keeps the state it had when the tick began, R-FLEET-216), #unreadable-and-stale-pools (`meter_down` after
`meter_down_reads` failed reads and `meter_up` after the first good one, R-FLEET-205), #delivery-book, #dry-run
(R-FLEET-192: decides everything, sends and writes nothing but the readings), and #log-lines.

Everything outside the tick comes in through `Outside`: the live seats, the daemon's sender, the operator inbox, and
the urgent push command.
"""

from __future__ import annotations

import copy
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from agent_fleet_lib import time_forms
from agent_fleet_lib.errors import FleetError

from . import (budget_policy, budget_pool, budget_watch, budget_windows, meter, notifier_health, state_access,
               watch_alerts, watch_book, watch_crew)
from .watch_alerts import Alert, Facts, Route, Setting
from .watch_crew import Seat

Audit = Callable[..., None]
OPERATOR = "operator"


def no_seats(_fleet: str) -> list[Seat]:
    """Return no seats: the default roster, until the daemon's is wired in."""
    return []


def not_sent(_name: str, _text: str) -> str:
    """Return the outcome `unknown`: the default sender, until the daemon's is wired in; it is tried again."""
    return "unknown"


def no_inbox(_event: str, _key: str, _text: str) -> None:
    """Write nothing: the default operator inbox, used when the policy names none."""


@dataclass
class Outside:
    """The outside things a tick reads and calls: the audit and the state file, the live seats, the daemon's sender,
    the operator inbox, the urgent push (None when the policy has none), and the meter runner."""

    audit: Audit
    access: state_access.StateAccess
    roster: Callable[[str], list[Seat]] = no_seats
    send: Callable[[str, str], str] = not_sent
    inbox: Callable[[str, str, str], None] = no_inbox
    push: Callable[[str], str] | None = None
    run: meter.Run = meter.run_command


@dataclass(frozen=True)
class Run:
    """What one run of the watch holds: the time, the fleet's setting, the outside, and whether it is a dry run."""

    now: datetime
    setting: Setting
    outside: Outside
    dry_run: bool = False


@dataclass
class Result:
    """What one pool's tick found: its check-in-like entry, the alerts it raised, and its new watch state."""

    entry: dict
    alerts: list[dict] = field(default_factory=list)
    state: dict | None = None


def _sample_of(reading: dict | None, spent: float | None = None) -> dict | None:
    """Return a sample from a stored readable reading, or None."""
    if reading is None or reading["result"] != "ok":
        return None
    return {"used": reading["used"] if spent is None else spent, "read_at": reading["read_at"],
            "window": budget_windows.record(reading)}


def _fields(alert: Alert, day: str, reading: dict) -> dict:
    data = alert.event[1]
    return {"type": alert.type, "pool": data["pool"], "scope": alert.scope, "line": alert.line,
            "window": budget_windows.record(reading) if reading["result"] == "ok" else None,
            "values": data, "text": alert.text,
            "worker_text": alert.route.worker_text, "day": day}


def _line(alert: Alert) -> str:
    """Return the line of an alert for its inbox key: the cap or D, or `-`."""
    return "-" if alert.line is None else format(alert.line, "g")


def _book_alert(run: Run, state: dict, alert: Alert, reading: dict) -> str:
    """Add a new alert to the pool's book: write its event and its inbox file; return its key."""
    day = run.now.astimezone().date().isoformat()
    route = alert.route
    recipients = route.recipients + ((OPERATOR,) if route.push and run.outside.push else ())
    entry = watch_book.new_entry(_fields(alert, day, reading), day, recipients, route.workers, run.setting.fleet)
    key = watch_book.key_of(alert.type, alert.scope, alert.line)
    run.outside.audit(*alert.event)
    entry["steps_done"].append("logged")
    if route.inbox:
        run.outside.inbox(alert.type, f"budget:{alert.event[1]['pool']}:{day}:{_line(alert)}", alert.text)
        entry["steps_done"].append("inbox")
    state["book"][key] = entry
    return key


def _send(run: Run) -> Callable[[str, str], str]:
    def send(name: str, text: str) -> str:
        if name == OPERATOR and run.outside.push is not None:
            return run.outside.push(text)
        return run.outside.send(name, text)

    return send


def _deliver(run: Run, state: dict, pool: str) -> None:
    """Send what is still waiting in the pool's book, and write one `delivery` event for each change of outcome."""
    today = run.now.astimezone().date().isoformat()
    send = _send(run)
    for key, entry in state["book"].items():
        def changed(recipient: str, outcome: str, alert: str = key) -> None:
            run.outside.audit("delivery", notifier_health.delivery_data(recipient, outcome, pool, alert))

        watch_book.deliver(entry, send, today, changed)


def _raise(run: Run, state: dict, found: list[Alert], reading: dict) -> list[dict]:
    """Book each alert that is new; return the alerts as the dry run prints them, with `already_sent`."""
    shown, restop = [], run.setting.budget.tuning.restop_points
    for alert in found:
        key = watch_book.find(state["book"], alert.type, alert.scope, alert.line, restop)
        sent = key is not None
        if sent and not run.dry_run:
            continue
        if not run.dry_run:
            _book_alert(run, state, alert, reading)
        shown.append({"type": alert.type, "pool": alert.event[1]["pool"], "values": alert.event[1],
                      "text": alert.text, "recipients": list(alert.route.recipients),
                      "workers": list(alert.route.workers), **({"already_sent": True} if sent else {})})
    return shown


def _down(run: Run, state: dict, pool: budget_policy.Pool, reading: dict, detail: str | None) -> list[dict]:
    """Count a failed read; at `meter_down_reads` in a row raise `meter_down`, once for each outage."""
    state["failures"] += 1
    if state["failures"] < run.setting.budget.tuning.meter_down_reads or state["down"]:
        return []
    state["down"] = True
    stamp = time_forms.format_instant(run.now)
    reason = detail or reading.get("error", "unreadable")
    alert = Alert("meter_down", stamp, None, f"The meter of {pool.name} is down: {reason}.",
                  ("meter_down", {"pool": pool.name, "reason": reason}),
                  Route(watch_crew.quartermaster(run.setting.roles)))
    return _raise(run, state, [alert], reading)


def _up(run: Run, state: dict, pool: budget_policy.Pool, reading: dict) -> list[dict]:
    """Clear the failure count; after an outage raise `meter_up`."""
    was_down, state["failures"], state["down"] = state["down"], 0, False
    if not was_down:
        return []
    alert = Alert("meter_up", time_forms.format_instant(run.now), None, f"The meter of {pool.name} reads again.",
                  ("meter_up", {"pool": pool.name}), Route(watch_crew.quartermaster(run.setting.roles)))
    return _raise(run, state, [alert], reading)


def _log(run: Run, state: dict, facts: Facts) -> None:
    lines, last = watch_alerts.log_lines(facts)
    if not run.dry_run:
        for name, data in lines:
            run.outside.audit(name, data)
        if last is not None:
            state["last_window"] = last


def _new_sample(facts: Facts) -> dict:
    view = facts.view
    sample = {"used": view.used, "read_at": facts.reading["read_at"], "window": budget_windows.record(facts.reading)}
    if view.target is not None:
        sample["target"] = view.target
    if view.line is not None:
        sample["day_target"] = view.line.target
    if view.pool.unit == "amount":
        sample["spent"] = view.used
    return sample


def _before(run: Run, pool: budget_policy.Pool) -> dict | None:
    """Return the sample of the pool's `latest_live` reading as it is before the tick reads, for a first jump."""
    record = run.outside.access.read().get("readings", {}).get(pool.name) or {}
    return _sample_of(record.get("latest_live"))


def tick_pool(run: Run, pool: budget_policy.Pool, watch: dict) -> Result:
    """Run one pool's tick and return its result; the new watch state is the result's, and `watch` is unchanged."""
    state = copy.deepcopy(watch)
    state["book"] = watch_book.prune(state["book"], run.now.astimezone().date())
    before = _before(run, pool)
    reading, detail = meter.observe(pool, run.outside.access, run.outside.audit, run.now, run=run.outside.run,
                                    dry_run=run.dry_run)
    stored = run.outside.access.read()["readings"].get(pool.name)
    inputs = budget_pool.Inputs(run.setting.budget, run.setting.records, stored, state["last_sample"],
                                run.setting.fleet)
    view = budget_pool.view(pool, inputs, run.now)
    if reading["result"] != "ok":
        return Result(view.entry, _down(run, state, pool, reading, detail), state)
    shown = _up(run, state, pool, reading)
    if view.entry["status"] != "ok" or view.window is None:
        return Result(view.entry, shown, state)
    facts = Facts(run.setting, view, reading, state["last_sample"] or before, run.now)
    shown += _raise(run, state, watch_alerts.all_alerts(facts), reading)
    _log(run, state, facts)
    if not run.dry_run:
        _deliver(run, state, pool.name)
        state["last_sample"] = _new_sample(facts)
    return Result(view.entry, shown, state)


def run_all(run: Run, file: Path) -> list[Result]:
    """Tick every pool in policy order; a pool whose tick fails keeps its state and is shown as an error."""
    watch = budget_watch.load(file)
    results = []
    for pool in run.setting.budget.pools:
        try:
            result = tick_pool(run, pool, watch.get(pool.name) or budget_watch.empty_pool())
        except (FleetError, OSError) as error:
            results.append(Result({"pool": pool.name, "status": "error", "reason": str(error)}))
            continue
        if not run.dry_run:
            budget_watch.update(file, lambda pools, name=pool.name, state=result.state: pools.update({name: state}))
        results.append(result)
    return results
