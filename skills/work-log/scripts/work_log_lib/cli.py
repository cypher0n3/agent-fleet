"""The command line: every command's switches, and the run of one or more operations (R-FLEET-077, R-WORKLOG-005)."""

from __future__ import annotations

from collections.abc import Mapping

from agent_fleet_lib import closed_lists, exit_help, fleet_config, records, tolerant_cli
from agent_fleet_lib.errors import UsageError
from agent_fleet_lib.input_repair import CommandSpec, Field
from agent_fleet_lib.tolerant_cli import Cli, Command, Parsed

from . import export, place, refs
from .commands import CASES, Commands
from .host import Host
from .store import Store

_ENTRY_TYPES = closed_lists.ALL["work_log_entry_types"]
_ENTRY_TYPE = Field("type", allowed=_ENTRY_TYPES)
_NEW_TYPE = Field("type", allowed=_ENTRY_TYPES, required=True)
_APPEND_TYPES = closed_lists.ALL["work_log_append_types"]
_EVERYWHERE = ("root", "config", "fleet")
_NEW = ("body", "task", "repo", "ref", "key", "agent")
_FILTERS = ("date", "from", "to", "agent", "task", "repo", "search")
_MATCHING = ("fixed", "word", "line", "invert", "multiline", *CASES)
_KIND = {"kind": "type"}
_DAY = {"day": "date"}
_FIND = {**_KIND, **_DAY, "append_kind": "append_type", "query": "search", "regexp": "search", "since": "from",
         "until": "to"}
_SHORT = {"-e": "search", "-F": "fixed", "-w": "word", "-x": "line", "-v": "invert", "-U": "multiline",
          "-i": "ignore-case", "-s": "case-sensitive", "-S": "smart-case"}


def _command(name: str, fields: tuple[str | Field, ...], synonyms: Mapping[str, str], *, changes: bool = False,
             flags: tuple[str, ...] = (), lists: tuple[str, ...] = (), positionals: tuple[str, ...] = ()) -> Command:
    """Return a command with its own switches and the ones that every command has."""
    declared = tuple(item if isinstance(item, Field) else Field(item) for item in (*fields, *_EVERYWHERE))
    spec = CommandSpec(name=name, fields=declared, synonyms={"dir": "root", **synonyms}, changes=changes)
    return Command(spec, flags=frozenset((*flags, "fleet")), lists=frozenset(lists), positionals=positionals)


def _required(*names: str) -> tuple[Field, ...]:
    return tuple(Field(name, required=True) for name in names)


def _finder(name: str, *extra: str | Field, flags: tuple[str, ...] = ()) -> Command:
    """Return a command that picks entries by date and by the filters."""
    return _command(name, (*_FILTERS, _ENTRY_TYPE, Field("append_type", allowed=_APPEND_TYPES), *_MATCHING, *extra),
                    _FIND, flags=(*_MATCHING, *flags), lists=("repo", "search"))


CLI = Cli((
    _command("add", (*_required("title"), _NEW_TYPE, *_NEW), _KIND, changes=True, lists=("repo", "ref"),
             positionals=("title",)),
    _command("add-history", (*_required("date", "title"), _NEW_TYPE, "time", *_NEW), _KIND, changes=True,
             lists=("repo", "ref"), positionals=("date", "title")),
    _command("append", (*_required("id", "text"), Field("type", allowed=_APPEND_TYPES), "agent"),
             {**_KIND, "message": "text", "note": "text"}, changes=True, positionals=("id",)),
    _finder("list", "limit", "all", flags=("all",)),
    _command("show", (*_required("id"), "date"), _DAY, positionals=("id",)),
    _finder("export", Field("format", allowed=("markdown",))),
    _command("delete", ("id", "log", "date", "force"), _DAY, changes=True, flags=("log", "force"), lists=("id",),
             positionals=("id",)),
    _command("timezone", ("name", "force"), {}, changes=True, flags=("force",), positionals=("name",)),
))


def main(argv: list[str], host: Host) -> int:
    """Run the operations of one call and return the exit status."""
    status = [0]

    def command() -> dict | None:
        if "--help" in argv or argv[:1] in (["help"], ["-h"]):
            return _help([word for word in argv if word not in ("help", "--help", "-h")])
        resolved = tolerant_cli.resolve(CLI, _long_switches(argv), host.stdin, host.environ,
                                        fleet_config.config_folder(host.environ))
        if len(resolved.operations) == 1:
            parsed = resolved.operations[0]
            document = _run(parsed, [*resolved.notes, *parsed.notes], host)
            if parsed.command == "export":  # its one document is Markdown
                host.stdout.write(document["markdown"] + export.comment(document.get("notes", [])))
                return None
            return document
        document, status[0] = tolerant_cli.run_batch(
            resolved.operations, lambda parsed: _run(parsed, list(parsed.notes), host))
        return {**document, **({"notes": resolved.notes} if resolved.notes else {})}

    return records.run(command, host.stdout, host.stderr) or status[0]


def _long_switches(argv: list[str]) -> list[str]:
    """Spell out the matcher's one-letter switches of list and export, but not a value that looks like one."""
    if not {"list", "export"} & set(argv):
        return argv
    found: list[str] = []
    value = False
    for index, word in enumerate(argv):
        if word == "--":
            return [*found, *argv[index:]]
        found.append(f"--{_SHORT[word]}" if word in _SHORT and not value else word)
        key = found[-1]
        value = not value and key.startswith("--") and "=" not in key and not CLI.is_flag(key[2:])
    return found


def _help(words: list[str]) -> dict:
    """Return the exit codes, or the switches of one command or of every command."""
    if words[:1] == ["exit-codes"]:
        return exit_help.help_document(*words[1:2])
    chosen = [command for command in CLI.commands if not words or command.spec.name == words[0]]
    if not chosen:
        raise UsageError(f"{words[0]!r} is not a command; the commands are {', '.join(CLI.names())}.", words[0])
    return {"commands": [_describe(command) for command in chosen],
            "input": "--input FILE, or a document on standard input: a list of {command: {switch: value}}"}


def _describe(command: Command) -> dict:
    """Return what one command takes."""
    fields = {item.name: item for item in command.spec.fields}
    return {"command": command.spec.name, "arguments": list(command.positionals), "switches": [
        {"switch": f"--{name.replace('_', '-')}", **({"values": list(item.allowed)} if item.allowed else {}),
         **({"required": True} if item.required else {}), **({"repeats": True} if name in command.lists else {}),
         **({"takes_value": False} if name in command.flags else {})}
        for name, item in fields.items() if name not in command.positionals]}


def _run(parsed: Parsed, notes: list[dict], host: Host) -> dict:
    """Run one operation and return its document, with the notes on its input and on the files."""
    arguments = parsed.arguments
    config = arguments.get("config")
    root = place.named_root(arguments.get("root"), host.environ, host.cwd)
    if root is None:
        strict = bool(arguments.get("fleet") or host.environ.get("WORK_LOG_FLEET"))
        root = place.configured_root(config, strict, host.environ, host.cwd)
    store = Store(root, host.environ, host.clock, localtime=host.localtime)
    commands = Commands(
        store, lambda: place.author(config, host.environ, host.cwd),
        lambda: refs.known_kinds(fleet_config.config_folder(host.environ), notes))
    given = {key: value for key, value in arguments.items() if value is not None}
    document = getattr(commands, parsed.command.replace("-", "_"))(given)
    found = [*notes, *store.notes]
    return {**document, **({"notes": found} if found else {})}
