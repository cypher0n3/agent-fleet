"""The command line of `decision_log.py`: its commands, their switches, and how a run prints and exits.

Satisfies R-OUT-001 and R-OUT-002 (every command prints one YAML document; no JSON mode exists), R-OUT-008 and
R-OUT-020 (a failure prints an error record, and a terminal also gets the one-line `Error:`), R-STATE-036 (the
exit status is the code of the document's exit reason, else of the error), R-FLEET-077 to R-FLEET-093 (switch
synonyms, case-folded command names and choices, switches in any position, a repaired mistake is a note and an
unrepairable one a retryable refusal), R-FLEET-151 to R-FLEET-156 (`--input` documents and piped batches),
R-FLEET-178 and R-FLEET-179 (`--all` and `--full`), R-KEEP-003 (the matcher's switches), R-FLEET-074 (`--file`,
`--config`, `--fleet`, and the log named in every document), R-FLEET-094 (a read command repairs only in memory).

The command line is read by the shared `tolerant_cli` module: `TABLE` says what each command takes, `SYNONYMS` is
this tool's synonym table, and the parsed arguments become the `argparse.Namespace` the handlers read.
"""

from __future__ import annotations

import argparse
import io
import os
import sys
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import TextIO

from agent_fleet_lib import exit_codes, exit_help, fleet_config, records, tolerant_cli
from agent_fleet_lib.input_repair import CommandSpec, Field
from agent_fleet_lib.tolerant_cli import Cli, Command

from . import answering, export, lifecycle, opening, queries, store
from .session import Session, Setting

PROG = "decision_log.py"
# Each command: its about text, then its string switches, bare switches, repeatable switches, and positionals.
COMMON = ("file config by fleet", "strict", "", "")
MATCHER = "fixed_strings ignore_case case_sensitive smart_case word_regexp line_regexp invert_match multiline"
TABLE = {
    "init": ("Create the log", ("title log_id", "", "", "")),
    "add": ("Open a card", ("type recommend reason owner context session parent follows requester key "
                            "note_level note_link note_captain at", "blocking", "option blocks supersedes",
                            "question")),
    "promote": ("Turn a question into a decision", ("recommend reason", "", "option", "letter")),
    "interim": ("Record an interim ruling", ("option reason", "", "", "letter")),
    "defer": ("Put a card off until a time", ("until note", "", "", "letter")),
    "reopen": ("Reopen a deferred card", ("note", "", "", "letter")),
    "answer": ("Record an answer", ("evidence evidence_where evidence_when option option_text note record "
                                    "interim_result", "operator", "", "letter")),
    "close": ("Close a card without an answer", ("key reason superseded_by duplicate_of", "", "", "letter")),
    "archive": ("Archive resolved cards", ("", "", "letter", "letter")),
    "follow-up": ("Mark the follow-up of resolved cards done", ("", "", "letter", "letter")),
    "list": ("List cards", ("key ruling type session since until", f"{MATCHER} due all full", "search status", "")),
    "show": ("Show one card", ("ruling", "", "", "citation")),
    "check": ("Check whether a blocker card is still open", ("interim_max_age", "", "", "letter")),
    "export": ("Print a session as Markdown", ("session format", "", "", "")),
}
SYNONYMS = {
    "tool": {"path": "file", "log_file": "file"},
    "add": {"choice": "option", "why": "reason", "recommendation": "recommend", "asker": "requester",
            "replaces": "supersedes"},
    "promote": {"choice": "option", "why": "reason", "recommendation": "recommend"},
    "answer": {"choice": "option", "chosen": "option", "quote": "evidence", "words": "evidence",
               "where": "evidence_where", "when": "evidence_when", "comment": "note", "answered_by": "by",
               "ref": "record"},
    "close": {"why": "reason", "replaced_by": "superseded_by"},
    "list": {"query": "search", "state": "status", "regexp": "search"},
}
SHORT = {"-e": "--search", "-F": "--fixed-strings", "-i": "--ignore-case", "-s": "--case-sensitive",
         "-S": "--smart-case", "-w": "--word-regexp", "-x": "--line-regexp", "-v": "--invert-match",
         "-U": "--multiline"}
CASES = {"ignore_case": "ignore", "case_sensitive": "sensitive", "smart_case": "smart"}
CHANGING = frozenset({"init", "add", "promote", "interim", "defer", "reopen", "answer", "close", "archive",
                      "follow-up"})
DEFAULTS = {"add": {"type": "decision"}, "export": {"format": "markdown"}}
HANDLERS: dict[str, Callable[[Session, argparse.Namespace], object]] = {
    "add": opening.add, "promote": opening.promote, "interim": lifecycle.interim, "defer": lifecycle.defer,
    "reopen": lifecycle.reopen, "answer": answering.answer, "close": lifecycle.close, "archive": lifecycle.archive,
    "follow-up": lifecycle.follow_up, "list": queries.list_cards, "show": queries.show, "check": queries.check,
    "export": export.export,
}


def _groups(name: str) -> tuple[tuple[str, ...], ...]:
    """Return the string, bare, repeatable, and positional switch names of a command, the common ones first."""
    return tuple(tuple((common + " " + own).split()) for common, own in zip(COMMON, TABLE[name][1]))


