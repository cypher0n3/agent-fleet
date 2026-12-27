"""The command line of `herdr_send.py`: its commands, their switches, and how a run prints and exits.

Satisfies R-OUT-001 and R-OUT-002 (every command prints one YAML document, with the notes in it; no JSON mode),
R-OUT-008 and R-OUT-020 (a failure is an error record in the document, and a terminal also gets the one-line
`Error:`), R-STATE-036 and owner ruling OQ-06 (the exit status is the shared table's code for the document's reason,
never a number of this tool; `help exit-codes` prints the table), R-FLEET-077 to R-FLEET-093 and owner ruling
OQ-05 (switch synonyms, switches in any position, a repaired mistake is a note, an unrepairable one a retryable
refusal), R-SEND-016 (`--from` and `--sender`/`--name`), R-IMPL-005 (a test passes the whole context).

The synonym table is the `herdr_send.py` section of the CLI tolerance specification; `-` is a positional that reads
standard input and is never a switch.
"""

from __future__ import annotations

import argparse
import os
import sys
from collections.abc import Callable
from pathlib import Path
from typing import TextIO

from agent_fleet_lib import exit_help, records, tolerant_cli
from agent_fleet_lib.errors import FleetError, UsageError
from agent_fleet_lib.input_repair import CommandSpec, Field
from agent_fleet_lib.tolerant_cli import Cli, Command

from . import commands, deliverer, sending
from .context import Context
from .runner import HerdrRunner

PROG = "herdr_send.py"
# Each command: its about text, then its string switches, bare switches, repeatable switches, and positionals.
TABLE = {
    "check": ("Run every check against a target and send nothing",
              ("target tui expect_kind wait interval config fleet", "disable_working raw_fallback", "", "target")),
    "prompt": ("Send a message to an agent when its input box is empty",
               ("target stdin tui expect_kind from text file wait interval config fleet",
                "reply no_header external_caller disable_working raw_fallback no_handoff again dry_run", "",
                "target stdin")),
    "run": ("Send a command line to a shell pane",
            ("pane stdin tui text file config fleet", "dry_run", "", "pane stdin")),
    "deliver": ("Run the background deliverer of one pane", ("pane interval config fleet", "", "", "pane")),
    "pending": ("List or drop saved messages (pending list, pending drop)",
                ("action target from interval config fleet", "all", "ids", "action ids")),
}
SYNONYMS = {
    "check": {"profile": "tui", "kind": "expect_kind", "timeout": "wait"},
    "prompt": {"profile": "tui", "message": "text", "msg": "text", "text_file": "file", "kind": "expect_kind",
               "timeout": "wait", "sender": "from", "name": "from"},
    "run": {"profile": "tui", "message": "text", "msg": "text", "text_file": "file"},
    "pending": {"sender": "from", "name": "from"},
}
# The commands that change something refuse an unknown key; `check` only reads, so it strips one (BR-02).
CHANGING = frozenset({"prompt", "run", "deliver", "pending"})
HANDLERS: dict[str, Callable[[Context, argparse.Namespace], tuple[dict, int]]] = {
    "check": commands.run_check, "prompt": sending.run_prompt, "run": commands.run_run,
    "deliver": deliverer.run_deliver,
}
ACTIONS = {"list": commands.run_pending_list, "drop": commands.run_pending_drop}


def _groups(name: str) -> tuple[tuple[str, ...], ...]:
    return tuple(tuple(part.split()) for part in TABLE[name][1])


def _command(name: str) -> Command:
    strings, flags, lists, positionals = _groups(name)
    fields = tuple(Field(item) for item in dict.fromkeys((*strings, *flags, *lists, *positionals)))
    spec = CommandSpec(name, fields, SYNONYMS.get(name, {}), changes=name in CHANGING)
    return Command(spec, frozenset(flags), frozenset(lists), positionals)


CLI = Cli(tuple(_command(name) for name in TABLE))


