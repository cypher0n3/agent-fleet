"""The tolerant command line: switches in any position, repaired as notes, and an input document or piped batch.

Satisfies R-FLEET-077 through R-FLEET-093 (one-letter switches keep their case; a shared `--help` lists commands and
switches; a clear intent is fixed and reported, only real ambiguity is an
error: switch synonyms, case-folded choices, switches in any position, repeated switches, no prefix
abbreviation), R-FLEET-151 through R-FLEET-156 (command input: `--input FILE`, `--input -`, a document path as
the first positional, a document piped on standard input under a wait, one-line file paths, every operation
checked before any runs, the order flag, document, environment, `cli.yaml`, default), owner ruling OQ-05 and
R-OUT-011 (every repair is a note with a step token, built on `input_repair`).

Unlike the old helper this one makes no argparse parser: a command is a `Command` of an `input_repair`
`CommandSpec` plus the shape of its switches, and the result is the repaired arguments with their notes.
Notes are returned, never printed; the caller puts them in its output document.
"""

from __future__ import annotations

import json
import math
import re
import selectors
import threading
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import TextIO

from . import yaml_subset
from .errors import FleetError
from .fileio import read_text
from .input_repair import MAX_CANDIDATES, MISSING, CommandSpec, Field, fold, repair, resolve_field
from .records import note

WAIT_VARIABLE = "AGENT_FLEET_CLI_STDIN_WAIT_SECONDS"
DEFAULT_WAIT_SECONDS = 2.0
INPUT_SWITCH = "--input"
CLI_FILE = "cli.yaml"
STDIN_NAME = "standard input"
_STEPS = ["case_fold", "separator_fold"]
_SHORT = re.compile(r"-[A-Za-z](=.*)?", re.DOTALL)
_SWITCH_LIKE = re.compile(r"-[A-Za-z].*", re.DOTALL)


@dataclass(frozen=True)
class Command:
    """One command: its fields and synonyms, the fields that are bare switches or repeat, and its positionals.

    `short` maps one-letter switches to fields, with the case of the letter kept, so `-e` and `-E` are two
    switches. `summary` is the line `--help` shows for the command.
    """

    spec: CommandSpec
    flags: frozenset[str] = frozenset()
    lists: frozenset[str] = frozenset()
    positionals: tuple[str, ...] = ()
    short: dict[str, str] = field(default_factory=dict)
    summary: str = ""

    def __post_init__(self) -> None:
        names = {item.name for item in self.spec.fields}
        for group in (self.flags, self.lists, self.positionals):
            if not set(group) <= names:
                raise ValueError(f"{self.spec.name}: {sorted(set(group) - names)} are not fields")
        for letter, target in self.short.items():
            if not _SHORT.fullmatch(f"-{letter}") or len(letter) != 1 or target not in names:
                raise ValueError(f"{self.spec.name}: {letter!r} must be one letter naming a field")

    def long_pairs(self, pairs: list[tuple[str, object]]) -> list[tuple[str, object]]:
        """Return the switch pairs with each short switch (`-e`) read as its field; an undeclared one stays as is."""
        return [(self.short.get(key[1], key) if len(key) == 2 and key[0] == "-" else key, value)
                for key, value in pairs]


@dataclass(frozen=True)
class Cli:
    """The commands of one tool; one command with the name `""` is a tool with no subcommands."""

    commands: tuple[Command, ...]

    @property
    def implicit(self) -> bool:
        """Whether the tool has no subcommands."""
        return len(self.commands) == 1 and not self.commands[0].spec.name

    def names(self) -> list[str]:
        """Return the command names."""
        return [command.spec.name for command in self.commands]

    def find(self, text: str) -> Command | None:
        """Return the command `text` names, ignoring case and `-` against `_`."""
        for command in self.commands:
            if fold(command.spec.name) == fold(text):
                return command
        return None

    def command_in(self, argv: list[str]) -> Command | None:
        """Return the command `argv` names: the only one of a tool with none, else the first word before `--`."""
        if self.implicit:
            return self.commands[0]
        for token in argv[:argv.index("--")] if "--" in argv else argv:
            found = None if token.startswith("-") else self.find(token)
            if found is not None:
                return found
        return None

    def is_flag(self, key: str, command: Command | None = None) -> bool:
        """Return whether `key` is a bare switch of `command`, or of any command when none is known."""
        scope = (command,) if command else self.commands
        return any(resolve_field(item.spec, key) in item.flags for item in scope)

    def is_short_flag(self, letter: str, command: Command | None = None) -> bool:
        """Return whether `letter` is a bare switch of `command`,, or of all declaring it."""
        scope = (command,) if command else self.commands
        declaring = [item for item in scope if letter in item.short]
        return bool(declaring) and all(item.short[letter] in item.flags for item in declaring)


