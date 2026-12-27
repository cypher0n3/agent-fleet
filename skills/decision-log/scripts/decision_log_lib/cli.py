"""The command line of `decision_log.py`: its commands, their switches, and how a run prints and exits.

Satisfies R-OUT-001 and R-OUT-002 (every command prints one YAML document; no JSON mode exists), R-OUT-008 and
R-OUT-020 (a failure prints an error record, and a terminal also gets the one-line `Error:`), R-STATE-036 (the
exit status is the code of the document's exit reason, else of the error), R-FLEET-082 (a usage error is an
error record that names the command's help), R-FLEET-178 and R-FLEET-179 (`--all` and `--full`), R-KEEP-003 (the
matcher's switches), R-FLEET-074 (`--file`, `--fleet`, and the log named in every document), R-FLEET-094 (a
read command repairs only in memory).

The switch synonyms, the case-folded command names, and switches given in any position belong to the shared
`tolerant_cli` module; `SYNONYMS` is this tool's table for it, and `tolerant_argv` is the one seam where it
runs.
"""

from __future__ import annotations

import argparse
import os
import sys
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import TextIO

from agent_fleet_lib import exit_codes, records, text_matcher
from agent_fleet_lib.errors import UsageError, remedy

from . import answering, export, lifecycle, opening, queries, store
from .session import Session

PROG = "decision_log.py"
SYNONYMS = {
    "tool": {"--path": "--file", "--log-file": "--file"},
    "add": {"--choice": "--option", "--why": "--reason", "--recommendation": "--recommend",
            "--asker": "--requester"},
    "promote": {"--choice": "--option", "--why": "--reason", "--recommendation": "--recommend"},
    "answer": {"--choice": "--option", "--chosen": "--option", "--quote": "--evidence", "--words": "--evidence",
               "--where": "--evidence-where", "--when": "--evidence-when", "--comment": "--note",
               "--answered-by": "--by", "--ref": "--record"},
    "close": {"--why": "--reason", "--replaced-by": "--superseded-by"},
    "list": {"--query": "--search", "--state": "--status"},
}
COMMANDS = (("init", "Create the log"), ("add", "Open a card"), ("promote", "Turn a question into a decision"),
            ("interim", "Record an interim ruling"), ("defer", "Put a card off until a time"),
            ("reopen", "Reopen a deferred card"), ("answer", "Record an answer"),
            ("close", "Close a card without an answer"), ("archive", "Archive resolved cards"),
            ("follow-up", "Mark the follow-up of resolved cards done"), ("list", "List cards"),
            ("show", "Show one card"), ("check", "Check whether a blocker card is still open"),
            ("export", "Print a session as Markdown"))
HANDLERS: dict[str, Callable[[Session, argparse.Namespace], object]] = {
    "add": opening.add, "promote": opening.promote, "interim": lifecycle.interim, "defer": lifecycle.defer,
    "reopen": lifecycle.reopen, "answer": answering.answer, "close": lifecycle.close, "archive": lifecycle.archive,
    "follow-up": lifecycle.follow_up, "list": queries.list_cards, "show": queries.show, "check": queries.check,
    "export": export.export,
}


class _Parser(argparse.ArgumentParser):
    """An argument parser whose errors are usage error records, not text on standard error."""

    def error(self, message: str):
        raise UsageError(f"{self.prog}: {message}", remedies=[remedy("see the command's help", [PROG, "--help"])])


def tolerant_argv(argv: list[str]) -> list[str]:
    """Return the arguments after the shared tolerant command line has repaired them (the `tolerant_cli` seam)."""
    return argv


def _common() -> argparse.ArgumentParser:
    parent = _Parser(add_help=False, argument_default=argparse.SUPPRESS)
    parent.add_argument("--file", metavar="PATH", help="The log file")
    parent.add_argument("--fleet", action="store_true", help="Refuse the per-user log when no work root is found")
    parent.add_argument("--by", metavar="NAME", help="Who records or answers, as name or name@fleet")
    return parent


def _build() -> argparse.ArgumentParser:
    common = _common()
    root = _Parser(prog=PROG, parents=[common], description="Keep a YAML log of lettered decision cards.")
    commands = root.add_subparsers(dest="command", parser_class=_Parser, metavar="COMMAND")
    subs = {name: commands.add_parser(name, parents=[common], help=text) for name, text in COMMANDS}
    subs["init"].add_argument("--title")
    subs["init"].add_argument("--log-id")
    _add(subs["add"])
    _promote(subs["promote"])
    _status(subs)
    _answer(subs["answer"])
    _read(subs)
    return root


