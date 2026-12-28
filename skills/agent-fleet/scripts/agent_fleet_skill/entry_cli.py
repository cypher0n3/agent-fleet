"""The command line of `fleet_agents.py entry`: list, show, add, set, unset, remove, and validate the `agents` map.

Satisfies R-FLEET-020 and R-FLEET-138 (the one validating writer: the entry is changed in the selected file under
its lock, comments kept, and the whole map checked first), R-FLEET-126 (the entry fields), R-FLEET-127 (`validate`
runs the schema and the checks and names the key and rule of each error), R-PEER-008 and R-PEER-009 (a new agent's
home and inbox are created, with a `created` note each), BR-02 (a changing command refuses an unknown switch), and
the `--arg` rules of docs/specs/fleet-config.md#agents-map (`args` is set only with the repeatable `--arg`).

The command is `entry ACTION [NAME] [KEY] [VALUE]`; `ACTION` is folded to the command's own list.
"""

from __future__ import annotations

from pathlib import Path

from agent_fleet_lib import caller, envelope, fleet_config, identity, tolerant_cli
from agent_fleet_lib.errors import FleetError, UsageError, remedy
from agent_fleet_lib.fleet_config import FleetConfig
from agent_fleet_lib.input_repair import CommandSpec, Field, fold
from agent_fleet_lib.records import result_record
from agent_fleet_lib.tolerant_cli import Command

from . import entries, event_writer, inbox, roles
from .cli_run import Handled, Process

LIST_CAP = 20
ACTIONS = ("list", "show", "add", "set", "unset", "remove", "validate")
CHANGING = ("add", "set", "unset", "remove")
LISTS = ("backend", "arg", "specializations")
STRINGS = ("action", "name", "key", "value", "purpose", "tui", "model", "effort", "captain", "lane", "lifetime",
           "role", "seat_dir", "config", "fleet")
SYNONYMS = {"lead": "captain", "kind": "tui", "why": "purpose", "specialisations": "specializations"}
SUMMARY = "List, show, add, set, unset, remove, and validate the entries of the agents map"
COMMAND = Command(CommandSpec("entry", tuple(Field(item) for item in (*STRINGS, *LISTS, "dry_run", "all")), SYNONYMS,
                              changes=True),
                  frozenset({"dry_run", "all"}), frozenset(LISTS), ("action", "name", "key", "value"), summary=SUMMARY)


def _fields(arguments: dict, action: str, key: str | None, value: object) -> dict:
    """Return the entry fields a command carries: its switches, or the one `KEY VALUE` of `set`."""
    found: dict = {item: arguments[item] for item in entries.SETTABLE
                   if arguments.get(item) is not None and item != "args"}
    if arguments.get("arg"):
        found["args"] = list(arguments["arg"])
    if arguments.get("backend") is not None and len(arguments["backend"]) == 1:
        found["backend"] = arguments["backend"][0]
    if arguments.get("specializations") is not None and len(arguments["specializations"]) == 1:
        found["specializations"] = arguments["specializations"][0]
    if key == "args" and action == "set":
        if value is not None:
            raise UsageError("args is set with the repeatable --arg, not a positional value: "
                             "entry set NAME args --arg VALUE", subject="args")
        if not found.get("args"):
            raise UsageError("entry set NAME args needs --arg; remove the list with entry unset NAME args",
                             subject="args")
    elif key is not None and arguments.get("arg"):
        raise UsageError("--arg is only for the args key", subject="arg")
    elif key is not None and value is not None:
        found[key] = value
    return found


def _schema(path: Path):
    """Return the schema of the selected file: the multi-fleet file or the single-fleet one."""
    return fleet_config.FLEETS_SCHEMA if path.name == "fleets.yaml" else fleet_config.FLEET_SCHEMA


