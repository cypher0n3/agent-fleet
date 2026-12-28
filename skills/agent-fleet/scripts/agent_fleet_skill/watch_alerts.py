"""The alerts one tick of the budget watch raises for one pool, each with its text, event, and recipients.

Satisfies docs/specs/fleet-budget.md#stops-and-breaches (`stop`, `carried`, `breach`), #urgent-push,
#floors-for-coordination-only-pools, #jumps, #amount-pools (`amount`, `amount_warn`, `amount_stop`, quiet-mode
stops), #spills-to-paid-use, #early-and-free-resets (`early_reset`, `reset_usable`, `reset_expiring`), the
`window_drift` alarm of #window-objects, and #shortfall-lines (`window_end` and `day_end`, log lines sent to nobody).

Every function is pure: it is given the `Facts` of the tick and returns the alerts that hold now. The book decides
which of them are new; a condition that still holds is returned again at each tick.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta

from agent_fleet_lib import time_forms

from . import budget_policy, budget_records, budget_windows, budget_pool, watch_book, watch_crew
from .watch_crew import Seat


@dataclass(frozen=True)
class Setting:
    """What a tick reads of the fleet: the budget, the role holders, the records, the live seats, and the fleet."""

    budget: budget_policy.Budget
    roles: budget_records.Roles
    records: list[dict]
    seats: list[Seat]
    fleet: str


@dataclass(frozen=True)
class Facts:
    """What one pool's alerts are decided from: the setting, the pool's view and reading, and the previous sample."""

    setting: Setting
    view: budget_pool.View
    reading: dict
    previous: dict | None
    now: datetime

    @property
    def pool(self) -> budget_policy.Pool:
        """The pool."""
        return self.view.pool

    @property
    def day(self) -> str:
        """The local date of the tick."""
        return self.now.astimezone().date().isoformat()

    @property
    def window(self) -> str:
        """The start of the window in force, as the scope of an alert that is sent once for a window."""
        return time_forms.format_instant(self.view.window[0]) if self.view.window else self.reading["start"]

    @property
    def relay(self) -> tuple[str, ...]:
        """The quartermaster, who relays an alert to the operator."""
        return watch_crew.quartermaster(self.setting.roles)


@dataclass(frozen=True)
class Route:
    """Where an alert goes: its recipients, the ones of them that get the worker text, and the inbox and the push."""

    recipients: tuple[str, ...] = ()
    workers: tuple[str, ...] = ()
    worker_text: str | None = None
    inbox: bool = False
    push: bool = False


@dataclass(frozen=True)
class Alert:
    """One alert: its type, scope, line, text, the event it writes once, and its route."""

    type: str
    scope: str
    line: float | None
    text: str
    event: tuple[str, dict]
    route: Route = field(default_factory=Route)


def _points(value: float) -> str:
    return format(round(value, 2), "g")


def _shared_note(pool: budget_policy.Pool) -> str:
    return " Usage includes use outside the fleet." if pool.shared else ""


def _stop_texts(facts: Facts, headline: str, quiet: bool) -> tuple[str, str]:
    """Return the stop text and the worker text: the first line, then what each reader does."""
    pool = facts.pool.name
    first = f"{headline} This is the budget watch, not the operator."
    if quiet:
        coverage = ("Every seat, captains and coordinators included, now does only landings, failures, and operator "
                    f"items, and opens no new seat on {pool}. The quartermaster relays a request for more.")
    else:
        coverage = (f"The stop covers workers and routine subagents only. Captains and coordinators keep coordinating "
                    f"and open no new seat on {pool}. The quartermaster's work is not stopped, and the quartermaster "
                    "relays a request for a grant.")
    worker = (f"{first} Finish your current unit (commit, gate, push, report), take nothing new, and then close."
              f"{_shared_note(facts.pool)}")
    return f"{first} {coverage}{_shared_note(facts.pool)}", worker


def _stop(facts: Facts, kind: str, headline: str, quiet: bool) -> tuple[Route, str, str, list[str]]:
    """Return the route, the texts, and the prompted addresses of a stop or an `amount_stop`."""
    everyone, workers = watch_crew.stop_recipients(facts.pool, facts.setting.seats)
    text, worker = _stop_texts(facts, headline, quiet)
    route = Route(watch_crew.unique([*facts.relay, *everyone]), workers, worker, inbox=kind == "amount_stop")
    prompted = [watch_book.address(name, facts.setting.fleet) for name in everyone]
    return route, text, worker, prompted


def _relay_address(facts: Facts) -> str:
    return watch_book.address(facts.relay[0] if facts.relay else "operator", facts.setting.fleet)


def stop_family(facts: Facts) -> list[Alert]:
    """Return the `stop`, `carried`, `floor`, and `breach` alerts of a percent pool."""
    pool, view = facts.pool, facts.view
    if pool.unit != "percent" or view.line is None:
        return []
    used, line, cap = view.used, view.line, view.cap
    day_target, found = line.target, []
    base = {"pool": pool.name, "used": used, "day_target": round(day_target, 2)}
    if used >= day_target:
        if pool.rules.coordination_only:
            found.append(_floor(facts, base))
        elif line.start_value >= day_target:
            found.append(Alert("carried", facts.day, round(day_target, 2), f"{pool.name} began the day past its line.",
                               ("carried", base)))
        else:
            found.append(_stop_alert(facts, base, cap))
    margin = facts.setting.budget.tuning.breach_margin_points
    edge = cap if cap is not None else day_target + margin
    if (cap is not None or not pool.rules.coordination_only) and line.start_value <= edge < used:
        found.append(Alert("breach", facts.day, round(edge, 2),
                           f"BREACH: {pool.name} is at {_points(used)} percent, past {_points(edge)}. "
                           "This is the budget watch, not the operator.",
                           ("breach", {**base, "cap": cap}), Route(facts.relay, inbox=True, push=True)))
    return found


def _stop_alert(facts: Facts, base: dict, cap: float | None) -> Alert:
    pool, used, day_target = facts.pool, base["used"], base["day_target"]
    headline = (f"STOP: {pool.name} is at {_points(used)} percent, at or past today's line of "
                f"{_points(day_target)}.")
    route, text, _, prompted = _stop(facts, "stop", headline, pool.stops.scope == "all")
    data = {**base, "cap": cap, "prompted": prompted, "relays": _relay_address(facts)}
    return Alert("stop", f"{facts.day}/{facts.window}", day_target, text, ("stop", data), route)


def _floor(facts: Facts, base: dict) -> Alert:
    entry = facts.view.entry
    ranges = ", ".join(f"{label} {entry[key]['low']:g} to {entry[key]['high']:g}"
                       for label, key in (("at the day's end", "projected_day"), ("at the reset", "projected"))
                       if key in entry)
    text = (f"FLOOR: {facts.pool.name} is at {_points(base['used'])} percent, at or past today's line of "
            f"{_points(base['day_target'])} (target {_points(facts.view.target)}). Projected range: "
            f"{ranges or 'not known yet'}. That range is what coordination alone reaches.")
    return Alert("floor", facts.day, base["day_target"], text, ("floor", base), Route(facts.relay))


def jump_alerts(facts: Facts) -> list[Alert]:
    """Return the `jump` alert of a percent pool whose usage rose by more than `jump_points` since the last sample."""
    pool, previous = facts.pool, facts.previous
    if pool.unit != "percent" or previous is None:
        return []
    used = facts.view.used
    if used - previous["used"] <= facts.setting.budget.tuning.jump_points:
        return []
    minutes = int((facts.now - time_forms.parse(previous["read_at"])).total_seconds() // 60)
    text = (f"JUMP: {pool.name} rose from {_points(previous['used'])} to {_points(used)} percent in {minutes} "
            f"minutes. This is an alert only." + _shared_note(pool))
    route = Route(watch_crew.unique([*facts.relay, *watch_crew.jump_recipients(pool, facts.setting.seats)]))
    data = {"pool": pool.name, "from": previous["used"], "to": used, "minutes": minutes}
    return [Alert("jump", facts.reading["read_at"], None, text, ("jump", data), route)]


def amount_alerts(facts: Facts) -> list[Alert]:
    """Return the `amount`, `amount_warn`, and `amount_stop` alerts of an amount pool."""
    pool, view = facts.pool, facts.view
    if pool.unit != "amount":
        return []
    budget = view.cap if view.cap is not None else view.target
    spent, name, found = view.used, pool.name, []
    shares = pool.stops.amount_alert_percents or facts.setting.budget.amount_alert_percents
    for share in (shares if budget is not None else ()):
        if spent >= budget * share / 100:
            text = f"{name} has spent {_points(spent)}, {_points(share)} percent of its budget of {_points(budget)}."
            found.append(Alert("amount", facts.window, share, text,
                               ("amount", {"pool": name, "percent": share, "spent": spent}), Route(facts.relay)))
    warn = budget_records.pick(facts.setting.records, name, "warn", facts.now, facts.setting.fleet)
    if warn is not None and spent >= warn["value"]:
        found.append(Alert("amount_warn", facts.window, warn["value"],
                           f"{name} has spent {_points(spent)}, at or past its warning of {_points(warn['value'])}.",
                           ("amount_warn", {"pool": name, "warn": warn["value"], "spent": spent}), Route(facts.relay)))
    if view.cap is not None and spent >= view.cap:
        cap = budget_records.pick(facts.setting.records, name, "cap", facts.now, facts.setting.fleet)
        quiet = pool.stops.scope == "all" or cap.get("stop_scope") == "all"
        headline = f"STOP: {name} has spent {_points(spent)}, at or past its cap of {_points(view.cap)}."
        route, text, _, _ = _stop(facts, "amount_stop", headline, quiet)
        found.append(Alert("amount_stop", facts.window, view.cap, text,
                           ("amount_stop", {"pool": name, "cap": view.cap, "spent": spent}), route))
    return found


def _free_values(facts: Facts) -> tuple[int, bool, str | None]:
    reading = facts.reading
    return reading.get("free_resets") or 0, bool(reading.get("applicable")), reading.get("free_expires")


def notice_alerts(facts: Facts) -> list[Alert]:
    """Return the spill, early reset, free reset, and window drift alerts, each told to the quartermaster alone or
    with the captains it names."""
    pool, view, reading = facts.pool, facts.view, facts.reading
    used, name, found = view.used, pool.name, []
    available, applicable, expires = _free_values(facts)
    if pool.unit == "percent" and pool.rules.spills_to and used >= 100:
        data = {"pool": name, "used": used, "spills_to": pool.rules.spills_to}
        text = (f"SPILL: {name} is at {_points(used)} percent. Further use of its models now charges "
                f"{pool.rules.spills_to}. Move seats off those models, or ask the quartermaster for a grant on "
                f"{pool.rules.spills_to}.")
        route = Route(watch_crew.unique([*facts.relay, *watch_crew.spill_recipients(pool, facts.setting.seats)]))
        found.append(Alert("spill", facts.window, None, text, ("spill", data), route))
    found.extend(_early_reset(facts))
    near = used >= 100 - facts.setting.budget.tuning.reset_near_points
    high = view.entry.get("projected", {}).get("high", 0)
    if pool.unit == "percent" and applicable and (near or high >= 100):
        found.append(Alert("reset_usable", facts.window, None,
                           f"{name} is at {_points(used)} percent and a free reset can be applied now.",
                           ("reset_usable", {"pool": name, "used": used, "available": available,
                                             "resets": reading["resets"]}), Route(facts.relay)))
    soon = facts.now + timedelta(days=facts.setting.budget.tuning.reset_expiry_days)
    if available > 0 and expires and facts.now < time_forms.parse(expires) <= soon:
        found.append(Alert("reset_expiring", facts.day, None, f"{available} free reset of {name} expires {expires}.",
                           ("reset_expiring", {"pool": name, "available": available, "expires": expires}),
                           Route(facts.relay)))
    if reading["drift"] != "none":
        data = {"pool": name, "drift": reading["drift"], "start": reading["start"], "resets": reading["resets"]}
        found.append(Alert("window_drift", f"{reading['drift']}/{reading['start']}", None,
                           f"The window of {name} drifts ({reading['drift']}): it starts {reading['start']} and "
                           f"resets {reading['resets']}.", ("window_drift", data), Route(facts.relay)))
    return found


def _new_window(facts: Facts, previous: dict) -> bool:
    """Whether the window in force starts later than the previous sample's by more than the tolerance."""
    start, resets = facts.reading["start"], facts.reading["resets"]
    length = (time_forms.parse(resets) - time_forms.parse(start)).total_seconds() / 3600
    within = budget_windows.tolerance(facts.pool.window_hours, length)
    return (time_forms.parse(start) - time_forms.parse(previous["window"]["start"])) > within


