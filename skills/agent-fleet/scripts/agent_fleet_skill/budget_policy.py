"""The `budget` mapping of the quartermaster's policy: the pools, their allowances, and the shared budget settings.

Satisfies R-FLEET-056 to R-FLEET-059 and R-FLEET-098 (a pool declares its meter and, when the operator allows
notional work, an allowance with a reserve, a reset-eve window, cheap models, and a burn check; a fleet override
only lowers it), R-FLEET-099 (the policy holds no grant, so a `budget.grants` key is refused and names
`fleet-budget add grant`), R-FLEET-205, R-FLEET-206 and R-FLEET-219 (the meter timeout of a pool, and its default
from the one agent kind its members name), R-FLEET-200 to R-FLEET-202 (`shared`, `models` with `spills_to`, and
`allowed_models`), R-FLEET-113 (`unit` and `money`), R-FLEET-188 (`window_hours`).

The policy file's own schema belongs to the policy tool; `BUDGET_NODE` is the shape of its `budget` key, for that
schema to include, and `parse` is the one reader of it. Nothing here writes a policy.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from agent_fleet_lib import file_check, yaml_subset
from agent_fleet_lib.errors import FleetError, remedy
from agent_fleet_lib.fileio import read_text
from agent_fleet_lib.schema_lite import iter_errors

DEFAULT_METER_TIMEOUT = 10
DEFAULT_MAX_AGE = 1800
POLICY_KIND = "agent-fleet-policy"
_STR = {"type": "string"}
_NUMBER = {"type": "number"}
_STRINGS = {"type": "array", "items": _STR}
_CLOCK = {"type": "string", "pattern": r"^([01]\d|2[0-3]):[0-5]\d$"}


def _object(properties: dict, required: tuple[str, ...] = ()) -> dict:
    return {"type": "object", "properties": properties, "required": list(required), "additionalProperties": False}


def _count(minimum: int, maximum: int | None = None) -> dict:
    return {"type": "integer", "minimum": minimum, **({} if maximum is None else {"maximum": maximum})}


ALLOWANCE_KEYS = {
    "reserve_percent": _count(0, 100), "reset_eve_hours": _count(0), "burn_check_minutes": _count(1),
    "cheap_models": {"type": "array", "items": _object({"model": _STR, "effort": _STR}, ("model",))}}
POOL_NODE = _object({
    "name": {"type": "string", "pattern": r"^[a-z][a-z0-9_-]{0,31}$"}, "money": {"type": "boolean"},
    "unit": {"enum": ["percent", "amount"]}, "window_hours": {"type": "number", "minimum": 1},
    "meter": _object({"command": _STRINGS, "timeout_seconds": _count(1), "max_age_seconds": _count(1),
                      "step": {"type": "number", "minimum": 0}}, ("command",)),
    "allowance": _object(ALLOWANCE_KEYS), "fleet_override": _object(ALLOWANCE_KEYS),
    "members": {"type": "array", "items": _object({"name_pattern": _STR, "tui": _STR})},
    "coordinators": _STRINGS, "coordination_only": {"type": "boolean"}, "shared": {"type": "boolean"},
    "spills_to": _STR, "models": _STRINGS,
    "allowed_models": {"type": "array", "items": _object({"model": _STR, "efforts": _STRINGS}, ("model",))},
    "stop_scope": {"enum": ["workers", "all"]}, "stop_mode": {"enum": ["finish", "hard"]},
    "amount_alert_percents": {"type": "array", "items": _NUMBER}}, ("name", "meter"))
BUDGET_NODE = _object({
    "over_pace_percent": _count(0), "behind_pace_percent": _count(0), "small_adjustment_max_percent": _count(0),
    "quiet_hours": _object({"start": _CLOCK, "end": _CLOCK}, ("start", "end")),
    "pools": {"type": "array", "items": POOL_NODE},
    "breach_margin_points": {"type": "number", "minimum": 0}, "jump_points": {"type": "number", "minimum": 0},
    "restop_points": {"type": "number", "minimum": 0}, "meter_down_reads": _count(1),
    "amount_alert_percents": {"type": "array", "items": _NUMBER},
    "reset_near_points": {"type": "number", "minimum": 0}, "reset_expiry_days": {"type": "number", "minimum": 0},
    "quiet_days": {"type": "array", "items": {"type": "string", "pattern": r"^\d{4}-\d\d-\d\d$"}}})


@dataclass(frozen=True)
class CheapModel:
    """A model, and optionally the one effort, that a pool allows a notional seat."""

    model: str
    effort: str | None = None


@dataclass(frozen=True)
class Allowance:
    """What the operator lets notional work spend on a pool."""

    reserve_percent: int
    reset_eve_hours: int
    cheap_models: tuple[CheapModel, ...]
    burn_check_minutes: int


@dataclass(frozen=True)
class Meter:
    """How a pool is read: its argv, its timeout, the age past which a reading is stale, its step, its window."""

    command: tuple[str, ...]
    timeout_seconds: int
    max_age_seconds: int
    step: float
    window_hours: float | None


@dataclass(frozen=True)
class Member:
    """One `members` entry: the seats whose herdr name matches the pattern and whose TUI is `tui`, either or both."""

    name_pattern: str | None = None
    tui: str | None = None


@dataclass(frozen=True)
class Rules:
    """Who spends a pool and where it spills: its members, coordinators, models, and the pool it spills to."""

    allowed_models: tuple[tuple[str, tuple[str, ...] | None], ...] = ()
    members: tuple[Member, ...] = ()
    coordinators: tuple[str, ...] = ()
    coordination_only: bool = False
    shared: bool = False
    spills_to: str | None = None
    models: tuple[str, ...] = ()


@dataclass(frozen=True)
class Stops:
    """How the watch stops a pool: who it stops, how, and the shares of an amount pool at which it alerts."""

    scope: str = "workers"
    mode: str = "finish"
    amount_alert_percents: tuple[float, ...] | None = None


@dataclass(frozen=True)
class Pool:
    """One declared pool."""

    name: str
    unit: str
    money: bool
    meter: Meter
    allowance: Allowance | None
    rules: Rules
    stops: Stops

    @property
    def window_hours(self) -> float | None:
        """The expected length of the pool's window, which the window checks, or None."""
        return self.meter.window_hours

    @property
    def shared(self) -> bool:
        """Whether others outside the fleet also spend the pool."""
        return self.rules.shared

    @property
    def allowed_models(self) -> tuple[tuple[str, tuple[str, ...] | None], ...]:
        """The models and efforts a seat on the pool may use; empty for no limit."""
        return self.rules.allowed_models


