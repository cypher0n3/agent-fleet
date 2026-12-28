"""The command line of `fleet_meta.py`: `inventory`, `hygiene`, `wt-add`, `evidence`, `landing`, `pin`, and `check`.

Satisfies R-META-001, R-META-003, R-META-004, R-META-005, R-META-006, R-META-007, R-META-009, and R-META-012
(docs/specs/meta-repos.md#meta-tool). Each subcommand takes `--config` and `--fleet`, reads the configuration through
the shared reader, and prints one YAML document. The exit status is the shared table's (docs/specs/output-contracts.md
#exit-codes): a finding or a failed landing is a document with `exit` set, and a refusal is an error record.
"""

from __future__ import annotations

import sys
from typing import TextIO

from agent_fleet_lib import fleet_config, time_forms, tolerant_cli
from agent_fleet_lib.errors import FleetError, UsageError
from agent_fleet_lib.fleet_config import FleetConfig
from agent_fleet_lib.input_repair import CommandSpec, Field
from agent_fleet_lib.tolerant_cli import Command

from . import board, cli_run, git_run, meta_board, meta_check, meta_evidence, meta_hygiene, meta_inventory, meta_pin
from . import meta_worktree
from .cli_run import Handled, Process

READ_ONLY = ("inventory", "hygiene", "landing")
SYNONYMS = {"fleet_name": "fleet", "fleet_config": "config", "sha": "commit", "task": "unit", "gate": "gate_command",
            "status": "exit_status", "url": "request", "pr": "request", "mr": "request"}


def _command(name: str, fields: str, summary: str, lists: str = "", flags: str = "", positionals: str = "",
             required: str = "") -> Command:
    names = dict.fromkeys((*fields.split(), *lists.split(), *flags.split(), "config", "fleet"))
    spec = CommandSpec(name, tuple(Field(item, required=item in required.split()) for item in names),
                       {key: value for key, value in SYNONYMS.items() if value in names},
                       changes=name not in READ_ONLY)
    return Command(spec, frozenset(flags.split()), frozenset(lists.split()), tuple(positionals.split()),
                   summary=summary)


CLI = tolerant_cli.Cli((
    _command("inventory", "", "List the children of the meta repository"),
    _command("hygiene", "", "Flag worktrees and branches the layout does not allow"),
    _command("wt-add", "child name branch", "Create a child worktree where the layout allows",
             positionals="child name branch", required="child name branch"),
    _command("evidence", "unit child commit gate_command exit_status request",
             "Record gate evidence on a unit's task", required="unit child commit"),
    _command("landing", "unit", "Report where a unit stands in its landing order", required="unit"),
    _command("pin", "unit", "Make the pin commit of a landed unit", lists="child", flags="dry_run", required="unit"),
    _command("check", "", "Report each missing need of the meta repository", lists="command",
             flags="dry_run text")))


def _load(given: dict, process: Process, notes: list[dict]) -> FleetConfig:
    config = fleet_config.load(given.get("config"), process.environ, process.cwd, given.get("fleet"), notes)
    meta_inventory.require_block(config)
    return config


def _inventory(config: FleetConfig, _given: dict, _process: Process, _notes: list[dict]) -> dict:
    return {"items": [item.record() for item in meta_inventory.children(config)]}


def _hygiene(config: FleetConfig, _given: dict, _process: Process, _notes: list[dict]) -> dict:
    root = meta_inventory.meta_root(config)
    if not (root / ".git").exists():
        raise FleetError("config_invalid", f"{root} is not a git repository", subject=str(root))
    found = meta_hygiene.scan(config)
    return {"items": found, **({"exit": "general_error"} if found else {})}


def _wt_add(config: FleetConfig, given: dict, _process: Process, _notes: list[dict]) -> dict:
    return {"result": meta_worktree.add(config, str(given["child"]), str(given["name"]), str(given["branch"]))}