def _early_reset(facts: Facts) -> list[Alert]:
    previous = facts.previous
    if previous is None or not (facts.reading["early_reset"] and _new_window(facts, previous)
                                and previous["used"] > 0):
        return []
    name, before = facts.pool.name, previous["used"]
    text = (f"EARLY RESET: {name} had used {_points(before)} when its window reset early. The new window resets "
            f"{facts.reading['resets']}.")
    data = {"pool": name, "used_before": before, "read_at": facts.reading["read_at"]}
    return [Alert("early_reset", facts.window, None, text, ("early_reset", data), Route(facts.relay))]


def log_lines(facts: Facts) -> tuple[list[tuple[str, dict]], dict | None]:
    """Return the `window_end` and `day_end` log lines of the tick, and the `last_window` result when there is one."""
    previous, name = facts.previous, facts.pool.name
    if previous is None:
        return [], None
    lines, last = [], None
    ended = budget_windows.state(previous["used"], previous["window"]["start"], previous["window"]["read_at"])
    if _new_window(facts, previous) and ended != "pending-start" and previous.get("target") is not None:
        short = max(previous["target"] - previous["used"], 0)
        lines.append(("window_end", {"pool": name, "used": previous["used"], "target": previous["target"],
                                     "short": short}))
        last = {"at": time_forms.format_instant(facts.now), "used": previous["used"], "target": previous["target"],
                "short": short}
    if (time_forms.parse(previous["read_at"]).astimezone().date().isoformat() != facts.day
            and facts.pool.unit == "percent"):
        known = {"day_target": previous["day_target"]} if previous.get("day_target") is not None else {}
        lines.append(("day_end", {"pool": name, "used": previous["used"], **known}))
    return lines, last


def all_alerts(facts: Facts) -> list[Alert]:
    """Return every alert that holds for the pool now, in the order the watch raises them."""
    return [*stop_family(facts), *amount_alerts(facts), *jump_alerts(facts), *notice_alerts(facts)]
