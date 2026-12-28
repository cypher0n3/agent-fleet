"""The notional work gate: whether a captain may open a cloud seat for notional work on a budget pool.

Satisfies R-FLEET-046 and R-FLEET-100 (notional work opens only when it is cheap and does not tax the budget),
R-FLEET-056 to R-FLEET-058 (the allowance: reserve, pace gate, reset-eve window, cheap models, burn check; a
money pool, quiet hours, and a pool with no allowance open only under a grant), R-FLEET-099 and OQ-17c (a grant
is a record; its status and baseline are stored in the `grants` map, written once, under the state file's lock),
R-FLEET-105 (usage above 100), R-FLEET-188 (the line uses the effective target), R-FLEET-202 (a hold or a model
outside `allowed_models` denies), R-FLEET-115 (the answer carries the pool's cost hint), OQ-17g (a `blocked`
task pauses burn tracking), R-STATE-026 (every value the rules read is stored: the readings, the seats, the burn
check, and the grants are in the monitor state file, and the event log is only written).

The rules run in the order of docs/specs/agent-fleet.md#notional-work-gate. The gate reads and writes nothing
outside what it is given: the pools and records, the state file, the meter, the board, and the backend registry
come in through `Gate`, so a test or another tool can supply each.
"""

from __future__ import annotations

import statistics
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime

from agent_fleet_lib import time_forms

from . import budget_policy, budget_readings, budget_records, budget_windows, grant_state, pool_tasks
from .budget_policy import Budget, Pool
from .owned_state import empty_pool_notional
from .state_access import StateAccess

DEFAULT_BURN_MINUTES = 15
HISTORY = 10
Audit = Callable[[str, dict], None]


@dataclass(frozen=True)
class Seat:
    """The facts a captain declares for the seat it wants to open."""

    name: str
    tui: str
    model: str | None
    effort: str | None
    pool: str | None = None


@dataclass(frozen=True)
class Sources:
    """What the gate decides from: the pools, the records, the fleet, and the fleet's allowance overrides."""

    budget: Budget
    records: list[dict]
    fleet: str
    overrides: Mapping[str, Mapping]


@dataclass(frozen=True)
class Outside:
    """The four things outside the budget that the gate asks.

    `backend` answers rule 1: None for a cloud seat, else whether a local seat is allowed and why.
    `read` runs the pool's meter now and returns the reading and the text of a failure.
    `tasks` lists the board's tasks and `is_local` says whether a seat name is a local entry.
    """

    backend: Callable[[Seat], tuple[bool, str] | None]
    read: Callable[[Pool], tuple[dict, str | None]]
    tasks: Callable[[], list[dict]]
    is_local: Callable[[str | None], bool]


@dataclass(frozen=True)
class Gate:
    """One gate run's inputs."""

    sources: Sources
    outside: Outside
    state: StateAccess
    audit: Audit
    clock: Callable[[], datetime]


@dataclass(frozen=True)
class Look:
    """What rules 5 to 8 read about the pool: the reading, the usage, the window, and the effective allowance."""

    pool: Pool
    reading: dict
    used: float
    window: tuple[str, str]
    allowance: budget_policy.Allowance | None


def grant_command(pool: str) -> str:
    """Return the command that records a grant on the pool, for the captain to fill in and send."""
    return f"fleet-budget add grant {pool} <AMOUNT> --until <TIME> --quartermaster-call"


def model_allowed(pool: Pool, model: str | None, effort: str | None) -> bool:
    """Whether the pool's `allowed_models` lets a seat with this model and effort run; no list lets every one."""
    if not pool.allowed_models:
        return True
    for allowed, efforts in pool.allowed_models:
        if model == allowed and (efforts is None or effort in efforts):
            return True
    return False


def active_hold(records: list[dict], pool: str, now: datetime, fleet: str, seat: Seat) -> dict | None:
    """Return the first active hold of the pool whose scope matches the seat and the fleet, or None."""
    for record in budget_records.active(records, now):
        if record["pool"] == pool and record["type"] == "hold" and budget_records.scope_matches(
                record, agent=seat.name, model=seat.model, effort=seat.effort, fleet=fleet):
            return record
    return None