@dataclass(frozen=True)
class Parsed:
    """One operation: its command, its repaired arguments, and a note for each repair."""

    command: str
    arguments: dict
    notes: list[dict]


@dataclass(frozen=True)
class Resolved:
    """Every operation to run, in order, and the notes of the input itself; `help` is set instead for `--help`."""

    operations: list[Parsed]
    notes: list[dict]
    help: dict | None = None


@dataclass(frozen=True)
class Carried:
    """A document a call carries: its text, where it came from, and whether it was the first positional."""

    text: str
    source: str
    positional: bool = False


def _refuse(message: str, subject: object, candidates: list | None = None, **details: object) -> FleetError:
    shown = candidates[:MAX_CANDIDATES] if candidates is not None else None
    return FleetError("input_unrecognized", message, subject=subject, candidates=shown, steps_tried=_STEPS,
                      **details)


def _key(command: Command, raw: str) -> str:
    """Return the key repair sees: a canonical field spelled with `-` is read as is, with no note."""
    plain = raw.replace("-", "_")
    return plain if plain in {item.name for item in command.spec.fields} else raw


def _store(command: Command, arguments: dict, notes: list[dict], raw: str, value: object) -> None:
    key = _key(command, raw)
    if value is None:
        arguments.setdefault(key, None)
    elif resolve_field(command.spec, key) in command.lists:
        arguments[key] = [*(arguments.get(key) or []), value]
    elif arguments.get(key) is None:
        arguments[key] = value
    elif arguments[key] == value:
        notes.append(note("dropped", switch=key, step="repeat_collapsed"))
    else:
        raise _refuse(f"{key} is given two values", key, conflict=[arguments[key], value])


def _flag_value(text: str, key: str) -> bool:
    folded = text.lower()
    if folded not in ("true", "false"):
        raise _refuse(f"{key} takes no value, or true or false", key, ["true", "false"], value=text)
    return folded == "true"


def _bundle(cli: Cli, command: Command | None, token: str) -> list[tuple[str, object]] | None:
    """Return the pairs of a bundle of bare short switches such as `-dn`, or None when any letter is not one."""
    letters = token[1:]
    if not all(cli.is_short_flag(letter, command) for letter in letters):
        return None
    return [(f"-{letter}", True) for letter in letters]


def _switch(cli: Cli, command: Command | None, token: str) -> tuple[str, bool, str, bool]:
    """Return the key, whether `=` was written, the text after it, and whether the switch is bare, of a switch token."""
    if token.startswith("--"):
        key, equals, value = token[2:].partition("=")
        return key, bool(equals), value, cli.is_flag(key, command)
    return f"-{token[1]}", token[2:3] == "=", token[3:], cli.is_short_flag(token[1], command)


def _attached(command: Command | None, token: str) -> tuple[str, str] | None:
    """Return the switch and value of a token such as `-n5` when `-n` is a declared switch that takes a value."""
    if command is None or token.startswith("--") or "=" in token or len(token) < 3:
        return None
    target = command.short.get(token[1])
    if target is None or resolve_field(command.spec, target) in command.flags:
        return None
    return f"-{token[1]}", token[2:]