def _write(config: FleetConfig, action: str, name: str, fields: dict, key: str | None, dry_run: bool) -> list[dict]:
    """Change the selected file with `entries.apply`; a dry run checks the change and writes nothing."""
    path = config.path
    if path is None:
        raise FleetError("config_missing", "no fleet configuration file is selected; create one in the agent root",
                         subject="config", remedies=[remedy("create fleet-config.yaml in the agent root")])
    schema = _schema(path)
    changes: list[dict] = []

    def edit(document: dict) -> None:
        body = document["fleets"][config.fleet] if path.name == "fleets.yaml" else document
        changes.extend(entries.apply(config, body, action, name, fields, key))

    if dry_run:
        edit(envelope.load(path, schema))
    else:
        envelope.update(path, schema, edit)
    return changes


def _record_changes(config: FleetConfig, process: Process, name: str, changes: list[dict], notes: list[dict]) -> None:
    """Append one `agent_entry_change` event for each changed field (`agent`, `key`, `old`, `new`)."""
    try:
        actor = identity.format_address(caller.agent_name(config, process.cwd).lower(), config.fleet)
    except FleetError:
        actor = None
    for change in changes:
        event_writer.record(process.environ, config.fleet, process.clock(),
                            ("agent_entry_change", identity.format_address(name.lower(), config.fleet), actor),
                            {"agent": name.lower(), "key": change["field"], "old": change["old"],
                             "new": change["new"]}, notes=notes)


def _show(config: FleetConfig, key: str) -> dict:
    return {"name": key, **config.agents[key], "role": roles.role_of(config, key)}


def _listing(config: FleetConfig, name: str | None, show_all: bool) -> dict:
    if name is None:
        found = list(config.agents)
        shown = [_show(config, key) for key in (found if show_all else found[:LIST_CAP])]
        document: dict = {"items": shown, "summary": {"text": f"{len(found)} agents", "counts": {"agents": len(found)}}}
        if len(shown) < len(found):
            document["left_out"] = len(found) - len(shown)
            document["remedies"] = [remedy("list every entry", ["fleet_agents.py", "entry", "list", "--all"])]
        return document
    key = config.entry_key(name)
    if key is None:
        raise FleetError("agent_not_found", f"{name!r} is not in the agents map", subject=name,
                         candidates=sorted(config.agents)[:8])
    return {"entry": _show(config, key)}


def _validate(config: FleetConfig, notes: list[dict]) -> dict:
    found = entries.problems(config)
    for key in config.agents:
        inbox.ensure(config, key, True, notes)
    document: dict = {"problems": found, "summary": {"text": f"{len(found)} problems",
                                                     "counts": {"problems": len(found)}}}
    return {**document, "exit": "general_error"} if found else document


def _load(given: dict, process: Process) -> FleetConfig:
    return fleet_config.load(given.get("config"), process.environ, process.cwd, given.get("fleet"))


def handle(operation: tolerant_cli.Parsed, process: Process, extra: list[dict]) -> Handled:
    """Run one `entry` operation and return its document; a validation with problems exits 1 with no error record."""
    given = operation.arguments
    action = fold(str(given.get("action") or ""))
    if action not in ACTIONS:
        raise UsageError(f"entry ACTION is one of {', '.join(ACTIONS)}", subject="action")
    config = _load(given, process)
    notes = [*extra, *operation.notes]
    name, key, dry = given.get("name"), given.get("key"), bool(given.get("dry_run"))
    if action in ("list", "show"):
        document = _listing(config, name, bool(given.get("all")))
    elif action == "validate":
        document = _validate(config, notes)
    else:
        if name is None:
            raise UsageError(f"entry {action} needs the agent NAME", subject="name")
        fields = _fields(given, action, key, given.get("value"))
        if action in ("set", "unset") and key not in entries.SETTABLE:
            raise UsageError(f"entry {action} NAME KEY: KEY is one of {', '.join(entries.SETTABLE)}", subject="key")
        changes = _write(config, action, str(name), fields, str(key) if key else None, dry)
        if not dry:
            _record_changes(config, process, str(name), changes, notes)
        path = str(config.path)
        document = {"result": result_record("unchanged" if dry else {"add": "created", "remove": "removed"}.get(
            action, "updated"), "entry", name, path, changes)}
        if action == "add" and not dry:
            inbox.ensure(_load(given, process), str(name), False, notes)
    return {**document, **({"notes": notes} if notes else {})}, []