def cost_hint(pool: Pool, records: list[dict], notional: dict, seat: Seat, now: datetime,
              fleet: str) -> float | None:
    """Return the points an hour the seat's model and effort spend: its record, else the learned median, else None.

    A shared pool has no learned value, since its rises include use outside the fleet.
    """
    for record in budget_records.active(records, now):
        if (record["pool"], record["type"]) == (pool.name, "cost_hint") and budget_records.scope_matches(
                record, model=seat.model, effort=seat.effort, fleet=fleet):
            return record["value"]
    measured = notional.get("burn", {}).get(seat.model or "", {}).get(seat.effort or "", [])
    return None if pool.shared or not measured else statistics.median(measured)


def _answer(allowed: bool, reason: str, **fields: object) -> dict:
    return {"allowed": allowed, "reason": reason, **fields}


def _denial(reason: str, pool: str | None = None, **fields: object) -> dict:
    return _answer(False, reason, **({"pool": pool} if pool else {}), **fields)


def _pool_denial(gate: Gate, seat: Seat, now: datetime) -> tuple[Pool | None, dict | None]:
    """Rule 2 and the hold and `allowed_models` denials that come before the grant (R-FLEET-202)."""
    names = [item.name for item in gate.sources.budget.pools]
    if seat.pool is None or seat.pool not in names:
        return None, _denial("a cloud seat must name --pool, a pool the policy declares", candidates=names)
    pool = gate.sources.budget.pool(seat.pool)
    hold = active_hold(gate.sources.records, pool.name, now, gate.sources.fleet, seat)
    if hold is not None:
        return pool, _denial(f"hold {hold['id']} until {hold.get('until', 'standing')}", pool.name)
    if not model_allowed(pool, seat.model, seat.effort):
        return pool, _denial(f"the pool allows only {[item[0] for item in pool.allowed_models]}", pool.name)
    return pool, None


def _usable_grant(gate: Gate, pool: Pool, seat: Seat, now: datetime) -> dict | None:
    entries = gate.state.read().get("grants", {})
    for record in budget_records.grants(gate.sources.records, pool.name, now, agent=seat.name, model=seat.model,
                                        effort=seat.effort, fleet=gate.sources.fleet):
        status = entries.get(record["id"], {}).get("status", "granted")
        if status in ("granted", "started"):
            return record
    return None


def _without_grant(gate: Gate, pool: Pool, allowance: object, now: datetime) -> dict | None:
    """Rule 4: a money pool, a pool with no allowance, and quiet hours deny without a grant."""
    command = grant_command(pool.name)
    if pool.money:
        return _denial("a money pool opens only under a grant", pool.name, grant_command=command)
    if allowance is None or pool.unit == "amount":
        return _denial("the pool has no allowance for notional work", pool.name, grant_command=command)
    if budget_policy.in_quiet_hours(gate.sources.budget.quiet_hours, now.astimezone().strftime("%H:%M")):
        return _denial("quiet hours: no notional work opens without a grant", pool.name, grant_command=command)
    return None


def _listed(models: object, seat: Seat) -> bool:
    return any(item.model == seat.model and item.effort in (None, seat.effort) for item in models)


def _cheap(look: Look, seat: Seat, grant: dict | None) -> dict | None:
    """Rule 6: the seat's model and effort are in the cheap models, or in the grant's models when it names some."""
    if grant is not None and "model" in grant["scope"]:
        listed = seat.model in grant["scope"]["model"]
    elif look.allowance is not None:
        listed = _listed(look.allowance.cheap_models, seat)
    else:
        listed = True
    return None if listed else _denial("the model and effort are not in the cheap models", look.pool.name)


def _window(readings: dict, look_reading: dict, pool: Pool, now: datetime) -> tuple[str, str]:
    return budget_windows.in_force(look_reading, readings.get("last_no_drift"), pool.window_hours, now)


def _grant_line(gate: Gate, look: Look, grant: dict) -> tuple[float | None, dict | None]:
    """Rule 7 with a grant: start it on first use, and return its line, or a denial when it is fully spent."""
    stored = gate.state.read().get("grants", {}).get(grant["id"])
    if stored is not None and stored["status"] == "started" and stored["baseline"] is None:
        return None, _denial("the grant is started with no baseline and is treated as spent", look.pool.name)
    started: list[bool] = []
    baseline: list[float] = []

    def change(grants: dict) -> None:
        if grant_state.start(grants, grant["id"], look.reading["read_at"], look.used):
            started.append(True)
        baseline.append(grants[grant["id"]]["baseline"])

    gate.state.update("grants", change)
    if started:
        gate.audit("grant_start", {"pool": look.pool.name, "grant": grant["id"], "read_at": look.reading["read_at"],
                                   "used": look.used})
    if baseline[0] is None:
        return None, _denial("the grant is started with no baseline and is treated as spent", look.pool.name)
    return baseline[0] + grant["value"], None


