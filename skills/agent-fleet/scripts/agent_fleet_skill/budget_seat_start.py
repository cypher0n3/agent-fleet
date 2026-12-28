"""The budget part of a seat start: the pools a seat spends, their holds, and their `allowed_models`.

Satisfies docs/specs/fleet-budget.md#seat-start (a fleet whose policy names no quartermaster checks nothing here; an
error reading the pools or the records refuses the start; an active `hold` or a model or effort outside
`allowed_models` refuses it; a refusal is `budget_refused` (15); the operator may pass `--budget-override`, which
reports each broken rule as a warning and records a `budget_override` event, and a pane caller that passes it is
refused), R-FLEET-202, and the `SeatStart` protocol of `seat_start.py`:
`check(config, environ, key, overrides)` raises to refuse and otherwise returns the warnings of an override.

The notional gate applies the same hold and `allowed_models` rules through the same functions
(`notional_gate.active_hold`, `notional_gate.model_allowed`).
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from datetime import datetime

from agent_fleet_lib import fleet_config, time_forms
from agent_fleet_lib.errors import FleetError, remedy
from agent_fleet_lib.fleet_config import FleetConfig

from . import backend_live, backend_start, budget_policy, budget_records, event_audit, notional_gate

Clock = Callable[[], datetime]


def is_member(pool: budget_policy.Pool, name: str, tui: str | None) -> bool:
    """Whether the seat is a member of the pool: any entry matches, and an entry with both keys needs both.

    A pool that names the agent among its coordinators does not count it.
    """
    if name in pool.rules.coordinators:
        return False
    for member in pool.rules.members:
        by_name = member.name_pattern is None or re.fullmatch(member.name_pattern, name) is not None
        by_tui = member.tui is None or (tui is not None and member.tui.lower() == tui.lower())
        if by_name and by_tui:
            return True
    return False


def _refuse(key: str, problems: list[dict]) -> FleetError:
    reasons = "; ".join(item["reason"] for item in problems)
    return FleetError("budget_refused", f"the seat start of {key} breaks the budget rules: {reasons}", subject=key,
                      problems=problems, remedies=[remedy("start with --budget-override as the operator")])


def _problems(budget: budget_policy.Budget, records_list: list[dict], fleet: str, key: str, entry: Mapping,
              now: datetime) -> list[dict]:
    seat = notional_gate.Seat(key, str(entry.get("tui", "")), entry.get("model"), entry.get("effort"))
    found: list[dict] = []
    for pool in budget.pools:
        if not is_member(pool, key, entry.get("tui")):
            continue
        hold = notional_gate.active_hold(records_list, pool.name, now, fleet, seat)
        if hold is not None:
            found.append({"pool": pool.name, "rule": "hold", "id": hold["id"],
                          "reason": f"hold {hold['id']} on {pool.name} until {hold.get('until', 'standing')}"})
        if not notional_gate.model_allowed(pool, seat.model, seat.effort):
            allowed = [{"model": name, "efforts": list(efforts) if efforts else None}
                       for name, efforts in pool.allowed_models]
            found.append({"pool": pool.name, "rule": "allowed_models", "allowed": allowed,
                          "reason": f"{pool.name} allows only {[item['model'] for item in allowed]}"})
    return found


def check(config: FleetConfig, environ: Mapping[str, str], key: str, overrides: Mapping[str, bool],
          clock: Clock = time_forms.now_datetime, live: backend_start.Live | None = None) -> backend_start.Start:
    """Refuse a start that breaks the budget rules or the backend allocation; return where it starts.

    The result holds the chosen backend and the warnings of the overrides; a dry run records no event.

    The budget check runs first, then the allocation and backend check of docs/specs/backend-capacity.md
    (`backend_start.check`), whose warnings follow. `live` reads the herdr listing, by default through the herdr skill.
    """
    warnings = _budget(config, environ, key, overrides, clock)
    start = backend_start.check(config, environ, key, overrides, live or (lambda: backend_live.seats(environ)), clock)
    return backend_start.Start(start.backend, (*warnings, *start.warnings), start.over_allocation)


def _budget(config: FleetConfig, environ: Mapping[str, str], key: str, overrides: Mapping[str, bool],
            clock: Clock) -> list[dict]:
    """Refuse the start of agent `key` when a pool it spends holds it or does not allow its model.

    Return the warnings of an operator's `budget_override` (empty when nothing was broken or no override was
    given). A pane caller is the one whose environment holds `HERDR_PANE_ID`.
    """
    fleet = config.fleet or ""
    folder = fleet_config.config_folder(environ)
    policy_file = budget_policy.policy_path(folder, fleet)
    try:
        budget, body = budget_policy.load(policy_file)
    except FleetError as error:
        if error.code == "file_missing":
            return []
        raise FleetError("budget_refused", f"the pools of {fleet} cannot be read: {error.message}",
                         subject=key) from error
    if not (body.get("quartermaster") or {}).get("name"):
        return []
    now = clock()
    try:
        stored = budget_records.load(budget_records.store_path(environ))
    except FleetError as error:
        raise FleetError("budget_refused", f"the budget records cannot be read: {error.message}",
                         subject=key) from error
    problems = _problems(budget, stored, fleet, key, config.agents[key], now)
    if not problems:
        return []
    if not overrides.get("budget_override"):
        raise _refuse(key, problems)
    if environ.get("HERDR_PANE_ID"):
        raise FleetError("budget_refused", "budget decisions belong to the operator: a pane caller may not override",
                         subject=key, problems=problems)
    audit = event_audit.writer(environ, fleet, clock)
    for item in problems if not overrides.get("dry_run") else ():
        audit("budget_override", {"fleet": fleet, "agent": key, "pool": item["pool"], "reason": item["reason"]})
    return [{"pool": item["pool"], "reason": item["reason"]} for item in problems]
