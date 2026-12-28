"""The command line of `fleet_backends.py`: the one tool for the host-wide backend registry.

Satisfies R-FLEET-142 (`list`, `show`, `add`, `set`, `unset`, `limit`, `remove`, `validate`; each change is checked as a
whole, written atomically under the lock, keeps comments, and logs an event with old and new values and no endpoint),
R-FLEET-143 (anyone reads; only the admiral, a configured quartermaster, or the operator changes, by `HERDR_PANE_ID`),
R-FLEET-144 (`usage`, read-only), R-FLEET-145 (what cannot be read is `unknown`), R-FLEET-176 (a ruling is carried to
the event log), R-OUT-001 (one YAML document), R-STATE-036 (a `validate` that finds problems exits 1 with no error
record), and docs/specs/cli-tolerance.md (the tool adds no synonym, letter argument, or derived default beyond the
tolerant command line's own).

Every outside thing a command needs comes in through `Process`: the environment, the clock, the live herdr listing, the
load fetch, the ready-task count, and the event writer.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import TextIO

from agent_fleet_lib import envelope, fleet_config, records, time_forms, tolerant_cli
from agent_fleet_lib.errors import FleetError, UsageError
from agent_fleet_lib.fleet_config import FleetConfig
from agent_fleet_lib.input_repair import CommandSpec, Field
from agent_fleet_lib.tolerant_cli import Cli, Command

from . import (backend_board, backend_edit, backend_live, backend_load, backend_registry, backend_roster,
               backend_targets, backend_usage, budget_cli, budget_records, cli_run, event_audit)
from .backend_edit import Change, Stamp
from .backend_seats import Seat

Audit = Callable[[str, dict], None]
CHANGING = ("add", "set", "unset", "limit", "remove")
COMMON = ("fleet", "registry", "config")
TABLE = {
    "list": ("List the backends, optionally of one type", "type", "", "", ""),
    "show": ("Show one backend", "name", "", "", "name"),
    "add": ("Add a backend: NAME --type TYPE --lanes N",
            "name type lanes ruling status notes endpoint", "", "model tui", "name"),
    "set": ("Change one setting of a backend: NAME KEY [VALUE]",
            "name key value ruling type path metric reserved_for away_until", "", "model tui", "name key value"),
    "unset": ("Clear `notes` or `load` of a backend", "name key", "", "", "name key"),
    "limit": ("Set, remove, or move a fleet's limit on a backend: NAME FLEET N --ruling LOG:N",
              "name holder lanes ruling move source target", "remove", "", "name holder lanes"),
    "remove": ("Remove a backend that no agent entry names", "name ruling", "", "", "name"),
    "validate": ("Check the registry and the agent entries against it", "", "", "", ""),
    "usage": ("Print the cross-fleet capacity view", "", "", "", ""),
}
REQUIRED = {"show": ("name",), "add": ("name", "type", "lanes"), "set": ("name", "key"), "unset": ("name", "key"),
            "limit": ("name",), "remove": ("name",)}
ALLOWED = {("list", "type"): backend_registry.TYPES, ("add", "type"): backend_registry.TYPES,
           ("add", "status"): backend_registry.STATUSES, ("set", "type"): backend_registry.LOAD_TYPES}
SYNONYMS = {"limit": {"from": "source", "to": "target"}}


def _command(name: str) -> Command:
    summary, strings, flags, lists, positionals = TABLE[name]
    flag_names = flags.split()
    names = dict.fromkeys((*strings.split(), *flag_names, *lists.split(), *COMMON))
    fields = tuple(Field(item, allowed=ALLOWED.get((name, item)), required=item in REQUIRED.get(name, ()))
                   for item in names)
    spec = CommandSpec(name, fields, SYNONYMS.get(name, {}), changes=name in CHANGING)
    return Command(spec, frozenset(flag_names), frozenset(lists.split()), tuple(positionals.split()), summary=summary)


CLI = Cli(tuple(_command(name) for name in TABLE))


@dataclass
class Seams:
    """What a run reads from outside the registry: herdr, the load pages, the boards, and the event log."""

    live: Callable[[], list[Seat] | None] | None = None
    fetch: backend_load.Fetch = backend_load.urllib_fetch
    ready: Callable[[str, FleetConfig | None], int | str] | None = None
    audit: Callable[[str, str | None], Audit] | None = None


@dataclass
class Process(cli_run.Process):
    """The shared process of a tool run, and the outside seams of the backend registry."""

    seams: Seams = field(default_factory=Seams)


def _live(process: Process) -> list[Seat] | None:
    return process.seams.live() if process.seams.live else backend_live.seats(process.environ)


def _current(process: Process, arguments: dict) -> FleetConfig | None:
    try:
        return fleet_config.load(arguments.get("config"), process.environ, process.cwd, arguments.get("fleet"))
    except FleetError:
        return None


def _audit(process: Process, fleet: str, actor: str | None) -> Audit:
    if process.seams.audit:
        return process.seams.audit(fleet, actor)
    return event_audit.writer(process.environ, fleet, process.clock, actor)


def _read_registry(target: backend_targets.Target) -> backend_registry.Registry:
    return backend_registry.Registry.read(target.path)


def _tag(entry: dict, target: backend_targets.Target, tagged: bool) -> dict:
    return {**entry, "registry": str(target.path)} if tagged else dict(entry)


def _warnings(resolved: backend_targets.Resolved, extra: list[dict] | None = None) -> dict:
    found = [*resolved.warnings, *(extra or [])]
    return {"warnings": found} if found else {}


def _list(operation: tolerant_cli.Parsed, process: Process) -> dict:
    arguments = operation.arguments
    resolved = backend_targets.resolve(process.environ, arguments.get("registry"), arguments.get("fleet"), False)
    items = [_tag(entry, target, resolved.tagged) for target in resolved.targets
             for entry in _read_registry(target).entries if arguments.get("type") in (None, entry["type"])]
    return {"items": items, "summary": {"text": f"{len(items)} backends", "counts": {"backends": len(items)}},
            **_warnings(resolved)}


def _show(operation: tolerant_cli.Parsed, process: Process) -> dict:
    arguments = operation.arguments
    resolved = backend_targets.resolve(process.environ, arguments.get("registry"), arguments.get("fleet"), False)
    name = str(arguments["name"])
    known: list[str] = []
    for target in resolved.targets:
        registry = _read_registry(target)
        known += registry.names()
        found = registry.get(name)
        if found is not None:
            return {"entry": _tag(found, target, resolved.tagged), **_warnings(resolved)}
    raise FleetError("record_not_found", f"there is no backend {name!r}", subject=name, candidates=known)


def _usage(operation: tolerant_cli.Parsed, process: Process) -> dict:
    arguments = operation.arguments
    resolved = backend_targets.resolve(process.environ, arguments.get("registry"), arguments.get("fleet"), False)
    current = _current(process, arguments)
    host, only = resolved.host, arguments.get("fleet")
    fleets, fleet_warnings = backend_roster.views(process.environ, host, host.names(), current)
    live = _live(process)
    count = process.seams.ready or _ready(process)
    ready = {item.name: count(item.name, current) for item in fleets if only in (None, item.name)}
    documents, backends = [], []
    for target in resolved.targets:
        registry = _read_registry(target)
        snapshot = backend_roster.snapshot(process.environ, registry, fleets, live, process.clock(), write=False)
        group = [name for name in (target.fleets or tuple(host.names())) if only in (None, name)]
        document = backend_usage.view(snapshot.with_warnings(fleet_warnings),
                                      _loads(process, registry, host.policies), ready, group)
        documents.append(document)
        backends += [_tag(item, target, resolved.tagged) for item in document["backends"]]
    return _joined(documents, backends, resolved.warnings)


def _joined(documents: list[dict], backends: list[dict], warnings: tuple[dict, ...]) -> dict:
    """Return one document for the capacity of every file read."""
    combined: dict = {"backends": backends}
    rows = [row for item in documents for row in item.get("unassigned", {}).get("fleets", [])]
    if rows:
        combined["unassigned"] = {"agents": sum(row["agents"] for row in rows),
                                  "working": sum(row["working"] for row in rows), "fleets": rows}
    if "unattributed" in documents[0]:
        combined["unattributed"] = documents[0]["unattributed"]
    found = [*warnings, *documents[0].get("warnings", [])]
    return {**combined, **({"warnings": found} if found else {})}


def _ready(process: Process) -> Callable[[str, FleetConfig | None], int | str]:
    return lambda fleet, current: backend_board.ready_tasks(process.environ, fleet, current)


def _loads(process: Process, registry: backend_registry.Registry, policies: dict) -> dict:
    timeout = max((item.timeout_seconds for item in policies.values()), default=3)
    return {entry["name"]: backend_load.read(entry, timeout, process.seams.fetch)
            for entry in registry.entries if entry["type"] == "local" and entry.get("load")}


def _validate(operation: tolerant_cli.Parsed, process: Process) -> dict:
    arguments = operation.arguments
    resolved = backend_targets.resolve(process.environ, arguments.get("registry"), arguments.get("fleet"), False)
    host = resolved.host
    found: list[dict] = [{"fleet": name, "problem": f"the policy fails validation: {host.errors[name]}"}
                         for name in sorted(host.errors)]
    if resolved.tagged:
        found.append({"problem": "the fleets resolve to differing registry files", "registries": [
            {"registry": str(target.path), "fleets": list(target.fleets)} for target in resolved.targets]})
    current = _current(process, arguments)
    agents = {name: backend_roster.agents_of(process.environ, name, current) for name in sorted(host.policies)}
    for target in resolved.targets:
        found += _file_problems(target, agents)
    document: dict = {"problems": found, "summary": {"text": f"{len(found)} problems",
                                                     "counts": {"problems": len(found)}}}
    return {**document, "exit": "general_error"} if found else document


def _file_problems(target: backend_targets.Target, agents: dict) -> list[dict]:
    try:
        body = backend_registry.load(target.path)
    except FleetError as error:
        return [{"registry": str(target.path), "problem": error.message}]
    wanted = {name: agents[name] for name in (target.fleets or tuple(agents))}
    return [{"registry": str(target.path), **item} for item in backend_edit.validate_names(body, wanted)]


def _caller(process: Process, resolved: backend_targets.Resolved, fleet: str | None) -> tuple[dict, str]:
    """Return the `set_by` record of the caller and the fleet whose event log takes the change."""
    log_fleet, holder = backend_targets.holder_fleet(resolved.host, fleet)
    roles = budget_records.Roles(log_fleet, holder, None)

    def live() -> dict[str, str] | None:
        seats = _live(process)
        return None if seats is None else {seat.name: seat.pane for seat in seats}

    try:
        return budget_records.authorize(process.environ, roles, live, False), log_fleet
    except FleetError as error:
        raise FleetError("registry_change_refused", "backend registry changes belong to the admiral or configured "
                         f"quartermaster ({holder or 'the operator'})", subject="caller") from error


def _values(arguments: dict) -> dict:
    return {"type": arguments.get("type"), "lanes": arguments.get("lanes"), "status": arguments.get("status"),
            "notes": arguments.get("notes"), "endpoint": arguments.get("endpoint"),
            "models": arguments.get("model"), "tuis": arguments.get("tui")}


def _set_value(arguments: dict) -> tuple[str, object]:
    key = str(arguments["key"])
    if key == "models":
        return key, _listed(arguments, "model")
    if key == "tuis":
        return key, _listed(arguments, "tui")
    if key == "load":
        if not (arguments.get("type") and arguments.get("path")):
            raise UsageError("set NAME load needs --type TYPE and --path PATH", subject="load")
        wanted = {"type": arguments["type"], "path": arguments["path"], "metric": arguments.get("metric")}
        return key, {name: value for name, value in wanted.items() if value}
    if arguments.get("value") is None:
        raise UsageError(f"set NAME {key} needs a VALUE", subject="value")
    return key, arguments["value"]


def _listed(arguments: dict, switch: str) -> list[str]:
    if not arguments.get(switch):
        raise UsageError(f"set NAME {arguments['key']} needs at least one --{switch}", subject=switch)
    return list(arguments[switch])


def _status_extras(arguments: dict, process: Process) -> dict:
    away = arguments.get("away_until")
    return {"reserved_for": arguments.get("reserved_for"),
            "away_until": None if away is None else time_forms.format_instant(
                budget_cli.when(str(away), process.clock(), "away-until"))}


def _changes(operation: tolerant_cli.Parsed, process: Process, body: dict, context: dict) -> list[Change]:
    """Apply the command to the body and return what it did."""
    arguments, stamp, operator = operation.arguments, context["stamp"], context["operator"]
    name = str(arguments["name"])
    ruling = backend_edit.ruling_of(arguments.get("ruling"), False)
    if operation.command == "add":
        backend_edit.ruling_of(ruling, not operator)
        values = {**_values(arguments), "lanes": backend_edit.count_of(arguments["lanes"], "lanes", 1)}
        return backend_edit.add(body, name, values, stamp, ruling)
    if operation.command == "set":
        key, value = _set_value(arguments)
        caller = {"operator": operator, "ruling": ruling, **_status_extras(arguments, process)}
        return backend_edit.set_value(body, name, key, value, stamp, caller)
    if operation.command == "unset":
        return backend_edit.unset(body, name, str(arguments["key"]))
    if operation.command == "remove":
        backend_edit.ruling_of(ruling, not operator)
        return backend_edit.remove(body, name, context["users"](name), ruling)
    return _limit(arguments, body, name, ruling)


def _limit(arguments: dict, body: dict, name: str, ruling: str | None) -> list[Change]:
    if arguments.get("remove"):
        return backend_edit.remove_limit(body, name, _needed(arguments, "holder", "limit NAME FLEET --remove"))
    if arguments.get("move") is not None:
        return backend_edit.move_limit(body, name, _needed(arguments, "source", "--from FLEET"),
                                       _needed(arguments, "target", "--to FLEET"),
                                       backend_edit.count_of(arguments["move"], "move", 1),
                                       _ruled(ruling))
    holder = _needed(arguments, "holder", "limit NAME FLEET N")
    return backend_edit.set_limit(body, name, holder, backend_edit.count_of(_needed(arguments, "lanes", "N"), "N"),
                                  _ruled(ruling))


def _needed(arguments: dict, key: str, label: str) -> str:
    if not arguments.get(key):
        raise UsageError(f"limit needs {label}", subject=key)
    return str(arguments[key])


def _ruled(ruling: str | None) -> str:
    if ruling is None:
        raise UsageError("limit needs --ruling LOG:N", subject="ruling")
    return ruling


def _change(operation: tolerant_cli.Parsed, process: Process) -> dict:
    arguments = operation.arguments
    resolved = backend_targets.resolve(process.environ, arguments.get("registry"), arguments.get("fleet"), True)
    set_by, log_fleet = _caller(process, resolved, arguments.get("fleet"))
    target = resolved.single()
    stamp = Stamp(set_by["address"], time_forms.format_instant(process.clock()))
    current = _current(process, arguments)
    context = {"stamp": stamp, "operator": set_by["role"] == "operator",
               "users": lambda name: backend_targets.users_of(process.environ, resolved.host, name, current)}
    done: list[Change] = []

    def apply(body: dict) -> None:
        done.extend(_changes(operation, process, body, context))
        backend_registry.check(body, target.path)

    create = (lambda: {"backends": []}) if operation.command == "add" else None
    target.path.parent.mkdir(parents=True, exist_ok=True)
    envelope.update(target.path, backend_registry.SCHEMA, apply, create)
    warnings = _log(process, resolved, log_fleet, set_by["address"], done)
    outcome = {"add": "created", "remove": "removed"}.get(operation.command, "updated")
    changes = [item for change in done for item in change.changes]
    return {"result": records.result_record(outcome if done else "unchanged", "backend", arguments["name"],
                                            str(target.path), changes), **_warnings(resolved, warnings)}


def _log(process: Process, resolved: backend_targets.Resolved, fleet: str, actor: str,
         done: list[Change]) -> list[dict]:
    """Append each change's event to the log of the fleet; with no fleet to log for, say so."""
    if fleet not in resolved.host.policies:
        return [{"code": "event_not_logged", "reason": "no configured fleet has an admiral or quartermaster; name "
                 "one with --fleet to have the change logged"}] if done else []
    audit = _audit(process, fleet, actor)
    for change in done:
        audit(change.event, change.data)
    return []


def handle(operation: tolerant_cli.Parsed, process: Process, shared: list[dict]) -> cli_run.Handled:
    """Run one command and return its document, with the notes of the call and of the operation."""
    notes = [*shared, *operation.notes]
    command = operation.command
    if command in CHANGING:
        document = _change(operation, process)
    else:
        document = {"list": _list, "show": _show, "usage": _usage, "validate": _validate}[command](operation, process)
    return {**document, **({"notes": notes} if notes else {})}, []


def main(argv: list[str] | None = None, stdout: TextIO | None = None, stderr: TextIO | None = None,
         process: Process | None = None) -> int:
    """Run the command line; the status is that of the error record, a `validate` with problems, or 0."""
    return cli_run.main(CLI, handle, argv, stdout, stderr, process or Process())
