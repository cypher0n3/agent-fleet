"""The command line of `fleet_budget.py`: `add`, `end`, `list`, and `window` over the budget record store.

Satisfies R-FLEET-101 to R-FLEET-105 and R-FLEET-188 to R-FLEET-191 (records, their words, their guard, expiry,
`due`, and the `day_target`), R-FLEET-099 (`add grant POOL AMOUNT --until TIME`), R-FLEET-106 (`window POOL`),
R-FLEET-077 to R-FLEET-093 and BR-02 (position-free switches, synonyms, and an unknown switch refused,
since `add` and `end` change something), R-FLEET-151 to R-FLEET-156 (`--input` documents and piped batches),
R-OUT-001 (one YAML document on standard output), R-STATE-036 (the exit status comes from the error).

The commands `check-in`, `watch`, and `hints` are not built here. Every outside thing the commands need comes in
through `Process`: the environment, the clock, standard input, the herdr seats, the event log writer, the monitor
state file, and the meter runner.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import TextIO

from agent_fleet_lib import fleet_config, locked_file, records, time_forms, tolerant_cli
from agent_fleet_lib.errors import FleetError, UsageError, remedy
from agent_fleet_lib.input_repair import CommandSpec, Field
from agent_fleet_lib.tolerant_cli import Cli, Command

from . import (budget_policy, budget_pool, budget_records, budget_report, budget_tick, budget_watch,
               budget_windows, cli_run, event_audit, grant_state, meter, state_paths, watch_alerts, watch_crew,
               watch_outside)
from .state_access import StateAccess

COMMON = ("fleet", "dry_run")
LIST_CAP = 20
_FLEET_ENVIRONMENT = fleet_config.FLEET_VARIABLE
TABLE = {
    "add": ("Append a budget record: TYPE POOL [VALUE]",
            "type pool value source source_date until stop_scope warn due day scope_fleet agent model effort",
            "quartermaster_call", "model", "type pool value"),
    "end": ("End one active record by its ID, or by POOL TYPE", "id type source source_date", "", "", "id type"),
    "list": ("List the active records, or every record with --all", "", "all", "", ""),
    "window": ("Print a pool's window", "pool", "", "", "pool"),
    "check-in": ("Print the budget result and write the pace file", "", "", "", ""),
    "watch": ("Run one tick of the budget watch", "", "", "", ""),
    "hints": ("Print the cost hints of a pool", "pool", "", "", "pool"),
}
SYNONYMS = {"list": {"full": "all"}}
_DURATION = re.compile(r"(\d+(?:\.\d+)?)([smhdw])")
_UNITS = {"s": 1, "m": 60, "h": 3600, "d": 86400, "w": 604800}
Audit = Callable[[str, dict], None]


REQUIRED = {"add": ("type", "pool"), "window": ("pool",), "end": ("id",), "hints": ("pool",)}


def _command(name: str) -> Command:
    summary, strings, flags, lists, positionals = TABLE[name]
    flag_names = (*flags.split(), "dry_run")
    names = dict.fromkeys((*strings.split(), *flag_names, "fleet"))
    fields = tuple(Field(item, allowed=budget_records.TYPES if item == "type" else None,
                         required=item in REQUIRED.get(name, ())) for item in names)
    spec = CommandSpec(name, fields, SYNONYMS.get(name, {}), changes=name in ("add", "end"))
    return Command(spec, frozenset(flag_names), frozenset(lists.split()), tuple(positionals.split()),
                   summary=summary)


CLI = Cli(tuple(_command(name) for name in TABLE))


@dataclass
class Seams:
    """What a run reads from outside the budget: herdr seats, the event log writer, the state file, the meter."""

    live: budget_records.LiveSeats | None = None
    audit: Audit | None = None
    state: Callable[[Mapping[str, str], str], StateAccess] | None = None
    run: meter.Run = meter.run_command
    kind_timeouts: Mapping[str, int] = field(default_factory=dict)
    roster: Callable[[str], list[watch_crew.Seat]] | None = None
    send: Callable[[str, str], str] | None = None


@dataclass
class Process(cli_run.Process):
    """The shared process of a tool run, and the outside seams of the budget."""

    seams: Seams = field(default_factory=Seams)


def state_access(process: Process, fleet: str) -> StateAccess:
    """Return the fleet's monitor state file, the one `state_paths` names, unless the state seam gives another."""
    if process.seams.state is not None:
        return process.seams.state(process.environ, fleet)
    return StateAccess(state_paths.state_file(process.environ, fleet), process.clock)