def _scan(cli: Cli, argv: list[str], command: Command | None = None,
          notes: list[dict] | None = None) -> tuple[list[tuple[str, object]], list[tuple[int, str]]]:
    """Return the switches as (key, value) pairs and the positionals as (index, word), wherever they stand in `argv`.

    The switches are read by the rules of `command`, found in `argv` when it is not given: a bare switch takes no
    value and any other takes the next token. A token of a dash, a letter, and more text is a switch too: a
    bundle of bare short switches such as `-dn` is each of them, and any other, such as `-dVALUE`, is an unknown
    switch that the repair refuses or strips, never a positional. When the first letter is a declared switch that
    takes a value, the rest is that value (`-n5` is `-n 5`) and a `separator_fold` note is added to `notes`.
    """
    command = command or cli.command_in(argv)
    sink = notes if notes is not None else []
    pairs: list[tuple[str, object]] = []
    words: list[tuple[int, str]] = []
    index = 0
    while index < len(argv):
        token = argv[index]
        index += 1
        if token == "--":
            words.extend(enumerate(argv[index:], index))
            break
        if not (token.startswith("--") or _SWITCH_LIKE.fullmatch(token)):
            words.append((index - 1, token))
            continue
        folded = _attached(command, token)
        if folded is not None:
            pairs.append(folded)
            sink.append(note("repaired", switch=token, old=token, new=" ".join(folded), step="separator_fold"))
            continue
        bundled = None if token.startswith("--") or _SHORT.fullmatch(token) or "=" in token \
            else _bundle(cli, command, token)
        if bundled is not None:
            pairs.extend(bundled)
            continue
        if bundled is None and _SWITCH_LIKE.fullmatch(token) and not _SHORT.fullmatch(token):
            pairs.append((token, None))
            continue
        key, equals, value, flag = _switch(cli, command, token)
        if flag:
            pairs.append((key, _flag_value(value, key) if equals else True))
        elif equals:
            pairs.append((key, value))
        elif index < len(argv) and not argv[index].startswith("--"):
            pairs.append((key, argv[index]))
            index += 1
        else:
            pairs.append((key, None))
    return pairs, words


def _split(cli: Cli, argv: list[str], command: Command | None = None) -> tuple[list[tuple[str, object]], list[str]]:
    """Return the switches as (key, value) pairs and the positionals, wherever they stand in `argv`."""
    pairs, words = _scan(cli, argv, command)
    return pairs, [word for _, word in words]


def _command_note(given: str, command: Command) -> list[dict]:
    if given == command.spec.name:
        return []
    step = "case_fold" if given.lower() == command.spec.name else "separator_fold"
    return [note("repaired", switch="command", old=given, new=command.spec.name, step=step)]


def _locate(cli: Cli, words: list[str]) -> tuple[Command, list[str], list[dict]]:
    """Return the command, the remaining positionals, and the note of a command name that was folded."""
    if cli.implicit:
        return cli.commands[0], words, []
    if not words:
        raise _refuse("a command is required", "command", cli.names())
    command = cli.find(words[0])
    if command is None:
        raise _refuse(f"{words[0]!r} is not a command", "command", cli.names(), value=words[0])
    return command, words[1:], _command_note(words[0], command)


def _take_positionals(command: Command, arguments: dict, words: list[str], notes: list[dict]) -> None:
    for position, name in enumerate(command.positionals):
        if name in command.lists:
            for word in words[position:]:
                _store(command, arguments, notes, name, word)
            return
        if position < len(words):
            _store(command, arguments, notes, name, words[position])
    if len(words) > len(command.positionals):
        extra = words[len(command.positionals)]
        raise _refuse(f"{extra!r} is not an argument of {command.spec.name or 'the tool'}", "arguments",
                      list(command.positionals), value=extra)


def parse(cli: Cli, argv: list[str], dictionary: dict | None = None, partial: bool = False) -> Parsed:
    """Return the operation `argv` names, with every repair made and noted, or raise `input_unrecognized`.

    A `partial` parse is of a command line that only overrides a document: it fills no default and needs no key.
    """
    folds: list[dict] = []
    pairs, words = _scan(cli, argv, None, folds)
    command, rest, notes = _locate(cli, [word for _, word in words])
    notes = [*folds, *notes]
    arguments: dict = {}
    for raw, value in command.long_pairs(pairs):
        _store(command, arguments, notes, raw, value)
    _take_positionals(command, arguments, rest, notes)
    repaired = repair(command.spec, arguments, dictionary, partial)
    return Parsed(command.spec.name, repaired.arguments, [*notes, *repaired.notes])