def _pace_line(gate: Gate, look: Look, now: datetime) -> tuple[float | None, dict | None]:
    """Rule 7 without a grant: the mark less the reserve, or in the reset-eve window the reserve of the whole."""
    target, _ = budget_records.effective_target(gate.sources.records, look.pool, gate.sources.fleet, now)
    start, resets = look.window
    mark = budget_windows.mark(target, start, resets, now)
    if look.used > mark + gate.sources.budget.over_pace_percent:
        return None, _denial(f"the pool is over pace: {look.used} is past the mark {mark:.1f}", look.pool.name)
    allowance = look.allowance
    eve = (time_forms.parse(resets) - now).total_seconds() / 3600
    if allowance.reset_eve_hours > 0 and eve <= allowance.reset_eve_hours:
        return target - allowance.reserve_percent, None
    return mark - allowance.reserve_percent / 100 * (100 - look.used), None


def _running(gate: Gate, pool: Pool) -> tuple[list[dict], list[dict]]:
    found: dict[str | None, list[dict]] = {pool_tasks.RUNNING: [], pool_tasks.PAUSED: [], None: []}
    for task in gate.outside.tasks():
        found[pool_tasks.share(task, pool.name, gate.outside.is_local)].append(task)
    return found[pool_tasks.RUNNING], found[pool_tasks.PAUSED]


def _check_start(running: list[dict], notional: dict, look: Look, read_at: str) -> dict:
    """Return the burn check in force: the stored one of this window, else one started at the earliest seat."""
    check = notional["burn_check"]
    if check is not None and budget_windows.same_time(check["resets"], look.reading["resets"], budget_windows.HOUR):
        return check
    here = [notional["seats"][pool_tasks.assignee_name(task)] for task in running]
    here = [seat for seat in here if budget_windows.same_time(seat["resets"], look.reading["resets"],
                                                              budget_windows.HOUR)]
    first = min(here, key=lambda seat: time_forms.parse(seat["started_at"]), default=None)
    if first is None:
        return {"started_at": read_at, "used": look.used, "resets": look.reading["resets"]}
    return {"started_at": first["started_at"], "used": first["used"], "resets": first["resets"]}


@dataclass(frozen=True)
class Burn:
    """The result of the burn check: a denial or None, and what to store."""

    denial: dict | None
    check: dict | None
    measured: tuple[str, str, float] | None = None


def _burn(gate: Gate, look: Look, line: float, now: datetime) -> Burn:
    """Rule 8: with seats running, allow another only when one more check period of burn stays under the line."""
    notional = gate.state.read().get("notional", {}).get(look.pool.name, empty_pool_notional())
    running, paused = _running(gate, look.pool)
    if not running:
        return Burn(None, notional["burn_check"] if paused else None)
    if any(pool_tasks.assignee_name(task) not in notional["seats"] for task in running):
        return Burn(_denial("a running notional task has no stored seat record: no further seat opens until it ends",
                            look.pool.name), notional["burn_check"])
    check = _check_start(running, notional, look, look.reading["read_at"])
    minutes = (now - time_forms.parse(check["started_at"])).total_seconds() / 60
    period = look.allowance.burn_check_minutes if look.allowance else DEFAULT_BURN_MINUTES
    if minutes < period:
        return Burn(_denial(f"the burn check needs {period - minutes:.0f} more minutes", look.pool.name), check)
    rise, seats = look.used - check["used"], len(running)
    burn = (rise if rise > 0 else look.pool.meter.step or 1) / seats
    kinds = {(notional["seats"][pool_tasks.assignee_name(task)]["model"],
              notional["seats"][pool_tasks.assignee_name(task)]["effort"]) for task in running}
    measured = None
    if len(kinds) == 1 and not look.pool.shared:
        model, effort = next(iter(kinds))
        measured = (model, effort, max(rise, 0) / seats / (minutes / 60))
    projected = look.used + burn * (seats + 1)
    if projected >= line:
        return Burn(_denial(f"{seats} seats burn {burn:.1f} points per period: {projected:.1f} reaches the line "
                            f"{line:.1f}", look.pool.name), check, measured)
    return Burn(None, check, measured)