def audit_of(process: Process, fleet: str) -> Audit:
    """Return the event writer: the audit seam, else the event log writer of the fleet."""
    return process.seams.audit or event_audit.writer(process.environ, fleet, process.clock)


@dataclass(frozen=True)
class Loaded:
    """A fleet's quartermaster policy, read: its budget, its role holders, and the fleet name."""

    fleet: str
    budget: budget_policy.Budget
    roles: budget_records.Roles
    operator_inbox: str | None = None
    urgent_push: tuple[str, ...] = ()


def load_policy(arguments: dict, process: Process) -> Loaded:
    """Read the quartermaster's policy for `--fleet`, else `$FLEET_MONITOR_FLEET`."""
    fleet = arguments.get("fleet") or process.environ.get(_FLEET_ENVIRONMENT)
    if not fleet:
        raise UsageError(f"name the fleet: --fleet NAME or {_FLEET_ENVIRONMENT}", subject="fleet")
    folder = fleet_config.config_folder(process.environ)
    budget, body = budget_policy.load(budget_policy.policy_path(folder, str(fleet)), process.seams.kind_timeouts)
    names = {role: (body.get(role) or {}).get("name") for role in ("quartermaster", "admiral")}
    roles = budget_records.Roles(str(fleet), names["quartermaster"], names["admiral"])
    holder = (body.get("quartermaster") if names["quartermaster"] else body.get("admiral")) or {}
    inbox = (body.get("quartermaster") or {}).get("operator_inbox") or body.get("operator_inbox")
    return Loaded(str(fleet), budget, roles, inbox, tuple(holder.get("urgent_push") or ()))


def when(text: str, now: datetime, switch: str) -> datetime:
    """Read a timestamp (no zone is UTC) or a duration such as `24h` or `1h30m`, counted from now."""
    given = text.strip()
    pieces = _DURATION.findall(given)
    if pieces and "".join(number + unit for number, unit in pieces) == given:
        return now + timedelta(seconds=sum(float(number) * _UNITS[unit] for number, unit in pieces))
    try:
        moment = datetime.fromisoformat(given)
    except ValueError as error:
        raise UsageError(f"--{switch} {text!r} is not a timestamp or a duration such as 24h", subject=switch) from error
    if not re.search(r"[Tt ]\d", given):
        raise UsageError(f"--{switch} {text!r} needs a time of day, or a duration such as 24h", subject=switch)
    return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)


def _number(text: object, switch: str, notes: list[dict]) -> float:
    given = str(text)
    plain = given.removesuffix("%")
    try:
        number = float(plain)
    except ValueError as error:
        raise UsageError(f"{switch} {given!r} is not a number", subject=switch) from error
    if plain != given:
        notes.append(records.note("normalized", switch=switch, old=given, new=plain))
    return int(number) if number.is_integer() else number


def _words(text: str, notes: list[dict]) -> str:
    folded = re.sub(r"\s*[\r\n]+\s*", " / ", text.strip())
    if not folded:
        raise UsageError("the operator's words are empty", subject="source")
    if folded != text:
        notes.append(records.note("folded_breaks", switch="source"))
    return folded


def _source(arguments: dict, in_pane: bool, now: datetime, notes: list[dict]) -> dict:
    """Return the record's `source`: the words and their date, `quartermaster call`, or the operator's command line."""
    today = now.astimezone().date().isoformat()
    text, date = arguments.get("source"), arguments.get("source_date")
    if arguments.get("quartermaster_call"):
        if text is not None or date is not None:
            raise UsageError("give --quartermaster-call or the operator's words, not both", subject="source")
        return {"text": budget_records.QUARTERMASTER_CALL, "date": today}
    if text is None and in_pane:
        raise UsageError("a pane caller records the operator's words: give --source TEXT", subject="source")
    if date is None:
        notes.append(records.note("defaulted", switch="source_date", new=today))
    if text is None:
        notes.append(records.note("defaulted", switch="source", new=budget_records.OPERATOR_LINE))
    return {"text": budget_records.OPERATOR_LINE if text is None else _words(str(text), notes),
            "date": str(date or today)}