def _wrong_type(value: object) -> bool:
    return isinstance(value, dict) or isinstance(value, list) and any(isinstance(item, dict) for item in value)


def _document_operations(cli: Cli, document: object) -> list[tuple[Command, object]]:
    """Return the (command, options) pairs of a document, or raise `input_unrecognized`."""
    entries = document if isinstance(document, list) else [document]
    pairs: list[tuple[Command, object]] = []
    for entry in entries:
        if not isinstance(entry, dict):
            raise _refuse("the input must be a mapping, or a list of mappings", "input")
        if cli.implicit:
            pairs.append((cli.commands[0], entry))
            continue
        for name, options in entry.items():
            command = cli.find(str(name))
            if command is None:
                raise _refuse(f"{name!r} is not a command", "input", cli.names(), value=name)
            pairs.append((command, options or {}))
    return pairs


def _options(command: Command, options: object) -> dict:
    if not isinstance(options, dict):
        raise _refuse(f"the options of {command.spec.name or 'the tool'} must be a mapping", "input")
    for key, value in options.items():
        if _wrong_type(value):
            raise _refuse(f"{key} has a value of the wrong type", str(key))
    return {_key(command, str(key)): value for key, value in options.items()}


def plan(cli: Cli, document: object, line: Parsed | None = None, dictionary: dict | None = None,
         switches: list[str] | None = None) -> list[Parsed]:
    """Return every operation of `document`, repaired; nothing runs when any operation has a problem.

    A parsed command line overrides the same key in each operation. When it names a command, the document is
    that command's options alone (R-FLEET-153). `switches` are command-line switches with no command named; each
    operation reads them against its own command and they win over its options.
    """
    named = None if line is None or cli.implicit else cli.find(line.command)
    if named is not None:
        pairs = [(named, entry) for entry in (document if isinstance(document, list) else [document])]
    else:
        pairs = _document_operations(cli, document)
    operations: list[Parsed] = []
    problems: list[dict] = []
    for position, (command, options) in enumerate(pairs, 1):
        try:
            repaired = repair(command.spec, _options(command, options), dictionary)
        except FleetError as error:
            problems.append({"op": f"{position} {command.spec.name}".strip(), "message": error.message,
                             "candidates": error.candidates or []})
            continue
        over = line or (_switch_arguments(cli, command, switches, dictionary) if switches else Parsed("", {}, []))
        operations.append(Parsed(command.spec.name, {**repaired.arguments, **over.arguments},
                                 [*repaired.notes, *over.notes]))
    if problems:
        raise FleetError("input_unrecognized", f"{len(problems)} operations have problems", subject="input",
                         steps_tried=_STEPS, problems=problems)
    return operations


def load_document(text: str, source: str, follow: bool = True) -> object:
    """Return the document of `text`, YAML or JSON.

    One line naming an existing file is that file's document, followed once: a file that names a file is not
    followed again, so a file that names itself is read as text and refused.
    """
    lines = text.strip().splitlines()
    if follow and len(lines) == 1 and Path(lines[0].strip()).is_file():
        return load_document(read_text(Path(lines[0].strip())), lines[0].strip(), False)
    try:
        return yaml_subset.loads(text)
    except yaml_subset.YamlError as yaml_error:
        try:
            return json.loads(text)
        except ValueError:
            raise FleetError("input_unrecognized", f"{source} is not a valid document: {yaml_error}", subject=source,
                             steps_tried=_STEPS) from yaml_error


def _number(value: object) -> float | None:
    """Return `value` as a number of seconds of zero or more, else None."""
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        return None
    try:
        seconds = float(value)
    except ValueError:
        return None
    return seconds if math.isfinite(seconds) and seconds >= 0 else None


def _file_wait(path: Path, notes: list[dict]) -> float | None:
    try:
        data = yaml_subset.loads(read_text(path))
    except (FleetError, yaml_subset.YamlError):
        notes.append(note("source_ignored", file=str(path)))
        return None
    if not isinstance(data, dict) or "stdin_wait_seconds" not in data:
        return None
    seconds = _number(data["stdin_wait_seconds"])
    if seconds is None:
        notes.append(note("source_ignored", switch="stdin_wait_seconds", file=str(path),
                          old=data["stdin_wait_seconds"]))
    return seconds


