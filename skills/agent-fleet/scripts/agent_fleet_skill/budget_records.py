"""The budget record store: append-only rules for a pool's pacing and cost, and who may write them.

Satisfies R-FLEET-101 (one append-only store; an end or a new record supersedes, nothing is removed), R-FLEET-102
(a record carries the operator's words and the date), R-FLEET-103 (only the quartermaster, the admiral, or the
operator records; a cap, and a raise of spending on a money pool, are the operator's), R-FLEET-104 (a record
expires by its `until` and is computed active on every read), R-FLEET-105 (a value above 100 is accepted on a
percent pool), R-FLEET-188 (`due`, `start+<hours>h`), R-FLEET-191 (a `day_target` for one local day), R-FLEET-099
(a grant is a record), R-FMT-024 (the schema is checked on every load and before every write), R-FMT-032
(`set_by` holds the pane as its own field).

Functions here take the list of records and the time; only `add` and `end` write, through `envelope.update`.
"""

from __future__ import annotations

import copy
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from agent_fleet_lib import envelope, time_forms
from agent_fleet_lib.closed_lists import ALL
from agent_fleet_lib.errors import FleetError, UsageError, remedy
from agent_fleet_lib.records import note
from agent_fleet_lib.schema_lite import schema_for

from .budget_policy import Budget, Pool

KIND = "agent-fleet-budget-records"
FILE_NAME = "budget-records.yaml"
TYPES = ALL["budget_record_types"]
MONEY_TYPES = ("target", "day_target", "ceiling", "grant")
SINGLE = ("target", "cap", "ceiling", "hold", "cost_hint", "warn")
FLEET_ONLY = ("target", "day_target", "cap", "ceiling", "warn")
_STR = {"type": "string"}
_INSTANT = {"type": "string", "x-format": "instant"}
RECORD_NODE = {
    "type": "object", "required": ["id", "pool", "type", "scope", "source", "set_by", "set_at"],
    "additionalProperties": False,
    "properties": {
        "id": _STR, "pool": _STR, "type": {"$ref": "closed-lists#/budget_record_types"}, "value": {"type": "number"},
        "scope": {"type": "object", "additionalProperties": False, "properties": {
            "agent": _STR, "model": {"type": "array", "items": _STR}, "effort": _STR, "fleet": _STR}},
        "until": _INSTANT, "due": {"type": "string", "pattern": r"^(start\+\d+h|.+T.+)$"},
        "day": {"type": "string", "pattern": r"^\d{4}-\d\d-\d\d$"},
        "source": {"type": "object", "required": ["text", "date"], "additionalProperties": False,
                   "properties": {"text": _STR, "date": {"type": "string", "pattern": r"^\d{4}-\d\d-\d\d$"}}},
        "set_by": {"type": "object", "required": ["address", "role", "pane"], "additionalProperties": False,
                   "properties": {"address": {"type": "string", "x-format": "address"},
                                  "role": {"$ref": "closed-lists#/record_roles"},
                                  "pane": {"type": ["string", "null"]}}},
        "set_at": _INSTANT, "supersedes": _STR, "stop_scope": {"enum": ["all"]}}}
SCHEMA = schema_for(KIND, {"properties": {"records": {"type": "array", "items": RECORD_NODE}},
                           "required": ["records"], "additionalProperties": False})
QUARTERMASTER_CALL = "quartermaster call"
OPERATOR_LINE = "operator command line"


def store_path(environ: Mapping[str, str]) -> Path:
    """Return the host-wide record file in `${XDG_STATE_HOME:-~/.local/state}/quartermaster`."""
    base = environ.get("XDG_STATE_HOME", "").strip()
    home = environ.get("HOME", "").strip()
    return (Path(base) if base else Path(home or Path.home()) / ".local" / "state") / "quartermaster" / FILE_NAME


def load(path: Path) -> list[dict]:
    """Return the records, or an empty list when the store does not exist yet."""
    return envelope.load(path, SCHEMA)["records"] if path.exists() else []


def is_active(record: dict, records: list[dict], now: datetime) -> bool:
    """Whether no record names this one in `supersedes` and its `until` is absent or later than now."""
    if any(other.get("supersedes") == record["id"] for other in records):
        return False
    return "until" not in record or time_forms.parse(record["until"]) > now


def active(records: list[dict], now: datetime) -> list[dict]:
    """Return the active records in the order written."""
    return [record for record in records if is_active(record, records, now)]


