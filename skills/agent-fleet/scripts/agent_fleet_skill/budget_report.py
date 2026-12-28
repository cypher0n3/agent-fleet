"""The check-in result and the cost hints: what `fleet_budget.py check-in` and `hints` print.

Satisfies docs/specs/fleet-budget.md#check-in (every active record with its expiry, one entry for every pool in
policy with its status and flags, `shared`, `last_window`, `free_resets`, `stop_pending`, `alerts_today`, and an
amount pool's unit, budget, and thresholds; the result is also written to the pace file of kind `agent-fleet-pace`,
replaced whole), R-FLEET-205 (a stale or unknown pool is still listed), and #cost-hints (the active record's value, else
the learned median, and no estimate for a model with neither).
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime
from pathlib import Path

from agent_fleet_lib import envelope, time_forms
from agent_fleet_lib.schema_lite import schema_for

from . import budget_policy, budget_pool, budget_records, budget_watch, notional_gate, state_access

KIND = "agent-fleet-pace"
FILE_NAME = "pace.yaml"
SCHEMA = schema_for(KIND, {
    "properties": {"generated_at": {"type": "string", "x-format": "instant"},
                   "records": {"type": "array", "items": {"type": "object"}},
                   "pools": {"type": "array", "items": {"type": "object"}},
                   "alerts_today": {"type": "array", "items": {"type": "object"}}},
    "required": ["generated_at", "records", "pools", "alerts_today"], "additionalProperties": False})
NOT_OK = ("stale", "unknown")


def path(environ: Mapping[str, str]) -> Path:
    """Return the pace file, beside the watch file in the quartermaster's state folder."""
    return budget_watch.path(environ).with_name(FILE_NAME)


def _alerts_today(pool: str, watched: dict, today: str) -> list[dict]:
    return [{"pool": pool, "type": entry["type"], "text": entry["text"], "state": entry["state"],
             "recipients": [{"recipient": item["recipient"], "outcome": item["outcome"]}
                            for item in entry["outcomes"]]}
            for entry in watched["book"].values() if entry["day"] == today]


def _stop_pending(shown: budget_pool.View, watched: dict, today: str) -> bool:
    """Whether the pool is at or past its line with no delivered `stop` of today, so the next check-in shows it."""
    line = shown.line
    if shown.pool.unit != "percent" or shown.pool.rules.coordination_only or line is None or shown.used is None:
        return False
    if shown.used < line.target or line.start_value >= line.target:
        return False
    return not any(entry["type"] == "stop" and entry["day"] == today and entry["state"] == "delivered"
                   for entry in watched["book"].values())


def _amount(shown: budget_pool.View, budget: budget_policy.Budget, records: list[dict], now: datetime,
            fleet: str) -> dict:
    pool = shown.pool
    warn = budget_records.pick(records, pool.name, "warn", now, fleet)
    shares = pool.stops.amount_alert_percents or budget.amount_alert_percents
    return {"unit": "amount", "budget": shown.cap if shown.cap is not None else shown.target,
            "thresholds": {"alert_percents": list(shares), "warn": None if warn is None else warn["value"],
                           "cap": shown.cap}}


def _entry(pool: budget_policy.Pool, inputs: budget_pool.Inputs, watched: dict, now: datetime) -> dict:
    shown = budget_pool.view(pool, inputs, now)
    entry = {**shown.entry, "last_window": watched["last_window"]}
    if pool.unit == "amount":
        entry.update(_amount(shown, inputs.budget, inputs.records, now, inputs.fleet))
    if _stop_pending(shown, watched, now.astimezone().date().isoformat()):
        entry["flags"] = [*entry["flags"], "stop_pending"]
    return entry


def check_in(budget: budget_policy.Budget, fleet: str, environ: Mapping[str, str],
             access: state_access.StateAccess, now: datetime) -> dict:
    """Return the check-in document, and write it to the pace file; `exit` names the status when a pool is not ok."""
    records = budget_records.load(budget_records.store_path(environ))
    readings = access.read().get("readings", {}) if access.path.exists() else {}
    watch = budget_watch.load(budget_watch.path(environ))
    today = now.astimezone().date().isoformat()
    pools, alerts = [], []
    for pool in budget.pools:
        watched = watch.get(pool.name) or budget_watch.empty_pool()
        inputs = budget_pool.Inputs(budget, records, readings.get(pool.name), watched["last_sample"], fleet)
        pools.append(_entry(pool, inputs, watched, now))
        alerts.extend(_alerts_today(pool.name, watched, today))
    document = {"generated_at": time_forms.format_instant(now), "records": budget_records.active(records, now),
                "pools": pools, "alerts_today": alerts}
    pace = path(environ)
    pace.parent.mkdir(parents=True, exist_ok=True)
    envelope.save(pace, SCHEMA, document)
    if any(entry["status"] in NOT_OK for entry in pools):
        document = {**document, "exit": "general_error"}
    return document


def _named(pool: budget_policy.Pool, records: list[dict]) -> list[tuple[str, str | None]]:
    """Return the models and efforts the pool's `cheap_models` and its `cost_hint` records name, once each."""
    found = [(item.model, item.effort) for item in (pool.allowance.cheap_models if pool.allowance else ())]
    found.extend((record["scope"]["model"][0], record["scope"].get("effort")) for record in records
                 if record["pool"] == pool.name and record["type"] == "cost_hint")
    return list(dict.fromkeys(found))


def hints(pool: budget_policy.Pool, records: list[dict], notional: dict, fleet: str, now: datetime) -> dict:
    """Return the cost hints of the pool: each model and effort named, with its value and where it comes from."""
    active = budget_records.active(records, now)
    shown = []
    for model, effort in _named(pool, active):
        seat = notional_gate.Seat("", "", model, effort, pool.name)
        entry: dict = {"model": model, "effort": effort}
        value = notional_gate.cost_hint(pool, active, {}, seat, now, fleet)
        if value is not None:
            shown.append({**entry, "points_per_hour": value, "source": "record"})
            continue
        learned = notional_gate.cost_hint(pool, active, notional, seat, now, fleet)
        if learned is None:
            shown.append({**entry, "points_per_hour": None, "note": "no record and no measurement, so no hint"})
        else:
            shown.append({**entry, "points_per_hour": learned, "source": "learned"})
    document = {"pool": pool.name, "hints": shown}
    if pool.shared:
        document["note"] = "a shared pool has no learned value: only cost_hint records give hints"
    return document