def _add(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("question", metavar="QUESTION")
    parser.add_argument("--type", default="decision", help="decision, question, or note")
    parser.add_argument("--blocking", action="store_true", help="The card blocks work")
    parser.add_argument("--supersedes", metavar="LETTER", help="The answered or open card this one replaces")
    parser.add_argument("--option", action="append", metavar="TEXT")
    parser.add_argument("--recommend", metavar="OPTION")
    parser.add_argument("--reason")
    for name in ("owner", "context", "session", "parent", "follows", "requester", "key", "note-level", "note-link",
                 "note-captain"):
        parser.add_argument(f"--{name}")
    parser.add_argument("--blocks", nargs="+", metavar="REF")
    parser.add_argument("--at", metavar="TIMESTAMP", help="Backfill only: when the card was really opened")


def _promote(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("letter", metavar="LETTER")
    parser.add_argument("--option", action="append", metavar="TEXT")
    parser.add_argument("--recommend", metavar="OPTION")
    parser.add_argument("--reason")


def _status(subs: dict) -> None:
    for name in ("interim", "defer", "reopen", "answer", "close", "check"):
        subs[name].add_argument("letter", nargs="?", metavar="LETTER", help="A card letter or citation")
    for name in ("archive", "follow-up"):
        subs[name].add_argument("letter", nargs="*", metavar="LETTER", help="A card letter or citation")
    subs["interim"].add_argument("--option", metavar="OPTION")
    subs["interim"].add_argument("--reason")
    subs["defer"].add_argument("--until", metavar="WHEN")
    subs["defer"].add_argument("--note")
    subs["reopen"].add_argument("--note")
    subs["close"].add_argument("--key")
    subs["close"].add_argument("--reason")
    subs["close"].add_argument("--superseded-by", metavar="LETTER")
    subs["close"].add_argument("--duplicate-of", metavar="LETTER")


def _answer(parser: argparse.ArgumentParser) -> None:
    for name in ("evidence", "evidence-where", "option-text", "note", "record", "interim-result"):
        parser.add_argument(f"--{name}")
    parser.add_argument("--evidence-when", metavar="TIMESTAMP")
    parser.add_argument("--option", metavar="OPTION")
    parser.add_argument("--operator", action="store_true", help="The evidence quotes the operator")


def _read(subs: dict) -> None:
    text_matcher.add_arguments(subs["list"])
    for name in ("key", "ruling", "type", "session", "since", "until"):
        subs["list"].add_argument(f"--{name}")
    subs["list"].add_argument("--status", action="append")
    subs["list"].add_argument("--due", action="store_true")
    subs["list"].add_argument("--all", "--full", action="store_true")
    subs["show"].add_argument("citation", nargs="?", metavar="CITATION")
    subs["show"].add_argument("--ruling")
    subs["check"].add_argument("--interim-max-age", type=int, metavar="SECONDS")
    subs["export"].add_argument("--session", required=True)
    subs["export"].add_argument("--format", default="markdown")


def _init(session: Session, args: argparse.Namespace, location: store.Location) -> dict:
    log_id = store.check_log_id(args.log_id) if args.log_id else store.derive_log_id(location, session.environ)
    store.create(session, log_id, args.title)
    return {"file": str(session.path), "log": log_id,
            "result": records.result_record("created", "log", log_id, str(session.path))}


def run(argv: list[str], environ: Mapping[str, str], cwd: Path, clock: Callable | None) -> tuple[object, int]:
    """Run one command and return what it printed (a mapping, or Markdown text) and its exit status."""
    args = _build().parse_args(tolerant_argv(argv))
    if args.command is None:
        raise UsageError("a command is needed", remedies=[remedy("see the commands", [PROG, "--help"])])
    args.invocation = list(argv)
    for name, default in (("file", None), ("fleet", False), ("by", None)):
        if not hasattr(args, name):
            setattr(args, name, default)
    location = store.locate(args.file, environ, cwd, args.fleet)
    session = Session(location.path, environ, **({"clock": clock} if clock else {}))
    if args.command == "init":
        return _init(session, args, location), 0
    document = HANDLERS[args.command](session, args)
    status = exit_codes.CODES[document["exit"]] if isinstance(document, dict) and "exit" in document else 0
    return document, status


def main(argv: list[str] | None = None, stdout: TextIO | None = None, stderr: TextIO | None = None, *,
         environ: Mapping[str, str] | None = None, cwd: Path | None = None, clock: Callable | None = None) -> int:
    """Run the command line and return the exit status; every failure is an error record on standard output."""
    stdout, stderr = stdout or sys.stdout, stderr or sys.stderr
    done: list[tuple[object, int]] = []

    def command() -> dict | None:
        done.append(run(sys.argv[1:] if argv is None else argv, os.environ if environ is None else environ,
                        cwd or Path.cwd(), clock))
        return done[0][0] if isinstance(done[0][0], dict) else None

    status = records.run(command, stdout, stderr)
    if done and isinstance(done[0][0], str):
        stdout.write(done[0][0])
    return status or (done[0][1] if done else 0)
