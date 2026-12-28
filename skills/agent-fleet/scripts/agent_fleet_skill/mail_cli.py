"""The command line of `agent_mail.py`: its commands, their switches, and how a run prints, moves, and exits.

Satisfies R-MAIL-009 (tolerant input, including a batch of `send` operations from a document, and one YAML document
on standard output), R-FLEET-077 to R-FLEET-093 and BR-02 (position-free switches, synonyms, case-folded command
names; every command here can change something, so an unknown switch is refused, never stripped), R-FLEET-089 (a
typed `\\n` in `--text` is a line break, noted), R-FLEET-151 to R-FLEET-156 (`--input` documents and piped batches),
R-MAIL-010 (a message is moved to `read/` only after the document that shows it was printed and flushed),
R-STATE-036 (the exit status is that of the error, else of a failed batch operation).
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import TextIO

from agent_fleet_lib import fleet_config, records, tolerant_cli
from agent_fleet_lib.errors import UsageError
from agent_fleet_lib.fileio import read_text
from agent_fleet_lib.input_repair import CommandSpec, Field
from agent_fleet_lib.tolerant_cli import Cli, Command

from . import cli_run, mail
from .cli_run import Handled, Process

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


def handle(operation: tolerant_cli.Parsed, process: Process, extra: list[dict]) -> Handled:
    """Run one operation of `agent_mail.py` and return its document and the moves to make after it is printed."""
    given = operation.arguments
    config = fleet_config.load(given.get("config"), process.environ, process.cwd, given.get("fleet"))
    ctx = mail.Context(config, process.environ, process.cwd, process.clock, bool(given.get("dry_run")),
                       process.pane_name, [*extra, *operation.notes])
    document, moves = _handle(operation, ctx)
    return {**document, **({"notes": ctx.notes} if ctx.notes else {})}, moves


def main(argv: list[str] | None = None, stdout: TextIO | None = None, stderr: TextIO | None = None,
         process: Process | None = None) -> int:
    """Run the command line and return the exit status."""
    return cli_run.main(CLI, handle, argv, stdout, stderr, process)
