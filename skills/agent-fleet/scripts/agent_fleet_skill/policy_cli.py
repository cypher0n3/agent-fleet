"""The command line of `fleet_monitor_policy.py`: `set`, `show`, and `watch add|remove|show`.

Satisfies R-FLEET-020 (the policy changes only through this validating writer) and the policy tool of
docs/specs/agent-fleet.md#fleet-monitor-daemon: `set` takes KEY VALUE pairs (or one KEY with `--file`) and writes all or
nothing; `watch` is the one writer of the hang watch list (docs/specs/file-formats-agent-fleet.md#hang-watch-file).
Both write under the file's lock with a backup of the old file, keeping the last `backups.keep` of them.
The `--fleet` switch comes from `FLEET_MONITOR_FLEET` or the work root's `fleet` key when it is missing.
"""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path
from typing import TextIO

from agent_fleet_lib import envelope, fleet_config, records, tolerant_cli
from agent_fleet_lib.errors import FleetError, UsageError
from agent_fleet_lib.input_repair import CommandSpec, Field, fold
from agent_fleet_lib.records import result_record
from agent_fleet_lib.tolerant_cli import Command

from . import (backups, cli_run, event_writer, hang_watch_file, policy_check, policy_edit, policy_schema, prompt_texts,
               state_paths)
from .cli_run import Handled, Process

KIND = policy_schema.KIND
SCHEMA = policy_schema.SCHEMA
WATCH_ACTIONS = ("add", "remove", "show")
SYNONYMS = {"fleet_name": "fleet", "from_file": "file", "reasoning_effort": "effort", "budget_pool": "pool"}


def _command(name: str, strings: str, positionals: str, summary: str, lists: str = "",
             dry_run: bool = False) -> Command:
    names = dict.fromkeys((*strings.split(), *lists.split(), "config", "fleet", *(["dry_run"] if dry_run else [])))
    fields = tuple(Field(item) for item in names)
    return Command(CommandSpec(name, fields, {key: value for key, value in SYNONYMS.items() if value in names},
                               changes=name != "show"),
                   frozenset({"dry_run"} if dry_run else ()), frozenset(lists.split()), tuple(positionals.split()),
                   summary=summary)


CLI = tolerant_cli.Cli((
    _command("set", "file", "items", "Set KEY VALUE pairs of the policy, all or nothing", "items", True),
    _command("show", "key", "key", "Show the policy, or one dotted key of it"),
    _command("watch", "action captain target", "action captain target", "Add, remove, or show hang watch entries"),
    _command("get", "key", "key", "Print one dotted key of the policy"),
    _command("unset", "", "items", "Remove dotted keys of the policy, all or nothing", "items", True),
    _command("prompt", "key", "key", "List the effective wake prompt texts and where each comes from"),
    _command("check", "", "", "Compare the policy's captain names with the agents map"),
    _command("notional-gate", "seat tui model effort pool", "seat", "Ask whether a notional seat may open")))


def _policy_file(environ: dict, fleet: str) -> Path:
    return fleet_config.config_folder(environ) / "fleets" / fleet / "policy.yaml"


def _keep(process: Process, fleet: str, notes: list[dict]) -> int:
    return event_writer.limits_from_policy(process.environ, fleet, notes).keep


def _guard(process: Process, keys: Iterable[str]) -> None:
    if process.in_pane():
        for key in keys:
            policy_schema.refuse_operator_only(key)


def _set(given: dict, process: Process, fleet: str, notes: list[dict]) -> dict:
    file = _policy_file(process.environ, fleet)
    if given.get("file") is not None:
        if len(given.get("items") or []) != 1:
            raise UsageError("set --file takes exactly one KEY", subject="file")
        values = {policy_schema.canonical(given["items"][0], notes):
                  Path(str(given["file"])).read_text(encoding="utf-8")}
    else:
        pairs = policy_edit.pairs(list(given.get("items") or []))
        values = {policy_schema.canonical(key, notes): policy_edit.value_of(text) for key, text in pairs}
    _guard(process, values)
    changes: list[dict] = []
    moment = process.clock()

    def edit(body: dict) -> None:
        changes.extend(policy_edit.set_key(body, key, value) for key, value in values.items())

    if given.get("dry_run"):
        edit(envelope.load(file, SCHEMA, notes))
    else:
        keep = _keep(process, fleet, notes)

        def save(body: dict) -> None:
            edit(body)
            backups.make(file, "set", moment, keep)

        envelope.update(file, SCHEMA, save, None, notes)
    return {"result": result_record("unchanged" if given.get("dry_run") else "updated", "policy", fleet, str(file),
                                    changes)}