def _due(text: str, now: datetime) -> str:
    start = re.fullmatch(r"start\+(.+)", text.strip(), re.IGNORECASE)
    if start is None:
        return time_forms.format_instant(when(text, now, "due"))
    seconds = (when(start.group(1), now, "due") - now).total_seconds()
    return f"start+{round(seconds / 3600)}h"


def _day(arguments: dict, now: datetime, notes: list[dict]) -> str | None:
    if arguments.get("type") != "day_target":
        return arguments.get("day")
    today = now.astimezone().date()
    given = arguments.get("day")
    if given is None:
        notes.append(records.note("defaulted", switch="day", new=today.isoformat()))
        return today.isoformat()
    try:
        day = datetime.fromisoformat(str(given)).date()
    except ValueError as error:
        raise UsageError(f"--day {given!r} is not a date YYYY-MM-DD", subject="day") from error
    if day < today:
        raise UsageError("--day is not in the past", subject="day")
    return day.isoformat()


def _scope(arguments: dict) -> dict:
    scope = {"fleet": arguments.get("scope_fleet"), "agent": arguments.get("agent"),
             "model": arguments.get("model"), "effort": arguments.get("effort")}
    return {key: value for key, value in scope.items() if value}


def _readings(loaded: Loaded, process: Process, pool: str) -> dict | None:
    return state_access(process, loaded.fleet).read().get("readings", {}).get(pool)


def _reset_time(text: str, pool: str, loaded: Loaded, process: Process) -> datetime:
    """Return the `resets_at` of the last readable reading of `pool`, for `--until reset` or `reset:<pool>`."""
    name = loaded.budget.pool(text.partition(":")[2] or pool).name
    reading = (_readings(loaded, process, name) or {}).get("latest_ok")
    if reading is None:
        raise UsageError(f"--until {text} needs a readable reading of {name}, and there is none", subject="until",
                         remedies=[remedy("read the meter", ["meter_reader.py", "--fleet", loaded.fleet, name])])
    return time_forms.parse(reading["resets"])


def _until(arguments: dict, day: str | None, now: datetime,
           reset: Callable[[str], datetime]) -> datetime | None:
    """Return the expiry: the end of the day for a `day_target`, else `--until`, which may be `reset`."""
    until = arguments.get("until")
    if day is not None:
        if until is not None:
            raise UsageError("a day_target ends with its day: leave out --until", subject="until")
        return (datetime.fromisoformat(day) + timedelta(days=1)).astimezone()
    if until is None:
        return None
    text = str(until).strip()
    return reset(text) if text == "reset" or text.startswith("reset:") else when(text, now, "until")


def _computed_day(arguments: dict, loaded: Loaded, process: Process, now: datetime) -> float | None:
    """Return today's computed line for the pool, before any `day_target` record, or None when it has none."""
    pool = loaded.budget.pool(str(arguments["pool"]))
    found = budget_records.load(budget_records.store_path(process.environ))
    plain = [item for item in found if item["type"] != "day_target"]
    sample = budget_watch.load(budget_watch.path(process.environ)).get(pool.name, {}).get("last_sample")
    shown = budget_pool.view(pool, budget_pool.Inputs(loaded.budget, plain, _readings(loaded, process, pool.name),
                                                      sample, loaded.fleet), now)
    return None if shown.line is None else shown.line.target


def _request(arguments: dict, loaded: Loaded, process: Process, notes: list[dict]) -> budget_records.Request:
    now = process.clock()
    in_pane = bool(process.environ.get("HERDR_PANE_ID"))
    value, warn, due = arguments.get("value"), arguments.get("warn"), arguments.get("due")
    day = _day(arguments, now, notes)
    source = _source(arguments, in_pane, now, notes)
    computed = (_computed_day(arguments, loaded, process, now)
                if arguments["type"] == "day_target" and source["text"] == budget_records.QUARTERMASTER_CALL
                else None)
    extra = budget_records.Extra(None if due is None else _due(str(due), now), day, arguments.get("stop_scope"),
                                 None if warn is None else _number(warn, "warn", notes), computed)
    pool = str(arguments["pool"])

    def reset(text: str) -> datetime:
        return _reset_time(text, pool, loaded, process)

    return budget_records.Request(
        arguments["type"], loaded.budget.pool(pool),
        None if value is None else _number(value, "value", notes), _scope(arguments),
        _until(arguments, day, now, reset), source, extra)