def _evidence_entry(given: dict, commit: str, at: str) -> dict:
    gate = given.get("gate_command")
    if given.get("request") is not None and (gate is not None or given.get("exit_status") is not None):
        raise UsageError("give --request, or --gate-command with --exit-status, not both", subject="request")
    if given.get("request") is not None:
        return {"child": given["child"], "commit": commit, "request": str(given["request"]), "passed": True, "at": at}
    if gate is None or given.get("exit_status") is None:
        raise UsageError("evidence needs --gate-command with --exit-status, or --request", subject="gate_command")
    try:
        status = int(str(given["exit_status"]))
    except ValueError as error:
        raise UsageError(f"--exit-status {given['exit_status']!r} is not a number", subject="exit_status") from error
    return {"child": given["child"], "commit": commit, "command": str(gate), "exit_status": status, "at": at}


def _evidence(config: FleetConfig, given: dict, process: Process, _notes: list[dict]) -> dict:
    item = meta_inventory.require_initialized(meta_inventory.child(config, str(given["child"])))
    text = str(given["commit"])
    if text.startswith("-"):
        raise FleetError("invalid_input", f"{text!r} is not a commit", subject="commit")
    commit = git_run.output(item.folder, "rev-parse", "--verify", f"{text}^{{commit}}")
    entry = _evidence_entry({**given, "child": item.name}, commit, time_forms.format_instant(process.clock()))
    path = meta_board.board_path(config, process.environ)
    count = meta_board.append(path, str(given["unit"]), entry, entry["at"])
    return {"result": {"outcome": "recorded", "unit": given["unit"], "board": str(path), "entries": count, **entry}}


def _landing(config: FleetConfig, given: dict, process: Process, _notes: list[dict]) -> dict:
    task = meta_board.find(board.load(meta_board.board_path(config, process.environ)), str(given["unit"]))
    rows = meta_evidence.states(config, task)
    result = meta_evidence.verdict(rows)
    exit_reason = result.pop("exit", None)
    detail = result.pop("detail")
    document: dict = {"landing": {**result, "children": rows, "detail": detail}}
    if exit_reason:
        document["exit"] = exit_reason
    return document


def _pin(config: FleetConfig, given: dict, process: Process, _notes: list[dict]) -> dict:
    return {"result": meta_pin.pin(config, process, str(given["unit"]), list(given.get("child") or []),
                                   bool(given.get("dry_run")))}


def _check(config: FleetConfig, given: dict, _process: Process, notes: list[dict]) -> dict:
    done = meta_check.run(config, list(given.get("command") or []), bool(given.get("dry_run")))
    report = done["report"]
    document = {"items": done["items"], ("would_create" if given.get("dry_run") else "created"): done["made"],
                **report.document()}
    if report.errors:
        document["exit"] = "general_error"
    notes.extend(done["notes"])
    document["_text"] = report.text() if given.get("text") else None
    return document


HANDLERS = {"inventory": _inventory, "hygiene": _hygiene, "wt-add": _wt_add, "evidence": _evidence,
            "landing": _landing, "pin": _pin, "check": _check}


def handle(operation: tolerant_cli.Parsed, process: Process, extra: list[dict], out: TextIO) -> Handled:
    """Run one subcommand and return its document and what to print after it."""
    notes = [*extra, *operation.notes]
    config = _load(operation.arguments, process, notes)
    document = HANDLERS[operation.command](config, operation.arguments, process, notes)
    text = document.pop("_text", None)
    if notes:
        document = {**{key: value for key, value in document.items() if key != "summary"}, "notes": notes,
                    **({"summary": document["summary"]} if "summary" in document else {})}
    afters = [lambda: print(text, end="", file=out, flush=True)] if text else []
    return document, afters


def main(argv: list[str] | None = None, stdout: TextIO | None = None, stderr: TextIO | None = None,
         process: Process | None = None) -> int:
    """Run the command line and return the exit status."""
    out = stdout if stdout is not None else sys.stdout
    return cli_run.main(CLI, lambda op, proc, extra: handle(op, proc, extra, out), argv, stdout, stderr, process)
