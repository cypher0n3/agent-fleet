"""The command line of `agent_mail.py`: its commands, their switches, and how a run prints, moves, and exits.

Satisfies R-MAIL-009 (tolerant input, including a batch of `send` operations from a document, and one YAML document
on standard output), R-FLEET-077 to R-FLEET-093 and BR-02 (position-free switches, synonyms, case-folded command
names; every command here can change something, so an unknown switch is refused, never stripped), R-FLEET-089 (a
typed `\\n` in `--text` is a line break, noted), R-FLEET-151 to R-FLEET-156 (`--input` documents and piped batches),
R-MAIL-010 (a message is moved to `read/` only after the document that shows it was printed and flushed),
R-STATE-036 (the exit status is that of the error, else of a failed batch operation).
"""

from __future__ import annotations

import os
import re
import sys
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import TextIO

from agent_fleet_lib import exit_help, fleet_config, records, time_forms, tolerant_cli
from agent_fleet_lib.errors import UsageError
from agent_fleet_lib.fileio import read_text
from agent_fleet_lib.input_repair import CommandSpec, Field
from agent_fleet_lib.tolerant_cli import Cli, Command

from . import herdr_names, mail

COMMON = ("config", "fleet", "dry_run")
TABLE = {
    "send": ("Send a message to an agent's inbox", "text file subject from to agent", "", "agent"),
    "list": ("List the unread items of an inbox", "agent", "all", "agent"),
    "read": ("Print a message, then move it to read/", "id agent", "keep", "id"),
    "drain": ("Print the unread items with their text, then move them to read/", "agent limit", "", "agent"),
    "delete": ("Move a message to read/, or remove it with --force", "id agent", "force", "id"),
}
SYNONYMS = {
    "send": {"body": "text", "message": "text", "msg": "text", "text_file": "file", "title": "subject"},
    "list": {"full": "all"},
}
Handled = tuple[dict, list[Callable[[], None]]]


def _command(name: str) -> Command:
    summary, strings, flags, positionals = TABLE[name]
    flag_names = (*flags.split(), "dry_run")
    names = dict.fromkeys((*strings.split(), *flag_names, "config", "fleet"))
    spec = CommandSpec(name, tuple(Field(item) for item in names), SYNONYMS.get(name, {}), changes=True)
    return Command(spec, frozenset(flag_names), frozenset(), tuple(positionals.split()), summary=summary)


CLI = Cli(tuple(_command(name) for name in TABLE))


def _unescape(text: str, notes: list[dict]) -> str:
    """Return text with each `\\n` not itself escaped read as a line break, noting the change (R-FLEET-089)."""
    changed = re.sub(r"(?<!\\)\\n", "\n", text)
    if changed != text:
        notes.append(records.note("normalized", switch="text", old=text, new=changed))
    return changed


def _text(arguments: dict, notes: list[dict]) -> str:
    text, path = arguments.get("text"), arguments.get("file")
    if (text is None) == (path is None):
        raise UsageError("give exactly one of --text and --file", subject="text")
    return _unescape(str(text), notes) if path is None else read_text(Path(str(path)))


def _agent(arguments: dict) -> str | None:
    agent, to = arguments.get("agent"), arguments.get("to")
    if agent and to and str(agent).lower() != str(to).lower():
        raise UsageError(f"--to {to} and the agent {agent} differ; give one", subject="to")
    return str(to or agent) if to or agent else None


def _limit(arguments: dict) -> int | None:
    given = arguments.get("limit")
    try:
        return None if given is None else int(given)
    except (TypeError, ValueError) as error:
        raise UsageError(f"--limit must be a whole number, not {given!r}", subject="limit") from error


def _handle(operation: tolerant_cli.Parsed, ctx: mail.Context) -> Handled:
    """Run one operation and return its document and the moves to make after it is printed."""
    given = operation.arguments
    agent = _agent(given)
    if operation.command == "send":
        if agent is None:
            raise UsageError("name the recipient: send AGENT --text TEXT", subject="agent")
        subject = given.get("subject")
        return mail.send(ctx, agent, _text(given, ctx.notes), None if subject is None else str(subject),
                         given.get("from"), daemon=True), []
    if operation.command == "list":
        return mail.list_items(ctx, agent, bool(given.get("all"))), []
    if operation.command == "drain":
        document, move = mail.drain(ctx, agent, _limit(given))
    elif operation.command == "read":
        document, move = mail.read(ctx, str(given["id"]), agent, bool(given.get("keep")))
    else:
        document, move = mail.delete(ctx, str(given["id"]), agent, bool(given.get("force")))
    return document, [move] if move else []


@dataclass
class Process:
    """What the run reads from the process: environment, working folder, clock, standard input, and herdr lookup."""

    environ: Mapping[str, str] = field(default_factory=lambda: os.environ)
    cwd: Path = field(default_factory=Path.cwd)
    clock: Callable[[], datetime] = time_forms.now_datetime
    stdin: TextIO = field(default_factory=lambda: sys.stdin)
    pane_name: Callable[[str], str | None] = herdr_names.pane_name


def _context(operation: tolerant_cli.Parsed, extra: list[dict], process: Process) -> mail.Context:
    given = operation.arguments
    config = fleet_config.load(given.get("config"), process.environ, process.cwd, given.get("fleet"))
    return mail.Context(config, process.environ, process.cwd, process.clock, bool(given.get("dry_run")),
                        process.pane_name, [*extra, *operation.notes])


def run(argv: list[str], process: Process) -> tuple[dict, int, list]:
    """Run one call; return its document, its exit status, and the moves to make once it is printed."""
    if [part.lower().replace("_", "-") for part in argv[:2]] == ["help", "exit-codes"]:
        return exit_help.help_document(argv[2] if len(argv) > 2 else None), 0, []
    resolved = tolerant_cli.resolve(CLI, argv, process.stdin, process.environ,
                                    fleet_config.config_folder(process.environ))
    if resolved.help is not None:
        return resolved.help, 0, []
    moves: list[Callable[[], None]] = []

    def one(operation: tolerant_cli.Parsed) -> dict:
        ctx = _context(operation, resolved.notes, process)
        document, after = _handle(operation, ctx)
        moves.extend(after)
        return {**document, **({"notes": ctx.notes} if ctx.notes else {})}

    if len(resolved.operations) == 1:
        return one(resolved.operations[0]), 0, moves
    document, status = tolerant_cli.run_batch(resolved.operations, one)
    return document, status, moves


def main(argv: list[str] | None = None, stdout: TextIO | None = None, stderr: TextIO | None = None,
         process: Process | None = None) -> int:
    """Run the command line and return the exit status; every failure is an error record on standard output.

    The moves a command makes to `read/` run only after its document was printed and flushed.
    """
    stdout, stderr = stdout or sys.stdout, stderr or sys.stderr
    done: list = []

    def command() -> dict:
        document, status, moves = run(sys.argv[1:] if argv is None else argv, process or Process())
        done.extend([status, moves])
        return document

    status = records.run(command, stdout, stderr)
    if status or not done:
        return status
    stdout.flush()

    def make_moves() -> None:
        for move in done[1]:
            move()

    return records.run(lambda: make_moves() or None, stdout, stderr) or done[0]
