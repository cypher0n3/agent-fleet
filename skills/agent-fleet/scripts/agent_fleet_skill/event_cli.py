"""The command line of `event_log.py`: `append`, `exception`, and `ack WAKE_ID [--outcome CODE]`.

Satisfies R-FMT-002 to R-FMT-004 and R-FMT-030 (entries from the closed list, `note` is its detail), R-FMT-031 and
OQ-17f (one `ack` command: receipt at once, the outcome with it or later, no `outcome` command), R-STATE-026 (`ack`
and `exception` store their state in the monitor state file, and no command reads the log), R-STATE-040 (the
`send_exceptions` key is this tool's), docs/specs/cli-tolerance.md (position-free switches, `--fleet-name` for
`--fleet`, a typed `\\n` in the text read as a line break and then folded to one line, `--input` documents), and
R-STATE-036 (the exit status is that of the error).
"""

from __future__ import annotations

import os
import re
import sys
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import TextIO

from agent_fleet_lib import caller, exit_help, fleet_config, identity, records, time_forms, tolerant_cli, yaml_subset
from agent_fleet_lib.closed_lists import ALL
from agent_fleet_lib.errors import FleetError, UsageError
from agent_fleet_lib.input_repair import CommandSpec, Field
from agent_fleet_lib.locked_file import locked
from agent_fleet_lib.tolerant_cli import Cli, Command

from . import acknowledge, event_names, event_writer, monitor_state, state_paths

SYNONYMS = {"fleet_name": "fleet", "detail": "text", "message": "text", "msg": "text", "body": "text"}
TABLE = {
    "append": ("Append one event to the fleet's event log", "event subject actor data text", "event text"),
    "exception": ("Record a send exception in the monitor state and the log", "id target wrapper_error result", ""),
    "ack": ("Acknowledge a wake, with an outcome now or later", "wake_id outcome actor text", "wake_id"),
}
CHOICES = {"event": event_names.NAMES, "outcome": tuple(ALL["ack_outcomes"])}
REQUIRED = {"append": ("event", "subject"), "exception": ("id", "target", "wrapper_error", "result"),
            "ack": ("wake_id",)}


def _command(name: str) -> Command:
    summary, strings, positionals = TABLE[name]
    names = dict.fromkeys((*strings.split(), "dry_run", "config", "fleet"))
    fields = tuple(Field(item, CHOICES.get(item), required=item in REQUIRED[name]) for item in names)
    synonyms = {key: value for key, value in SYNONYMS.items() if value in names}
    return Command(CommandSpec(name, fields, synonyms, changes=True), frozenset({"dry_run"}), frozenset(),
                   tuple(positionals.split()), summary=summary)


CLI = Cli(tuple(_command(name) for name in TABLE))


@dataclass
class Process:
    """What the run reads from the process: environment, working folder, clock, and standard input."""

    environ: Mapping[str, str] = field(default_factory=lambda: os.environ)
    cwd: Path = field(default_factory=Path.cwd)
    clock: object = time_forms.now_datetime
    stdin: TextIO = field(default_factory=lambda: sys.stdin)

    def moment(self) -> datetime:
        """Return the current instant."""
        return self.clock()

    def at(self) -> str:
        """Return the current instant in the stored form."""
        return time_forms.format_instant(self.moment())


def _text(arguments: dict, notes: list[dict]) -> str | None:
    """Return the detail: typed `\\n` read as a line break (noted), then folded to one line."""
    text = arguments.get("text")
    if text is None:
        return None
    text = str(text)
    changed = re.sub(r"(?<!\\)\\n", "\n", text)
    if changed != text:
        notes.append(records.note("normalized", switch="text", old=text, new=changed))
    return event_writer.single_line(changed, "text", notes)


def _data(arguments: dict) -> dict:
    """Return the `data` mapping: a mapping from a document, or the YAML of `--data`."""
    given = arguments.get("data")
    if isinstance(given, str):
        try:
            given = yaml_subset.loads(f"data: {given}")["data"] if given.lstrip()[:1] in ("{", "[") \
                else yaml_subset.loads(given)
        except yaml_subset.YamlError as error:
            raise UsageError(f"--data is not YAML: {error}", subject="data") from error
    if given is None:
        return {}
    if not isinstance(given, dict):
        raise UsageError("--data must be a mapping, such as '{pool: main, used: 40}'", subject="data")
    return given


def _actor(arguments: dict, process: Process, fleet: str) -> str | None:
    """Return the actor address: `--actor`, else the agent whose home holds the working folder, else none."""
    if arguments.get("actor"):
        return identity.resolve(str(arguments["actor"]).lower(), fleet)
    try:
        config = fleet_config.load(arguments.get("config"), process.environ, process.cwd, fleet)
        return identity.format_address(caller.agent_name(config, process.cwd).lower(), fleet)
    except FleetError:
        return None