def scope_matches(record: dict, *, agent: str | None = None, model: str | None = None, effort: str | None = None,
                  fleet: str | None = None) -> bool:
    """Whether every key of the record's scope matches the seat: the agent without regard to case."""
    scope = record["scope"]
    return ((("agent" not in scope) or (agent is not None and scope["agent"].lower() == agent.lower()))
            and (("model" not in scope) or model in scope["model"])
            and (("effort" not in scope) or effort == scope["effort"])
            and (("fleet" not in scope) or fleet == scope["fleet"]))


def pick(records: list[dict], pool: str, kind: str, now: datetime, fleet: str | None = None) -> dict | None:
    """Return the active pool record of a type that applies in a fleet; one scoped to the fleet wins."""
    found = [record for record in active(records, now) if record["pool"] == pool and record["type"] == kind
             and scope_matches(record, fleet=fleet)]
    own = [record for record in found if "fleet" in record["scope"]]
    return (own or found or [None])[-1]


def effective_target(records: list[dict], pool: Pool, fleet: str | None,
                     now: datetime) -> tuple[float | None, dict | None]:
    """Return the pool's effective target and the record it and its due time come from.

    That is the active ceiling's value, else the active target's, else 100 for a percent pool; an amount pool
    has none unless a record names one.
    """
    for kind in ("ceiling", "target"):
        record = pick(records, pool.name, kind, now, fleet)
        if record is not None:
            return record["value"], record
    return (100, None) if pool.unit == "percent" else (None, None)


def grants(records: list[dict], pool: str, now: datetime, **seat: str | None) -> list[dict]:
    """Return the active grants of a pool whose scope matches the seat, the oldest `set_at` first."""
    found = [record for record in active(records, now) if record["pool"] == pool and record["type"] == "grant"
             and scope_matches(record, **seat)]
    return sorted(found, key=lambda record: time_forms.parse(record["set_at"]))


@dataclass(frozen=True)
class Roles:
    """The roles the guard needs from the policy: the quartermaster's and the admiral's names, and the fleet."""

    fleet: str
    quartermaster: str | None = None
    admiral: str | None = None

    def holder(self) -> tuple[str, str] | None:
        """Return the quartermaster role holder's name and role: the quartermaster, else the admiral."""
        if self.quartermaster:
            return self.quartermaster, "quartermaster"
        return (self.admiral, "admiral") if self.admiral else None


LiveSeats = Callable[[], Mapping[str, str] | None]


def _refused(roles: Roles) -> FleetError:
    holder = roles.holder()
    return FleetError("budget_decision_refused", "budget decisions belong to the admiral or configured "
                      f"quartermaster ({holder[0] if holder else 'the operator'})", subject="caller")


def authorize(environ: Mapping[str, str], roles: Roles, live: LiveSeats | None, operator_only: bool) -> dict:
    """Return the `set_by` record of the caller, or raise `budget_decision_refused` (the guard of the policy).

    A caller with no `HERDR_PANE_ID` is outside herdr, the operator, and is allowed. A pane caller is allowed
    only when it is the live seat of the quartermaster role holder, and never when `operator_only`. When herdr
    cannot be reached the seat cannot be confirmed and the caller is refused.
    """
    pane = environ.get("HERDR_PANE_ID", "")
    if not pane:
        return {"address": f"operator@{roles.fleet}", "role": "operator", "pane": None}
    holder = roles.holder()
    seats = live() if live is not None else None
    if operator_only or holder is None or seats is None:
        raise _refused(roles)
    same = {name: where for name, where in seats.items() if name.lower() == holder[0].lower()}
    if len(same) > 1:
        raise FleetError("budget_decision_refused", "the role holder matches several live seats: "
                         + ", ".join(sorted(same)), subject="caller", candidates=sorted(same))
    if list(same.values()) != [pane]:
        raise _refused(roles)
    return {"address": f"{holder[0].lower()}@{roles.fleet}", "role": holder[1], "pane": pane}


@dataclass(frozen=True)
class Extra:
    """The switches only some types take, and `computed_day`, today's computed line for a `day_target` call."""

    due: str | None = None
    day: str | None = None
    stop_scope: str | None = None
    warn: float | None = None
    computed_day: float | None = None