def _event_name(record: dict) -> str:
    return record["set_by"]["address"].partition("@")[0]


def _add(arguments: dict, loaded: Loaded, process: Process, notes: list[dict]) -> dict:
    now = process.clock()
    request = _request(arguments, loaded, process, notes)
    path = budget_records.store_path(process.environ)
    writer = budget_records.Writer(path, loaded.roles, loaded.budget, process.environ, process.seams.live)
    written = budget_records.add(writer, request, now, notes, bool(arguments.get("dry_run")))
    if arguments.get("dry_run"):
        return {"result": records.result_record("unchanged", "budget_record", written[0]["id"], str(path)),
                "records": written}
    state = state_access(process, loaded.fleet)
    for item in written:
        if item["type"] == "grant" and state.path.exists():
            state.update("grants", lambda grants, record=item: grant_state.ensure(grants, record["id"]))
        value = "none" if item.get("value") is None else item["value"]
        audit_of(process, loaded.fleet)("budget_add", {"id": item["id"], "type": item["type"], "pool": item["pool"],
                                                       "value": value, "name": _event_name(item)})
    return {"result": records.result_record("created", "budget_record", written[0]["id"], str(path)),
            "records": written}


def _end(arguments: dict, loaded: Loaded, process: Process, notes: list[dict]) -> dict:
    now = process.clock()
    in_pane = bool(process.environ.get("HERDR_PANE_ID"))
    selector = [str(arguments["id"])] + ([str(arguments["type"])] if arguments.get("type") else [])
    path = budget_records.store_path(process.environ)
    writer = budget_records.Writer(path, loaded.roles, loaded.budget, process.environ, process.seams.live)
    ended = budget_records.end(writer, selector, _source(arguments, in_pane, now, notes), now,
                               bool(arguments.get("dry_run")))
    if arguments.get("dry_run"):
        return {"result": records.result_record("unchanged", "budget_record", ended["supersedes"], str(path)),
                "records": [ended]}
    state = state_access(process, loaded.fleet)
    if ended["type"] == "grant" and state.path.exists():
        everything = budget_records.load(path)
        state.update("grants", lambda grants: grant_state.settle(grants, everything, now))
    audit_of(process, loaded.fleet)("budget_end", {"id": ended["supersedes"], "name": _event_name(ended)})
    change = records.change("until", None, ended["until"])
    return {"result": records.result_record("updated", "budget_record", ended["supersedes"], str(path), [change]),
            "records": [ended]}


def _listing(arguments: dict, loaded: Loaded, process: Process) -> dict:
    now = process.clock()
    path = budget_records.store_path(process.environ)
    everything = budget_records.load(path)
    state = state_access(process, loaded.fleet)
    entries: dict = {}
    if state.path.exists():
        state.update("grants", lambda grants: grant_state.settle(grants, everything, now))
        entries = state.read().get("grants", {})
    found = everything if arguments.get("all") else budget_records.active(everything, now)
    shown = [{**item, **({"status": budget_records.status_of(item, entries.get(item["id"]), everything, now)}
                         if item["type"] == "grant" else {})} for item in found]
    document: dict = {"records": shown[:LIST_CAP]}
    if len(shown) > LIST_CAP:
        document["left_out"] = len(shown) - LIST_CAP
        document["source"] = str(path)
        document["remedies"] = [remedy("list every record", ["fleet_budget.py", "list", "--all"])]
    label = "records" if arguments.get("all") else "active records"
    document["summary"] = {"text": f"{len(shown)} {label}", "counts": {"records": len(shown)}}
    return document


def _window(arguments: dict, loaded: Loaded, process: Process) -> dict:
    pool = loaded.budget.pool(str(arguments["pool"]))
    stored = state_access(process, loaded.fleet).read().get("readings", {}).get(pool.name, {})
    reading = stored.get("latest_ok")
    if reading is None:
        raise FleetError("meter_unreadable", f"no readable reading of {pool.name} is stored", subject=pool.name,
                         remedies=[remedy("read the meter", ["meter_reader.py", "--fleet", loaded.fleet, pool.name])])
    return budget_windows.window_object(pool.name, reading, pool.window_hours)