def stdin_wait_seconds(environ: Mapping[str, str], config_folder: Path | None) -> tuple[float, list[dict]]:
    """Return the wait for piped input and a note for each source that was ignored.

    The order is the environment variable, `stdin_wait_seconds` in `cli.yaml`, then 2 seconds (R-FLEET-153).
    """
    notes: list[dict] = []
    text = environ.get(WAIT_VARIABLE, "").strip()
    if text:
        seconds = _number(text)
        if seconds is not None:
            return seconds, notes
        notes.append(note("source_ignored", switch=WAIT_VARIABLE, old=text))
    path = config_folder / CLI_FILE if config_folder is not None else None
    if path is not None and path.is_file():
        seconds = _file_wait(path, notes)
        if seconds is not None:
            return seconds, notes
    return DEFAULT_WAIT_SECONDS, notes


def read_in_thread(stream: TextIO, seconds: float) -> str | None:
    """Wait for a reader thread, where `select` cannot watch the stream; a late reader is left behind."""
    holder: list[str] = []
    reader = threading.Thread(target=lambda: holder.append(stream.read()), daemon=True)
    reader.start()
    reader.join(seconds)
    return holder[0] if holder else None


def read_stdin(stream: TextIO, seconds: float | None) -> str | None:
    """Return the text on `stream`, or None for a terminal, no data within `seconds`, or whitespace only.

    `seconds` of None waits for the whole stream (`--input -`). Data already waiting is read even at 0.
    """
    if stream.isatty():
        return None
    if seconds is None:
        text: str | None = stream.read()
    else:
        try:
            with selectors.DefaultSelector() as selector:
                selector.register(stream, selectors.EVENT_READ)
                text = stream.read() if selector.select(seconds) else None
        except (OSError, ValueError):
            text = read_in_thread(stream, seconds)
    return text if text and text.strip() else None


def _strip_input(argv: list[str]) -> tuple[str | None, list[str]]:
    """Return the `--input` value, or None, and `argv` without it; a bare `--` ends the search."""
    rest: list[str] = []
    value: str | None = None
    index = 0
    while index < len(argv):
        token = argv[index]
        index += 1
        if token == "--":
            rest.extend(["--", *argv[index:]])
            break
        if token == INPUT_SWITCH and index < len(argv):
            value = argv[index]
            index += 1
        elif token.startswith(f"{INPUT_SWITCH}="):
            value = token.partition("=")[2]
        else:
            rest.append(token)
    return value, rest


def _first_is_document(cli: Cli, word: str) -> bool:
    """Whether a first positional names a document: an existing file that is not a subcommand, and only for a tool
    with subcommands or with no positional arguments (R-FLEET-152)."""
    if cli.implicit:
        return not cli.commands[0].positionals and Path(word).is_file()
    return cli.find(word) is None and Path(word).is_file()


def _without_word(cli: Cli, argv: list[str]) -> list[str]:
    """Return argv without its first positional, the one that named the document, wherever it stands."""
    first = _scan(cli, argv)[1][0][0]
    return [*argv[:first], *argv[first + 1:]]


def _override(cli: Cli, argv: list[str], dictionary: dict | None) -> tuple[Parsed | None, list[str] | None]:
    """Return what the command line overrides in a document: a parsed command line when it names a command (or
    the tool has no subcommands), else its bare switches to read against each operation's own command."""
    pairs, words = _split(cli, argv)
    if cli.implicit or words:
        return parse(cli, argv, dictionary, True), None
    return None, argv if pairs else None


def _switch_arguments(cli: Cli, command: Command, argv: list[str], dictionary: dict | None) -> Parsed:
    """Return the switches of `argv` read as overrides for `command`, with the notes of every repair."""
    arguments: dict = {}
    notes: list[dict] = []
    for raw, value in command.long_pairs(_scan(cli, argv, command, notes)[0]):
        _store(command, arguments, notes, raw, value)
    repaired = repair(command.spec, arguments, dictionary, True)
    return Parsed(command.spec.name, repaired.arguments, [*notes, *repaired.notes])