def _remember(gate: Gate, look: Look, seat: Seat | None, burn: Burn) -> None:
    """Store the burn check and any measurement, and the seat when it was allowed.

    The seats whose tasks are all closed are dropped (a seat with no task yet stays).
    """
    tasks = gate.outside.tasks()

    def change(notional: dict) -> None:
        pool = notional.setdefault(look.pool.name, empty_pool_notional())
        closed = {}
        for task in tasks:
            closed.setdefault(pool_tasks.assignee_name(task), []).append(pool_tasks.state(task) == "closed")
        for name in [name for name in pool["seats"] if closed.get(name) and all(closed[name])]:
            del pool["seats"][name]
        pool["burn_check"] = burn.check
        if burn.measured is not None:
            model, effort, rate = burn.measured
            history = pool["burn"].setdefault(model, {}).setdefault(effort, [])
            history.append(rate)
            del history[:-HISTORY]
        if seat is not None:
            pool["seats"][seat.name] = {"tui": seat.tui, "model": seat.model or "", "effort": seat.effort or "",
                                        "started_at": look.reading["read_at"], "used": look.used,
                                        "resets": look.reading["resets"]}

    gate.state.update("notional", change)
    if burn.measured is not None:
        gate.audit("burn", {"pool": look.pool.name, "model": burn.measured[0] or "", "effort": burn.measured[1] or "",
                            "points_per_hour": burn.measured[2]})
    if seat is not None:
        gate.audit("notional_start", {"pool": look.pool.name, "seat": seat.name, "tui": seat.tui,
                                      "model": seat.model or "", "effort": seat.effort or "",
                                      "read_at": look.reading["read_at"], "used": look.used})


def _measure(gate: Gate, pool: Pool, allowance: object, now: datetime) -> tuple[Look | None, dict | None]:
    """Rule 5: read the meter now; an unreadable pool opens nothing."""
    reading, detail = gate.outside.read(pool)
    if reading["result"] != "ok":
        return None, _denial(f"the meter is unreadable ({reading['error']}): {detail}", pool.name)
    stored = gate.state.read().get("readings", {}).get(pool.name, {})
    used = budget_readings.spent(reading, stored.get("recent", []))
    window = _window(stored, reading, pool, now)
    return Look(pool, reading, used, window, allowance), None


def decide(gate: Gate, seat: Seat) -> dict:
    """Run the gate's eight rules for a seat; return the answer, `allowed` and `reason` with the facts behind them."""
    now = gate.clock()
    local = gate.outside.backend(seat)
    if local is not None:
        return _answer(local[0], local[1])
    pool, denial = _pool_denial(gate, seat, now)
    if denial is not None:
        return denial
    allowance = budget_policy.effective_allowance(pool, gate.sources.overrides.get(pool.name))
    grant = _usable_grant(gate, pool, seat, now)
    if grant is None:
        denial = _without_grant(gate, pool, allowance, now)
        if denial is not None:
            return denial
    look, denial = _measure(gate, pool, allowance, now)
    if denial is not None:
        return denial
    denial = _cheap(look, seat, grant)
    if denial is not None:
        return denial
    line, denial = _grant_line(gate, look, grant) if grant else _pace_line(gate, look, now)
    if denial is None and look.used >= line:
        denial = _denial(f"usage {look.used} is at or past the line {line:.1f}", pool.name)
    notional = gate.state.read().get("notional", {}).get(pool.name, empty_pool_notional())
    hint = cost_hint(pool, gate.sources.records, notional, seat, now, gate.sources.fleet)
    if denial is not None:
        return {**denial, "cost_hint": hint}
    burn = _burn(gate, look, line, now)
    _remember(gate, look, None if burn.denial else seat, burn)
    if burn.denial is not None:
        return {**burn.denial, "cost_hint": hint}
    return _answer(True, "within the allowance", pool=pool.name, used=look.used, line=round(line, 2), cost_hint=hint,
                   **({"grant": grant["id"]} if grant else {}))