@dataclass
class Call:
    """One operation's context: its arguments, the notes so far, the process, and the resolved fleet."""

    arguments: dict
    notes: list[dict]
    process: Process
    fleet: str

    @property
    def dry_run(self) -> bool:
        """Whether the call only checks."""
        return bool(self.arguments.get("dry_run"))

    def log(self) -> Path:
        """Return the event log path."""
        return state_paths.event_log_file(self.process.environ, self.fleet)

    def state(self) -> Path:
        """Return the monitor state file path."""
        return state_paths.state_file(self.process.environ, self.fleet)

    def write_event(self, event: str, subject: str, data: dict, detail: str | None) -> None:
        """Check one entry and, unless this is a dry run, append it to the log."""
        actor = _actor(self.arguments, self.process, self.fleet)
        if self.dry_run:
            event_writer.make_entry(self.process.at(), event, subject, actor, data, detail)
            self.notes.append(records.note("would_create", file=str(self.log())))
            return
        event_writer.record(self.process.environ, self.fleet, self.process.moment(), (event, subject, actor),
                            data, detail, self.notes)


def _append(call: Call) -> dict:
    event = call.arguments["event"]
    call.write_event(event, str(call.arguments["subject"]), _data(call.arguments), _text(call.arguments, call.notes))
    return {"result": records.result_record("created", "event", event, str(call.log()))}


def _exception(call: Call) -> dict:
    given = call.arguments
    values = {key: event_writer.single_line(str(given[key]), key, call.notes)
              for key in ("id", "target", "wrapper_error", "result")}
    data = dict(values)
    event_names.check_data("send_exception", data)
    outcome = "created"
    if not call.dry_run:
        at = call.process.at()

        def store(body: dict) -> None:
            nonlocal outcome
            outcome = "updated" if values["id"] in body["send_exceptions"] else "created"
            acknowledge.record_exception(body, values["id"], values["target"], values["wrapper_error"],
                                         values["result"], at)

        monitor_state.update(call.state(), "event_log", store, at, call.notes)
    call.write_event("send_exception", values["target"], data, None)
    return {"result": records.result_record(outcome, "send_exception", values["id"], str(call.state()))}


def _ack(call: Call) -> dict:
    wake_id = event_writer.single_line(str(call.arguments["wake_id"]), "wake_id", call.notes)
    outcome = call.arguments.get("outcome")
    state, moment = call.state(), call.process.moment()
    actor = _actor(call.arguments, call.process, call.fleet)

    def trial(body: dict) -> acknowledge.Acked:
        return acknowledge.apply(monitor_state.plain(body), wake_id, outcome, actor, moment)

    if state.exists():
        with locked(state):
            done = trial(monitor_state.load(state, call.notes))
            if done.event is not None and not call.dry_run:
                kept: list[acknowledge.Acked] = []
                monitor_state.update(state, "event_log", lambda body: kept.append(
                    acknowledge.apply(body, wake_id, outcome, actor, moment)), call.process.at(), call.notes)
                done = kept[0]
    else:
        done = trial({"wakes": {}, "checks": {}})
    call.notes.extend(done.notes)
    if done.event is not None:
        call.write_event("ack", wake_id, done.event["data"], _text(call.arguments, call.notes))
    return {"result": records.result_record("created" if done.event else "unchanged", "ack", wake_id, str(state)),
            "matched": done.matched}


HANDLERS = {"append": _append, "exception": _exception, "ack": _ack}


def run(argv: list[str], process: Process) -> tuple[dict, int]:
    """Run one call, or a document of operations; return the document and the exit status."""
    if [part.lower().replace("_", "-") for part in argv[:2]] == ["help", "exit-codes"]:
        return exit_help.help_document(argv[2] if len(argv) > 2 else None), 0
    resolved = tolerant_cli.resolve(CLI, argv, process.stdin, process.environ,
                                    fleet_config.config_folder(process.environ))
    if resolved.help is not None:
        return resolved.help, 0

    def one(operation: tolerant_cli.Parsed) -> dict:
        notes = [*resolved.notes, *operation.notes]
        fleet = state_paths.resolve_fleet(operation.arguments.get("fleet"), process.environ, process.cwd,
                                          operation.arguments.get("config"), notes)
        document = HANDLERS[operation.command](Call(operation.arguments, notes, process, fleet))
        return {**document, **({"notes": notes} if notes else {})}

    if len(resolved.operations) == 1:
        return one(resolved.operations[0]), 0
    return tolerant_cli.run_batch(resolved.operations, one)


def main(argv: list[str] | None = None, stdout: TextIO | None = None, stderr: TextIO | None = None,
         process: Process | None = None) -> int:
    """Run the command line and return the exit status; every failure is an error record on standard output."""
    status = [0]

    def command() -> dict:
        document, status[0] = run(sys.argv[1:] if argv is None else argv, process or Process())
        return document

    failed = records.run(command, stdout or sys.stdout, stderr or sys.stderr)
    return failed or status[0]