def namespace(operation: tolerant_cli.Parsed) -> argparse.Namespace:
    """Return the arguments of one operation as the namespace the handlers read, every switch present."""
    command = CLI.find(operation.command)
    found = {item.name: False if item.name in command.flags else None for item in command.spec.fields}
    found.update(operation.arguments)
    found["from_"] = found.pop("from", None)
    for name in ("target", "all", "dry_run", "ids", "action", "stdin", "text", "file", "pane", "tui", "expect_kind",
                 "wait", "interval", "reply", "no_header", "external_caller", "disable_working", "raw_fallback",
                 "no_handoff", "again"):
        found.setdefault(name, None)
    return argparse.Namespace(**found)


def usage(name: str | None) -> dict:
    """Return the help document of the tool, or of one command."""
    shown = []
    for item in [name] if name else list(TABLE):
        strings, flags, lists, positionals = _groups(item)
        switches = [value for value in dict.fromkeys((*strings, *flags, *lists)) if value not in positionals]
        shown.append({"command": item, "about": TABLE[item][0], "arguments": [value.upper() for value in positionals],
                      "switches": ["--" + value.replace("_", "-") for value in switches]})
    return {"usage": f"{PROG} COMMAND [SWITCHES]; `-` reads the message from standard input",
            "exit_codes": f"{PROG} help exit-codes [CODE|NAME] prints the shared exit-code table", "commands": shown}


def _dispatch(ctx: Context, operation: tolerant_cli.Parsed) -> tuple[dict, int]:
    args = namespace(operation)
    ctx.config_flag, ctx.fleet_flag = args.config, args.fleet
    ctx.notes.extend(operation.notes)
    if operation.command == "pending":
        action = records_action(args)
        return ACTIONS[action](ctx, args)
    return HANDLERS[operation.command](ctx, args)


def records_action(args: argparse.Namespace) -> str:
    """Return `list` or `drop`, the first argument of `pending`; with a target in the list, the target follows it."""
    action = str(args.action or "").lower()
    if action not in ACTIONS:
        raise FleetError("input_unrecognized", f"pending takes list or drop, not {args.action!r}", subject="action",
                         candidates=list(ACTIONS), steps_tried=["case_fold"])
    if args.target is None and action == "list" and args.ids:
        args.target, args.ids = args.ids[0], args.ids[1:]
    return action


def run(argv: list[str], ctx: Context) -> tuple[dict, int]:
    """Run one call and return its document and exit status."""
    if "-h" in argv or "--help" in argv:
        first = next((CLI.find(word) for word in argv if CLI.find(word)), None)
        return usage(first.spec.name if first else None), 0
    if argv[:1] == ["help"] and argv[1:2] in (["exit-codes"], ["exit_codes"]):
        return exit_help.help_document(argv[2] if len(argv) > 2 else None), 0
    document, status = _dispatch(ctx, tolerant_cli.parse(CLI, argv))
    if ctx.notes:
        document["notes"] = list(ctx.notes)
    return document, status


def make_context(stdin: TextIO | None) -> Context:
    """Return the context of a real run: the process environment, the working folder, and a real herdr."""
    environ = dict(os.environ)
    return Context(environ=environ, cwd=Path.cwd(), runner=HerdrRunner(environ), stdin=stdin or sys.stdin)


def main(argv: list[str] | None = None, stdout: TextIO | None = None, stderr: TextIO | None = None, *,
         context: Context | None = None) -> int:
    """Run the command line and return the exit status; every failure is an error record on standard output."""
    stdout, stderr = stdout or sys.stdout, stderr or sys.stderr
    done: list[tuple[dict, int]] = []

    def command() -> dict:
        if argv is not None and not argv or argv is None and len(sys.argv) < 2:
            raise UsageError(f"{PROG} needs a command: {', '.join(TABLE)}")
        done.append(run(sys.argv[1:] if argv is None else argv, context or make_context(None)))
        return done[0][0]

    status = records.run(command, stdout, stderr)
    if status or not done:
        return status
    document, code = done[0]
    error = document.get("error")
    if code and error and stderr.isatty():
        stderr.write(f"Error: {error['message']}; exit {code} ({error['code']})\n")
    return code
