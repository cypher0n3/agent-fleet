"""The command line of `kickoff.py`: the live state an agent reads at the start of a task and after a compaction.

Satisfies R-FLEET-015 (one YAML document, one key per section: the agent's identity, live liveness from herdr, the
agent's and its lane's board items, unread inbox briefs, standing rules, per-repository git state, and for a captain
the wake discipline), R-FLEET-027 (the captain's raw-herdr audit), R-FLEET-069 and R-PEER-004 (the agent is the one
whose folder holds the working directory, with no option naming another), R-KEEP-008 (the sections of
docs/specs/output-contracts.md#kickoff-document), R-ROLE-028 (a captain sees its `relays` and `routine_work`),
R-META-008 (the instruction files), R-OUT-005 (the `summary` field), and docs/specs/cli-tolerance.md#kickoff-py
(`--fleet-name` for `--fleet`, `--fleet-config` for `--config`, `--fleet` and `--config` defaulted from the
environment with a `defaulted` note; the lists pass through `capped`).

A section that fails is an entry of the top-level `errors` list (`section`, `code`, `message`), the other sections
are still printed, and the exit status is 1. The only repair kickoff makes is the shared creation of a known agent's
missing inbox.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import TextIO

from agent_fleet_lib import caller, fleet_config, records, time_forms, tolerant_cli
from agent_fleet_lib.errors import FleetError
from agent_fleet_lib.fleet_config import FleetConfig
from agent_fleet_lib.input_repair import CommandSpec, Field
from agent_fleet_lib.tolerant_cli import Command

from . import board, cli_run, inbox, kickoff_audit, kickoff_instructions, kickoff_policy, kickoff_repos
from . import kickoff_rules, roles
from .cli_run import Handled, Process

LIST_CAP = 20
FIELDS = ("config", "fleet", "captain_name")
SYNONYMS = {"fleet_name": "fleet", "fleet_config": "config", "captain": "captain_name"}
COMMAND = Command(CommandSpec("", tuple(Field(name) for name in FIELDS), SYNONYMS),
                  summary="Print the live state of the calling agent: identity, liveness, tasks, inbox, rules, repos")
CLI = tolerant_cli.Cli((COMMAND,))
DECISION_LOG = "decisions.yaml"


def _load_config(given: dict, process: Process, notes: list[dict]) -> FleetConfig:
    config = fleet_config.load(given.get("config"), process.environ, process.cwd, given.get("fleet"), notes)
    environment = process.environ.get(fleet_config.CONFIG_VARIABLE, "").strip()
    if given.get("config") is None and environment:
        notes.append(records.note("defaulted", switch="config", new=environment))
    if given.get("fleet") is None and config.fleet is not None:
        notes.append(records.note("defaulted", switch="fleet", new=config.fleet))
    return config


def _item(task: dict) -> dict:
    """Return the fields of a board task that kickoff shows."""
    shown = {"id": task["id"], "title": str(task.get("title", "")), "status": task["status"],
             "priority": str(task.get("priority", "medium"))}
    if board.repos_of(task):
        shown["repos"] = board.repos_of(task)
    if task.get("lands_together") is True:
        shown["lands_together"] = True
    if task.get("blocked_reason"):
        shown["blocked_reason"] = str(task["blocked_reason"])
    return shown


@dataclass
class State:
    """What every section reads: the configuration, the caller, the policy, the board, and what has gone wrong."""

    config: FleetConfig
    process: Process
    me: caller.Caller
    policy: kickoff_policy.Policy
    notes: list[dict]
    errors: list[dict] = field(default_factory=list)
    tasks: list[dict] = field(default_factory=list)

    @property
    def key(self) -> str:
        """The caller's key in the agents map, as the map spells it."""
        return self.config.entry_key(self.me.name) or self.me.name

    @property
    def standalone(self) -> bool:
        """Whether the caller is a captain with no seats."""
        return roles.standalone_captain(self.config) == self.key

    @property
    def is_captain(self) -> bool:
        """Whether the caller is the captain of this work root; names are compared without regard to case."""
        return self.me.name == self.policy.captain.lower()

    @property
    def board(self) -> Path:
        """The board in force: the policy's `work.todos`, else the default under the agent root."""
        return self.policy.board or board.default_path(self.config)

    @property
    def lane(self) -> str | None:
        """The caller's lane, if it is a peer."""
        return self.config.agents[self.key].get("lane")

    def run(self, name: str, call: Callable[[list[FleetError]], dict], fallback: dict) -> dict:
        """Return what `call` returns, or `fallback` when it raises; each problem it found is an entry of `errors`."""
        found: list[FleetError] = []
        try:
            result = call(found)
        except FleetError as error:
            found.append(error)
            result = fallback
        self.errors.extend({"section": name, "code": error.code, "message": error.message} for error in found)
        return result


def _todos(state: State, _problems: list[FleetError]) -> dict:
    """Load the board into the state and return the caller's and its lane's open items, capped."""
    if not (state.standalone and not state.board.exists()):
        state.tasks.extend(board.load(state.board))
    names = {state.me.name, *([str(state.lane).lower()] if state.lane else [])}
    items = [_item(task) for task in board.mine(state.tasks, names)]
    return {"board": str(state.board), "open": len(items), **records.capped(items, LIST_CAP, ["todos.py", "list"])}


def _liveness(state: State, problems: list[FleetError]) -> dict:
    if state.process.environ.get("HERDR_ENV") != "1":
        return {"status": "skipped", "reason": "not_in_herdr", "agents": []}
    try:
        rows = state.process.herdr().agents()
    except FleetError as error:
        problems.append(error)
        return {"status": "error", "reason": error.code, "agents": []}
    agents = [{"name": str(row.get("name") or ""), "tui": str(row.get("agent") or ""),
               "pane_id": str(row.get("pane_id") or ""), "status": str(row.get("agent_status") or "unknown"),
               "caller": str(row.get("name") or "").lower() == state.me.name} for row in rows]
    return {"status": "ok", "reason": "listed", "agents": agents}