@dataclass(frozen=True)
class Tuning:
    """The watch's tuning keys of the `budget` mapping, each with its default."""

    behind_pace_percent: float = 15
    breach_margin_points: float = 1
    jump_points: float = 5
    restop_points: float = 0.5
    meter_down_reads: int = 3
    amount_alert_percents: tuple[float, ...] = (50, 90)
    reset_near_points: float = 5
    reset_expiry_days: float = 3
    quiet_days: tuple[str, ...] = ()


@dataclass(frozen=True)
class Budget:
    """The `budget` mapping: the pools and the settings the gate, the day lines, and the watch read."""

    pools: tuple[Pool, ...]
    over_pace_percent: int
    small_adjustment_max_percent: int
    quiet_hours: tuple[str, str] | None
    tuning: Tuning = Tuning()

    def pool(self, name: str) -> Pool:
        """Return the declared pool, or raise `pool_unknown` listing the declared names."""
        for item in self.pools:
            if item.name == name:
                return item
        raise FleetError("pool_unknown", f"the policy declares no pool {name!r}", subject=name,
                         candidates=[item.name for item in self.pools],
                         remedies=[remedy("declare the pool with fleet-monitor-policy set")])


def _invalid(message: str, subject: object, **details: object) -> FleetError:
    return FleetError("policy_invalid", message, subject=str(subject), **details)


def _allowance(node: Mapping | None) -> Allowance | None:
    if node is None:
        return None
    models = node.get("cheap_models", [])
    if not models:
        raise _invalid("an allowance needs a non-empty cheap_models list", "allowance")
    return Allowance(node.get("reserve_percent", 15), node.get("reset_eve_hours", 0),
                     tuple(CheapModel(item["model"], item.get("effort")) for item in models),
                     node.get("burn_check_minutes", 15))


def default_timeout(members: list[Mapping], kind_timeouts: Mapping[str, int]) -> int:
    """Return the meter timeout a pool takes when it names none: its one agent kind's, else 10 (R-FLEET-219)."""
    kinds = {item.get("tui", "").lower() for item in members}
    if len(kinds) == 1 and all(item.get("tui") for item in members):
        return kind_timeouts.get(kinds.pop(), DEFAULT_METER_TIMEOUT)
    return DEFAULT_METER_TIMEOUT


def _pool(node: Mapping, kind_timeouts: Mapping[str, int]) -> Pool:
    meter = node["meter"]
    if node.get("fleet_override") is not None and node.get("allowance") is None:
        raise _invalid("a fleet_override on a pool with no allowance is invalid", node["name"])
    if bool(node.get("spills_to")) != bool(node.get("models")):
        raise _invalid("models is required with spills_to and refused without it", node["name"])
    members = node.get("members", [])
    if any(not item for item in members):
        raise _invalid("a member names a name_pattern, a tui, or both", node["name"])
    timeout = meter.get("timeout_seconds") or default_timeout(members, kind_timeouts)
    allowed = tuple((item["model"], tuple(item["efforts"]) if "efforts" in item else None)
                    for item in node.get("allowed_models", []))
    rules = Rules(allowed, tuple(Member(item.get("name_pattern"), item.get("tui")) for item in members),
                  tuple(node.get("coordinators", ())), node.get("coordination_only", False),
                  node.get("shared", False), node.get("spills_to"), tuple(node.get("models", ())))
    alerts = node.get("amount_alert_percents")
    stops = Stops(node.get("stop_scope", "workers"), node.get("stop_mode", "finish"),
                  None if alerts is None else tuple(alerts))
    return Pool(node["name"], node.get("unit", "percent"), node.get("money", False),
                Meter(tuple(meter["command"]), timeout, meter.get("max_age_seconds", DEFAULT_MAX_AGE),
                      meter.get("step", 1), node.get("window_hours")),
                _allowance(node.get("allowance")), rules, stops)