def _unset(given: dict, process: Process, fleet: str, notes: list[dict]) -> dict:
    keys = [policy_schema.canonical(key, notes) for key in given.get("items") or []]
    if not keys:
        raise UsageError("unset needs one or more dotted KEYs", subject="items")
    _guard(process, keys)
    file = _policy_file(process.environ, fleet)
    changes: list[dict] = []
    moment = process.clock()

    def edit(body: dict) -> None:
        for key in keys:
            policy_edit.refuse_grant(key)
            policy_schema.require_known(key)
            found = policy_edit.unset_key(body, key)
            if found:
                changes.append(found)
            else:
                notes.append(records.note("ignored", switch=key, file=str(file)))

    if given.get("dry_run"):
        edit(envelope.load(file, SCHEMA, notes))
    else:
        keep = _keep(process, fleet, notes)

        def save(body: dict) -> None:
            edit(body)
            if changes:
                backups.make(file, "unset", moment, keep)

        envelope.update(file, SCHEMA, save, None, notes)
    done = bool(changes) and not given.get("dry_run")
    return {"result": result_record("updated" if done else "unchanged", "policy", fleet, str(file), changes)}


def _prompt(given: dict, process: Process, fleet: str, notes: list[dict]) -> dict:
    held = envelope.load(_policy_file(process.environ, fleet), SCHEMA, notes).get("prompt") or {}
    keys = policy_schema.prompt_keys()
    wanted = [given["key"].removeprefix("prompt.")] if given.get("key") else list(keys)
    if wanted[0] not in keys:
        raise FleetError("invalid_input", f"{given['key']}: not a prompt key", subject=given["key"],
                         valid=[f"prompt.{name}" for name in keys])
    return {"prompts": [{"key": f"prompt.{name}", "text": held.get(name) or prompt_texts.built_in(name),
                         "source": "override" if held.get(name) else "default"} for name in wanted]}


def _get(given: dict, process: Process, fleet: str, notes: list[dict]) -> dict:
    if given.get("key") is None:
        raise UsageError("get needs the dotted KEY", subject="key")
    return _show(given, process, fleet, notes)


def _show(given: dict, process: Process, fleet: str, notes: list[dict]) -> dict:
    body = envelope.load(_policy_file(process.environ, fleet), SCHEMA, notes)
    key = given.get("key")
    return {"key": key, "value": policy_edit.get_key(body, str(key))} if key else {"policy": body}


def _watch(given: dict, process: Process, fleet: str, notes: list[dict]) -> dict:
    action = fold(str(given.get("action") or ""))
    if action not in WATCH_ACTIONS:
        raise UsageError(f"watch ACTION is one of {', '.join(WATCH_ACTIONS)}", subject="action")
    file = hang_watch_file.path(process.environ, fleet)
    if action == "show":
        captains = hang_watch_file.load(file)
        captain = given.get("captain")
        return {"captains": {key: items for key, items in captains.items()
                             if captain is None or key.lower() == str(captain).lower()}}
    if given.get("captain") is None or given.get("target") is None:
        raise UsageError(f"watch {action} needs the CAPTAIN and the NAME or pane:ID", subject="captain")
    changed = hang_watch_file.edit(file, action, str(given["captain"]), str(given["target"]), process.clock(),
                                   _keep(process, fleet, notes))
    return {"result": result_record("updated" if changed else "unchanged", "hang_watch", str(given["captain"]),
                                    str(file), [{"field": action, "old": None, "new": str(given["target"])}]
                                    if changed else [])}


def _check(given: dict, process: Process, fleet: str, notes: list[dict]) -> dict:
    policy = envelope.load(_policy_file(process.environ, fleet), SCHEMA, notes)
    config = fleet_config.load(given.get("config"), process.environ, process.cwd, fleet)
    document = policy_check.check(config, process.environ, policy)
    return {**document, "exit": "general_error"} if document["problems"] else document


def _gate(given: dict, process: Process, fleet: str, _notes: list[dict]) -> dict:
    seat = {key: given.get(key) for key in ("seat", "tui", "model", "effort", "pool")}
    for key, value in seat.items():
        if value is not None and (not str(value).isprintable() or len(str(value).split()) != 1):
            raise UsageError(f"{key} must be one word of printable characters", subject=key)
    if seat["seat"] is None:
        raise UsageError("notional-gate needs the SEAT name", subject="seat")
    answer = process.tools.notional_gate(process.environ, fleet, seat)
    return answer if answer.get("allowed") else {**answer, "exit": "budget_refused"}


def handle(operation: tolerant_cli.Parsed, process: Process, extra: list[dict]) -> Handled:
    """Run one operation and return its document."""
    given = operation.arguments
    notes = [*extra, *operation.notes]
    fleet = state_paths.resolve_fleet(given.get("fleet"), process.environ, process.cwd, given.get("config"), notes)
    handler = {"set": _set, "show": _show, "watch": _watch, "check": _check, "get": _get, "unset": _unset,
               "prompt": _prompt, "notional-gate": _gate}[operation.command]
    document = handler(given, process, fleet, notes)
    return {**document, **({"notes": notes} if notes else {})}, []


def main(argv: list[str] | None = None, stdout: TextIO | None = None, stderr: TextIO | None = None,
         process: Process | None = None) -> int:
    """Run the command line and return the exit status."""
    return cli_run.main(CLI, handle, argv, stdout, stderr, process)