@dataclass(frozen=True)
class Request:
    """What `add` was asked for, after the command line was read; `until` is a time, `due` is stored text."""

    type: str
    pool: Pool
    value: float | None
    scope: dict
    until: datetime | None
    source: dict
    extra: Extra = field(default_factory=Extra)

    @property
    def quartermaster_call(self) -> bool:
        """Whether the record's source is the quartermaster's own call and not the operator's words."""
        return self.source["text"] == QUARTERMASTER_CALL


def _check_shape(request: Request, now: datetime) -> None:
    kind, pool = request.type, request.pool
    if kind == "hold" and request.value is not None:
        raise UsageError("a hold takes no value", subject="value")
    if kind != "hold" and request.value is None:
        raise UsageError(f"a {kind} needs a value", subject="value")
    if request.value is not None and request.value < 0:
        raise UsageError("a value is not negative", subject="value")
    if kind == "grant" and (request.until is None or request.until <= now):
        raise UsageError("a grant needs --until, a time in the future", subject="until")
    if request.until is not None and request.until <= now:
        raise UsageError("--until must be in the future", subject="until")
    if kind == "grant" and pool.unit == "percent" and not 1 <= request.value <= 100:
        raise UsageError("a grant on a percent pool is 1 to 100 points", subject="value")
    if kind in FLEET_ONLY and set(request.scope) - {"fleet"}:
        raise UsageError(f"a {kind} takes only the fleet scope", subject="scope",
                         remedies=[remedy("use --scope-fleet only")])
    if kind == "cost_hint" and len(request.scope.get("model", [])) != 1:
        raise UsageError("a cost_hint names exactly one --model", subject="model")
    if kind == "warn" and pool.unit != "amount":
        raise UsageError("a warn is for an amount pool", subject="pool")
    if request.extra.due is not None and (kind not in ("target", "ceiling") or pool.unit != "percent"):
        raise UsageError("--due is for a target or ceiling on a percent pool", subject="due")
    if request.extra.stop_scope is not None and kind != "cap":
        raise UsageError("--stop-scope is for a cap", subject="stop_scope")
    if request.extra.warn is not None and (kind != "cap" or pool.unit != "amount"):
        raise UsageError("--warn is for a cap on an amount pool", subject="warn")
    if request.extra.day is not None and kind != "day_target":
        raise UsageError("--day is for a day_target", subject="day")
    if kind == "day_target" and pool.unit != "percent":
        raise UsageError("a day_target is for a percent pool", subject="pool")


def _check_quartermaster_call(request: Request, records: list[dict], budget: Budget, fleet: str,
                              now: datetime) -> None:
    kind, pool = request.type, request.pool
    easy = kind in ("hold", "cost_hint", "warn") or (kind == "grant" and not pool.money)
    if not easy and kind in ("target", "ceiling"):
        current, record = effective_target(records, pool, fleet, now)
        same_due = (record or {}).get("due") == request.extra.due
        easy = (current is not None and same_due
                and abs(request.value - current) <= budget.small_adjustment_max_percent)
    if kind == "day_target":
        computed = request.extra.computed_day
        easy = computed is not None and abs(request.value - computed) <= budget.small_adjustment_max_percent
    if not easy:
        raise UsageError(f"a {kind} needs the operator's words: use --source and --source-date",
                         subject="quartermaster_call",
                         remedies=[remedy("record the operator's words", ["--source", "TEXT"])])


def _next_id(records: list[dict], pool: str, kind: str, now: datetime) -> str:
    prefix = f"{pool}-{kind}-"
    taken = {record["id"].removeprefix(prefix) for record in records if record["id"].startswith(prefix)}
    return prefix + time_forms.unique_compact(now, taken)


def _superseded(request: Request, records: list[dict], now: datetime) -> dict | None:
    if request.type not in (*SINGLE, "day_target"):
        return None
    for record in active(records, now):
        if (record["pool"], record["type"], record["scope"]) == (request.pool.name, request.type, request.scope) \
                and record.get("day") == request.extra.day:
            return record
    return None


def _build(request: Request, records: list[dict], set_by: dict, now: datetime,
           notes: list[dict]) -> tuple[dict, dict | None]:
    previous = _superseded(request, records, now)
    record: dict = {"id": _next_id(records, request.pool.name, request.type, now), "pool": request.pool.name,
                    "type": request.type}
    if request.value is not None:
        record["value"] = request.value
    record["scope"] = request.scope
    extra = request.extra
    for name, value in (("until", request.until and time_forms.format_instant(request.until)), ("due", extra.due),
                        ("day", extra.day), ("stop_scope", extra.stop_scope)):
        if value is not None:
            record[name] = value
    record.update(source=request.source, set_by=set_by, set_at=time_forms.format_instant(now))
    if previous is not None:
        record["supersedes"] = previous["id"]
        notes.append(note("dropped", switch="supersedes", old=previous["id"]))
    return record, previous