def _outside(loaded: Loaded, process: Process) -> budget_tick.Outside:
    seams = process.seams
    return budget_tick.Outside(
        audit_of(process, loaded.fleet), state_access(process, loaded.fleet), seams.roster or budget_tick.no_seats,
        seams.send or budget_tick.not_sent,
        watch_outside.file_inbox(loaded.operator_inbox, loaded.fleet, process.clock) or budget_tick.no_inbox,
        watch_outside.command_push(loaded.urgent_push, seams.run), seams.run)


def _tick(arguments: dict, loaded: Loaded, process: Process) -> dict:
    now, dry = process.clock(), bool(arguments.get("dry_run"))
    outside = _outside(loaded, process)
    found = budget_records.load(budget_records.store_path(process.environ))
    setting = watch_alerts.Setting(loaded.budget, loaded.roles, found, outside.roster(loaded.fleet), loaded.fleet)
    results = budget_tick.run_all(budget_tick.Run(now, setting, outside, dry), budget_watch.path(process.environ))
    pools = [item.entry for item in results]
    document: dict = {"generated_at": time_forms.format_instant(now), "alerts": [a for r in results for a in r.alerts]}
    counts = {"pools": len(pools), "alerts": len(document["alerts"])}
    document.update(pools=pools, summary={"text": f"{counts['pools']} pools, {counts['alerts']} alerts",
                                          "counts": counts})
    if dry:
        document["dry_run"] = True
    if any(item["status"] in ("stale", "unknown", "error") for item in pools):
        document["exit"] = "general_error"
    return document


def _watch(arguments: dict, loaded: Loaded, process: Process, notes: list[dict]) -> dict:
    """Run one tick under `budget-watch.lock`, which it does not wait for."""
    file = budget_watch.path(process.environ)
    file.parent.mkdir(parents=True, exist_ok=True)
    try:
        with locked_file.locked(file.with_name("budget-watch"), timeout=0):
            return _tick(arguments, loaded, process)
    except FleetError as error:
        if error.code != "lock_timeout":
            raise
    notes.append(records.note("skipped_locked"))
    return {"summary": {"text": "another watch tick holds the lock", "counts": {"pools": 0, "alerts": 0}}}


def _check_in(loaded: Loaded, process: Process) -> dict:
    return budget_report.check_in(loaded.budget, loaded.fleet, process.environ, state_access(process, loaded.fleet),
                                  process.clock())


def _hints(arguments: dict, loaded: Loaded, process: Process) -> dict:
    pool = loaded.budget.pool(str(arguments["pool"]))
    stored = state_access(process, loaded.fleet).read().get("notional", {}).get(pool.name, {})
    found = budget_records.load(budget_records.store_path(process.environ))
    return budget_report.hints(pool, found, stored, loaded.fleet, process.clock())


def _handle(operation: tolerant_cli.Parsed, process: Process, notes: list[dict]) -> dict:
    arguments = operation.arguments
    loaded = load_policy(arguments, process)
    if operation.command == "check-in":
        return _check_in(loaded, process)
    if operation.command == "watch":
        return _watch(arguments, loaded, process, notes)
    if operation.command == "hints":
        return _hints(arguments, loaded, process)
    if operation.command == "add":
        return _add(arguments, loaded, process, notes)
    if operation.command == "end":
        return _end(arguments, loaded, process, notes)
    if operation.command == "list":
        return _listing(arguments, loaded, process)
    return _window(arguments, loaded, process)


def handle(operation: tolerant_cli.Parsed, process: Process, shared: list[dict]) -> cli_run.Handled:
    """Run one operation; return its document, with the notes of the call and of the operation."""
    notes = [*shared, *operation.notes]
    document = _handle(operation, process, notes)
    return {**document, **({"notes": notes} if notes else {})}, []


def main(argv: list[str] | None = None, stdout: TextIO | None = None, stderr: TextIO | None = None,
         process: Process | None = None) -> int:
    """Run the command line; every failure is an error record on standard output, and the status is its exit code."""
    return cli_run.main(CLI, handle, argv, stdout, stderr, process or Process())