def _inbox(state: State, _problems: list[FleetError]) -> dict:
    paths = inbox.ensure(state.config, state.key, False, state.notes)
    unread = [item.fields() for item in inbox.items(paths)]
    return {"path": str(paths.inbox), "unread": len(unread),
            **records.capped(unread, LIST_CAP, ["agent_mail.py", "drain"])}


def _relays(state: State, _problems: list[FleetError]) -> dict:
    return {"relays": roles.relays(state.config), "routine_work": roles.routine_work(state.config)}


def _evergreen(state: State, problems: list[FleetError]) -> dict:
    return {"pool": {"board": str(state.board), "tag": board.POOL_TAG, "open_unassigned": len(board.pool(state.tasks)),
                     "min_units": state.policy.min_units},
            "wake_discipline": kickoff_rules.captain_discipline(),
            "audit": kickoff_audit.run(state.config, state.process.environ, problems)}


def _identity(state: State, todos: dict) -> dict:
    """Return the `kickoff` section: who the caller is, where, when, and the instruction files in reading order."""
    config, me = state.config, state.me
    section = {"agent": me.name, "address": me.address, "fleet": me.fleet,
               "role": str(roles.role_of(config, state.key)), "type": me.type,
               "home": str(config.resolve_path(config.agents_file, state.key).parent),
               "work_root": str(config.work_root), "at": time_forms.format_instant(state.process.clock()),
               "captain": state.is_captain}
    for name, value in (("tui", me.tui), ("lane", state.lane), ("config", str(config.path) if config.path else None)):
        if value:
            section[name] = value
    touched = {name for item in todos["items"] for name in item.get("repos", [])}
    files = state.run("kickoff", lambda _p: {"files": kickoff_instructions.listing(
        config, state.key, state.process.environ, touched)}, {"files": []})["files"]
    return {**section, "instructions": files}


def _decision_log(config: FleetConfig) -> dict | None:
    path = config.work_root / config.root / "_data" / DECISION_LOG
    if path.exists():
        return None
    script = caller.SKILLS_ROOT / "decision-log" / "scripts" / "decision_log.py"
    return {"missing": str(path), "fix": {"run_in": str(config.work_root), "command": ["python3", str(script), "init"]}}


def _done(items: list[dict]) -> dict:
    if items:
        return {"next": "work the highest-priority open item of todos", "task": items[0]["id"]}
    return {"next": "no open item is assigned to you; read your inbox, then ask your captain"}


def _summary(document: dict, errors: list[dict]) -> dict:
    todos, unread = document["todos"], document["inbox"]["unread"]
    hidden = sum(part["truncated"]["total"] - part["truncated"]["shown"]
                 for part in (todos, document["inbox"]) if "truncated" in part)
    text = f"{todos['open']} open tasks, {unread} unread, {len(errors)} errors"
    return {"text": text, "open_tasks": todos["open"], "unread": unread, "errors": len(errors), "hidden": hidden}


def _start(given: dict, process: Process, extra: list[dict]) -> State:
    """Load the configuration, identify the caller, and read the policy."""
    notes = list(extra)
    config = _load_config(given, process, notes)
    me = caller.identify(config, process.cwd, notes=notes)
    key = config.entry_key(me.name) or me.name
    problems: list[FleetError] = []
    policy = kickoff_policy.read(config, process.environ, given.get("captain_name"), problems,
                                 roles.standalone_captain(config) == key)
    state = State(config, process, me, policy, notes)
    state.errors.extend({"section": "policy", "code": error.code, "message": error.message} for error in problems)
    return state


def handle(operation: tolerant_cli.Parsed, process: Process, extra: list[dict]) -> Handled:
    """Build the kickoff document; a failed section makes the exit status 1 and the document is still printed."""
    state = _start(operation.arguments, process, [*extra, *operation.notes])
    todos = state.run("todos", lambda problems: _todos(state, problems),
                      {"board": str(state.board), "open": 0, "items": []})
    document: dict = {
        "kickoff": _identity(state, todos),
        "liveness": state.run("liveness", lambda problems: _liveness(state, problems),
                              {"status": "error", "reason": "section_failed", "agents": []}),
        "todos": todos,
        "inbox": state.run("inbox", lambda problems: _inbox(state, problems), {"path": "", "unread": 0, "items": []}),
        "rules": state.run("rules", lambda _p: kickoff_rules.standing(state.config), {}),
        "repos": state.run("repos", lambda problems: kickoff_repos.section(state.config, state.tasks, problems),
                           {"layout": "declared", "items": []})}
    if state.is_captain:
        document["relays"] = state.run("relays", lambda problems: _relays(state, problems),
                                       {"relays": [], "routine_work": []})
        if not state.standalone:
            document["evergreen"] = state.run("evergreen", lambda problems: _evergreen(state, problems),
                                              {"pool": {}, "wake_discipline": [], "audit": {}})
    missing = _decision_log(state.config)
    if missing is not None:
        document["decision_log"] = missing
    document["done"] = _done(todos["items"])
    if state.errors:
        document["errors"] = state.errors
        document["exit"] = "general_error"
    if state.notes:
        document["notes"] = state.notes
    document["summary"] = _summary(document, state.errors)
    document["Summary"] = document["summary"]["text"]
    return document, []


def main(argv: list[str] | None = None, stdout: TextIO | None = None, stderr: TextIO | None = None,
         process: Process | None = None) -> int:
    """Run the command line and return the exit status."""
    return cli_run.main(CLI, handle, argv, stdout, stderr, process)