def _warn_record(request: Request, cap: dict) -> Request:
    return Request("warn", request.pool, request.extra.warn,
                   {key: value for key, value in cap["scope"].items() if key == "fleet"}, request.until,
                   request.source)


@dataclass(frozen=True)
class Writer:
    """What a write needs besides its request: the store, the policy's roles and pools, the caller's world."""

    path: Path
    roles: Roles
    budget: Budget
    environ: Mapping[str, str]
    live: LiveSeats | None

    def apply(self, change: Callable[[dict], None], dry_run: bool) -> None:
        """Run `change` on the store's body under its lock and write it; a dry run changes a copy and writes none."""
        if dry_run:
            change({"records": copy.deepcopy(load(self.path))})
        else:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            envelope.update(self.path, SCHEMA, change, lambda: {"records": []})


def add(writer: Writer, request: Request, now: datetime, notes: list[dict], dry_run: bool = False) -> list[dict]:
    """Append the record the request asks for, and with `--warn` its warn record; return the records written.

    The guard runs first. An active record of the same pool, type, and scope is superseded, with a `dropped`
    note, and the whole file is checked before it is written.
    """
    _check_shape(request, now)
    money = request.pool.money and request.type in MONEY_TYPES
    set_by = authorize(writer.environ, writer.roles, writer.live, request.type == "cap" or money)
    written: list[dict] = []

    def change(body: dict) -> None:
        stored = body["records"]
        if request.quartermaster_call:
            _check_quartermaster_call(request, stored, writer.budget, writer.roles.fleet, now)
        record, _ = _build(request, stored, set_by, now, notes)
        stored.append(record)
        written.append(record)
        if request.extra.warn is not None:
            extra, _ = _build(_warn_record(request, record), stored, set_by, now, notes)
            stored.append(extra)
            written.append(extra)

    writer.apply(change, dry_run)
    return written


def end(writer: Writer, selector: list[str], source: dict, now: datetime, dry_run: bool = False) -> dict:
    """End one active record, named by its id or by `POOL TYPE`, by appending a record that supersedes it.

    The ending record has the same pool, type, scope, and value, and `until` set to now, so the old record is
    history at once. A `POOL TYPE` that matches several active records is refused with their ids.
    """
    ended: list[dict] = []

    def change(body: dict) -> None:
        stored = body["records"]
        found = _select(stored, selector, now)
        money = writer.budget.pool(found["pool"]).money and found["type"] in MONEY_TYPES
        set_by = authorize(writer.environ, writer.roles, writer.live, found["type"] == "cap" or money)
        kept = {key: found[key] for key in ("pool", "type", "value", "scope", "day") if key in found}
        record = {"id": _next_id(stored, found["pool"], found["type"], now), **kept,
                  "until": time_forms.format_instant(now), "source": source, "set_by": set_by,
                  "set_at": time_forms.format_instant(now), "supersedes": found["id"]}
        stored.append(record)
        ended.append(record)

    writer.apply(change, dry_run)
    return ended[0]


def _select(records: list[dict], selector: list[str], now: datetime) -> dict:
    live = active(records, now)
    if len(selector) == 1:
        found = [record for record in live if record["id"] == selector[0]]
        subject = selector[0]
    else:
        found = [record for record in live if (record["pool"], record["type"]) == tuple(selector)]
        subject = " ".join(selector)
    if len(found) != 1:
        ids = [record["id"] for record in found] or [record["id"] for record in live]
        raise FleetError("record_not_found", f"{len(found)} active records match {subject!r}", subject=subject,
                         candidates=ids[:5])
    return found[0]


def status_of(record: dict, entry: dict | None, records: list[dict], now: datetime) -> str:
    """Return a grant record's status: `revoked` or `expired` from the records, else its stored status."""
    if any(other.get("supersedes") == record["id"] for other in records):
        return "revoked"
    if time_forms.parse(record["until"]) <= now:
        return "expired"
    return entry["status"] if entry else "granted"