def _command(name: str) -> Command:
    """Return the `tolerant_cli` command of `name`."""
    strings, flags, lists, positionals = _groups(name)
    fields = tuple(Field(item) for item in dict.fromkeys((*strings, *flags, *lists, *positionals)))
    synonyms = {**SYNONYMS["tool"], **SYNONYMS.get(name, {})}
    spec = CommandSpec(name, fields, synonyms, changes=name in CHANGING)
    return Command(spec, frozenset(flags), frozenset(lists), positionals)


CLI = Cli(tuple(_command(name) for name in TABLE))


def namespace(operation: tolerant_cli.Parsed, invocation: list[str]) -> argparse.Namespace:
    """Return the arguments of one operation as the namespace the handlers read, every switch present."""
    command = CLI.find(operation.command)
    found = {item.name: False if item.name in command.flags else None for item in command.spec.fields}
    found.update(DEFAULTS.get(operation.command, {}))
    found.update(operation.arguments)
    found["all"] = bool(found.get("all") or found.get("full"))
    found["case"] = next((value for name, value in CASES.items() if found.get(name)), None)
    found.update(command=operation.command, invocation=invocation)
    return argparse.Namespace(**found)


def _usage(name: str | None) -> dict:
    """Return the help document of the tool, or of one command."""
    commands = []
    for item in [name] if name else list(TABLE):
        strings, flags, lists, positionals = _groups(item)
        switches = [value for value in dict.fromkeys((*strings, *flags, *lists)) if value not in positionals]
        shown = {"command": item, "about": TABLE[item][0], "arguments": [value.upper() for value in positionals]}
        if name:
            shown["switches"] = ["--" + value.replace("_", "-") for value in switches]
        commands.append(shown)
    return {"usage": f"{PROG} COMMAND [SWITCHES]; a card is a letter, `LOG:LETTER`, or a ruling `LOG:NUMBER`",
            "input": "--input FILE|- reads the operations from a document or from standard input",
            "more": f"{PROG} COMMAND --help lists the switches of one command",
            "commands": commands}


def _init(session: Session, args: argparse.Namespace, location: store.Location) -> dict:
    log_id = store.check_log_id(args.log_id) if args.log_id else store.derive_log_id(location, session.environ)
    store.create(session, log_id, args.title)
    return {"file": str(session.path), "log": log_id,
            "result": records.result_record("created", "log", log_id, str(session.path))}


def _execute(operation: tolerant_cli.Parsed, invocation: list[str], environ: Mapping[str, str], cwd: Path,
             clock: Callable | None, extra: list[dict]) -> tuple[object, int]:
    """Run one operation, which was typed as `invocation`, and return its output and exit status."""
    args = namespace(operation, invocation)
    location = store.locate(args.file, environ, cwd, bool(args.strict), args.config, args.fleet)
    session = Session(location.path, environ, **({"clock": clock} if clock else {}),
                      setting=Setting(location.config, cwd, args.fleet))
    session.notes.extend([*extra, *operation.notes])
    document = HANDLERS[args.command](session, args) if args.command != "init" else _init(session, args, location)
    if args.command == "init" and session.notes:
        document["notes"] = session.notes
    status = exit_codes.CODES[document["exit"]] if isinstance(document, dict) and "exit" in document else 0
    return document, status


def run(argv: list[str], environ: Mapping[str, str], cwd: Path, clock: Callable | None,
        stdin: TextIO | None = None) -> tuple[object, int]:
    """Run one call and return what it printed (a mapping, or Markdown text) and its exit status.

    A call holds one operation, or several when `--input` or a piped document gives a batch.
    """
    words = [SHORT.get(token, token) for token in argv]
    if "-h" in words or "--help" in words:
        first = next((CLI.find(word) for word in words if CLI.find(word)), None)
        return _usage(first.spec.name if first else None), 0
    if words[:1] == ["help"] and words[1:2] in (["exit-codes"], ["exit_codes"]):
        return exit_help.help_document(words[2] if len(words) > 2 else None), 0
    resolved = tolerant_cli.resolve(CLI, words, stdin or io.StringIO(), environ, fleet_config.config_folder(environ))
    if len(resolved.operations) == 1:
        return _execute(resolved.operations[0], argv, environ, cwd, clock, resolved.notes)
    statuses: list[int] = []

    def one(operation: tolerant_cli.Parsed) -> dict | None:
        document, status = _execute(operation, [operation.command], environ, cwd, clock, resolved.notes)
        statuses.append(status)
        return document if isinstance(document, dict) else {"output": document}

    document, failed = tolerant_cli.run_batch(resolved.operations, one)
    return document, failed or next((code for code in statuses if code), 0)


def main(argv: list[str] | None = None, stdout: TextIO | None = None, stderr: TextIO | None = None, *,
         environ: Mapping[str, str] | None = None, cwd: Path | None = None, clock: Callable | None = None,
         stdin: TextIO | None = None) -> int:
    """Run the command line and return the exit status; every failure is an error record on standard output."""
    stdout, stderr = stdout or sys.stdout, stderr or sys.stderr
    done: list[tuple[object, int]] = []

    def command() -> dict | None:
        done.append(run(sys.argv[1:] if argv is None else argv, os.environ if environ is None else environ,
                        cwd or Path.cwd(), clock, stdin if stdin is not None else sys.stdin))
        return done[0][0] if isinstance(done[0][0], dict) else None

    status = records.run(command, stdout, stderr)
    if done and isinstance(done[0][0], str):
        stdout.write(done[0][0])
    return status or (done[0][1] if done else 0)