def _carried(cli: Cli, source: str | None, argv: list[str], stdin: TextIO,
             wait: Callable[[], float]) -> Carried | None:
    """Return the document this call carries, or None when it carries none."""
    if source is not None and source != "-":
        return Carried(read_text(Path(source)), source)
    words = _split(cli, argv)[1]
    if source is None and words:
        return Carried(read_text(Path(words[0])), words[0], True) if _first_is_document(cli, words[0]) else None
    text = read_stdin(stdin, None if source == "-" else wait())
    return Carried(text, STDIN_NAME) if text else None


def _switch_help(command: Command, item: Field) -> dict:
    """Return the help record of one switch of a command."""
    shorts = [f"-{letter}" for letter, target in command.short.items() if target == item.name]
    entry: dict = {"switch": "--" + item.name.replace("_", "-")}
    if shorts:
        entry["short"] = shorts[0]
    entry["takes"] = "nothing" if item.name in command.flags else "a value, repeatable" if item.name in command.lists \
        else "a value"
    if item.required:
        entry["required"] = True
    if item.allowed:
        entry["allowed"] = list(item.allowed)
    if item.default is not MISSING:
        entry["default"] = item.default
    return entry


def help_document(cli: Cli, argv: list[str]) -> dict | None:
    """Return the `--help` document of a call, or None when `--help` is not in it.

    The tool-level help lists the commands; `COMMAND --help` lists that command's switches and positionals.
    """
    before = argv[:argv.index("--")] if "--" in argv else argv
    if "--help" not in before:
        return None
    words = _split(cli, [token for token in before if token != "--help"])[1]
    if cli.implicit or not words:
        command = cli.commands[0] if cli.implicit else None
    else:
        command = cli.find(words[0])
        if command is None:
            raise _refuse(f"{words[0]!r} is not a command", "command", cli.names(), value=words[0])
    if command is None:
        return {"commands": [{"command": item.spec.name, "summary": item.summary} for item in cli.commands],
                "help": "run COMMAND --help for the switches of one command"}
    document: dict = {"command": command.spec.name, "summary": command.summary,
                      "switches": [_switch_help(command, item) for item in command.spec.fields]}
    if command.positionals:
        document["positionals"] = list(command.positionals)
    return document


def resolve(cli: Cli, argv: list[str], stdin: TextIO, environ: Mapping[str, str], config_folder: Path | None,
            dictionary: dict | None = None) -> Resolved:
    """Return the operations of one call: the command line alone, or a document, or a piped batch.

    Standard input is read without `--input` only when the command line names no operation, and only when it
    is a pipe or a file, so a command run inside a shell loop never takes the loop's input (R-FLEET-153).
    """
    shown = help_document(cli, argv)
    if shown is not None:
        return Resolved([], [], shown)
    source, rest = _strip_input(argv)
    notes: list[dict] = []

    def wait() -> float:
        seconds, found = stdin_wait_seconds(environ, config_folder)
        notes.extend(found)
        return seconds

    carried = _carried(cli, source, rest, stdin, wait)
    if carried is None:
        return Resolved([parse(cli, rest, dictionary)], notes)
    document = load_document(carried.text, carried.source)
    rest = _without_word(cli, rest) if carried.positional else rest
    line, switches = _override(cli, rest, dictionary)
    return Resolved(plan(cli, document, line, dictionary, switches), notes)


def run_batch(operations: list[Parsed], run: Callable[[Parsed], dict | None]) -> tuple[dict, int]:
    """Run the operations in order and return the result document and the exit code (R-FLEET-154).

    The first failure stops the rest, which are reported as skipped; the exit code is the failed operation's.
    """
    entries: list[dict] = []
    code = 0
    for position, operation in enumerate(operations, 1):
        label = f"{position} {operation.command}".strip()
        if code:
            entries.append({"op": label, "status": "skipped"})
            continue
        try:
            output = run(operation)
        except FleetError as error:
            code = error.exit_code
            entries.append({"op": label, "status": "failed", "reason": error.message, "exit_code": code,
                            "code": error.code})
            continue
        entry: dict = {"op": label, "status": "done"}
        if output is not None:
            entry["output"] = output
        entries.append(entry)
    return {"operations": entries}, code