def parse(budget: Mapping, kind_timeouts: Mapping[str, int] | None = None) -> Budget:
    """Return the checked `budget` mapping, or raise `policy_invalid` naming up to 20 problems.

    `kind_timeouts` maps a TUI name to its `meter_timeout_seconds`.
    """
    if "grants" in budget:
        command = ["fleet_budget.py", "add", "grant", "POOL", "AMOUNT", "--until", "TIME"]
        raise _invalid("budget.grants is gone: a grant is a record; run fleet-budget add grant", "budget.grants",
                       remedies=[remedy("record the grant", command)])
    for node in budget.get("pools", []):
        for member in node.get("members", []):
            if isinstance(member, dict) and "agent_kind" in member and "tui" not in member:
                member["tui"] = member.pop("agent_kind")  # the key synonym `agent_kind` reads as `tui` (OQ-11)
    found = iter_errors(budget, BUDGET_NODE)
    if found:
        raise _invalid("the budget mapping does not match its schema", "budget", problems=found[:20])
    pools = tuple(_pool(node, kind_timeouts or {}) for node in budget.get("pools", []))
    names = [item.name for item in pools]
    if len(set(names)) != len(names):
        raise _invalid("a pool name is declared twice", "budget.pools")
    amount = {item.name for item in pools if item.unit == "amount"}
    for node in budget.get("pools", []):
        if node.get("spills_to") and node["spills_to"] not in amount:
            raise _invalid(f"spills_to {node['spills_to']!r} is not a declared amount pool", node["name"])
    quiet = budget.get("quiet_hours")
    return Budget(pools, budget.get("over_pace_percent", 5), budget.get("small_adjustment_max_percent", 2),
                  (quiet["start"], quiet["end"]) if quiet else None, _tuning(budget))


def _tuning(budget: Mapping) -> Tuning:
    base = Tuning()
    names = ("behind_pace_percent", "breach_margin_points", "jump_points", "restop_points", "meter_down_reads",
             "reset_near_points", "reset_expiry_days")
    values = {name: budget[name] for name in names if name in budget}
    shares = tuple(budget.get("amount_alert_percents", base.amount_alert_percents))
    return Tuning(**values, amount_alert_percents=shares, quiet_days=tuple(budget.get("quiet_days", ())))


def effective_allowance(pool: Pool, override: Mapping | None) -> Allowance | None:
    """Return the allowance a fleet gets: each key's more restrictive value of the pool's and the fleet's override.

    A higher reserve, a lower reset-eve window, a longer burn check, and the cheap models both list are the
    more restrictive ones. A pool with no allowance has none.
    """
    base = pool.allowance
    if base is None or not override:
        return base
    models = base.cheap_models
    if "cheap_models" in override:
        listed = {(entry["model"], entry.get("effort")) for entry in override["cheap_models"]}
        models = tuple(item for item in models if (item.model, item.effort) in listed)
    return Allowance(max(base.reserve_percent, override.get("reserve_percent", 0)),
                     min(base.reset_eve_hours, override.get("reset_eve_hours", base.reset_eve_hours)),
                     models, max(base.burn_check_minutes, override.get("burn_check_minutes", 0)))


def in_quiet_hours(window: tuple[str, str] | None, clock: str) -> bool:
    """Whether the local `HH:MM` falls in the quiet hours; a window that ends before it starts spans midnight."""
    if window is None:
        return False
    start, end = window
    return start <= clock < end if start <= end else clock >= start or clock < end


_NAME = re.compile(r"[a-z][a-z0-9_-]{0,31}")


def policy_path(config_folder: Path, fleet: str) -> Path:
    """Return the quartermaster's policy file for a fleet name, `<config>/fleets/<fleet>/policy.yaml`."""
    if not _NAME.fullmatch(fleet):
        raise FleetError("usage", f"{fleet!r} is not a fleet name", subject=fleet)
    return config_folder / "fleets" / fleet / "policy.yaml"


def load(path: Path, kind_timeouts: Mapping[str, int] | None = None) -> tuple[Budget, dict]:
    """Read a policy file; return its checked budget and the whole policy mapping, for its role sections."""
    text = read_text(path)
    file_check.check_text(text, path, POLICY_KIND)
    try:
        body = yaml_subset.loads(text)
    except yaml_subset.YamlError as error:
        raise FleetError("yaml_invalid", f"{path}: {error}", subject=str(path), line=error.line) from error
    return parse(body.get("budget", {}), kind_timeouts), body
