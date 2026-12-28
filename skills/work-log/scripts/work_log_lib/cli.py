"""The command line: every command's switches, and the run of one or more operations (R-FLEET-077, R-WORKLOG-005)."""

from __future__ import annotations

from collections.abc import Mapping

from agent_fleet_lib import closed_lists, exit_codes, exit_help, fleet_config, records, tolerant_cli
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
_SHORT = {"e": "search", "F": "fixed", "w": "word", "x": "line", "v": "invert", "U": "multiline", "i": "ignore_case",
          "s": "case_sensitive", "S": "smart_case"}


def _command(spec: CommandSpec, summary: str, *, flags: tuple[str, ...] = (), lists: tuple[str, ...] = (),
             positionals: tuple[str, ...] = (), short: Mapping[str, str] | None = None) -> Command:
    """Return a command with the shape of its switches; `--fleet` is a bare switch of every one."""
    return Command(spec, frozenset((*flags, "fleet")), frozenset(lists), positionals, dict(short or {}), summary)


def _spec(name: str, fields: tuple[str | Field, ...], synonyms: Mapping[str, str], *, changes: bool) -> CommandSpec:
    """Return a command's own switches and the ones that every command has."""
    declared = tuple(item if isinstance(item, Field) else Field(item) for item in (*fields, *_EVERYWHERE))
    return CommandSpec(name, declared, {"dir": "root", **synonyms}, changes)


def _reading(name: str, fields: tuple[str | Field, ...], synonyms: Mapping[str, str]) -> CommandSpec:
    return _spec(name, fields, synonyms, changes=False)


def _changing(name: str, fields: tuple[str | Field, ...], synonyms: Mapping[str, str]) -> CommandSpec:
    return _spec(name, fields, synonyms, changes=True)


def _required(*names: str) -> tuple[Field, ...]:
    return tuple(Field(name, required=True) for name in names)


def _finder(name: str, summary: str, *extra: str | Field, flags: tuple[str, ...] = ()) -> Command:
    """Return a command that picks entries by date and by the filters."""
    fields = (*_FILTERS, _ENTRY_TYPE, Field("append_type", allowed=_APPEND_TYPES), *_MATCHING, *extra)
    return _command(_reading(name, fields, _FIND), summary, flags=(*_MATCHING, *flags), lists=("repo", "search"),
                    short=_SHORT)


CLI = Cli((
    _command(_changing("add", (*_required("title"), _NEW_TYPE, *_NEW), _KIND),
             "Add an entry to today's file.", lists=("repo", "ref"), positionals=("title",)),
    _command(_changing("add-history", (*_required("date", "title"), _NEW_TYPE, "time", *_NEW), _KIND),
             "Backfill only: add what a past day's log is missing. Use add for what happens now.",
             lists=("repo", "ref"), positionals=("date", "title")),
    _command(_changing("append", (*_required("id", "text"), Field("type", allowed=_APPEND_TYPES), "agent"),
                       {**_KIND, "message": "text", "note": "text"}),
             "Add a dated note to an entry.", positionals=("id",)),
    _finder("list", "Print a summary of each matching entry.", "limit", "all", flags=("all",)),
    _command(_reading("show", (*_required("id"), "date"), _DAY), "Print one whole entry.", positionals=("id",)),
    _finder("export", "Print matching entries as Markdown.", Field("format", allowed=("markdown",))),
    _command(_changing("delete", ("id", "log", "date", "force"), _DAY),
             "Remove entries or a day for good; needs the user's approval.", flags=("log", "force"), lists=("id",),
             positionals=("id",)),
    _command(_changing("timezone", ("name", "force"), {}), "Print the log's time zone, or change it.",
             flags=("force",), positionals=("name",)),
))


def main(argv: list[str], host: Host) -> int:
    """Run the operations of one call and return the exit status."""
    status = [0]

    def command() -> dict | None:
        if argv[:2] == ["help", "exit-codes"]:
            return exit_help.help_document(*argv[2:3])
        resolved = tolerant_cli.resolve(CLI, argv, host.stdin, host.environ, fleet_config.config_folder(host.environ))
        if resolved.help is not None:
            return resolved.help
        if len(resolved.operations) == 1:
            parsed = resolved.operations[0]
            document = _run(parsed, [*resolved.notes, *parsed.notes], host)
            if document.get("errors"):
                status[0] = exit_codes.CODES["old_format"]
            if parsed.command == "export":  # its one document is Markdown
                tail = export.comment(document.get("notes", []), document.get("errors"))
                host.stdout.write(document["markdown"] + tail)
                return None
            return document
        refused: list[dict] = []

        def one(parsed: Parsed) -> dict:
            document = _run(parsed, list(parsed.notes), host)
            refused.extend(document.get("errors", []))
            return document

        document, status[0] = tolerant_cli.run_batch(resolved.operations, one)
        status[0] = status[0] or (exit_codes.CODES["old_format"] if refused else 0)
        return {**document, **({"notes": resolved.notes} if resolved.notes else {})}

    return records.run(command, host.stdout, host.stderr) or status[0]


def _run(parsed: Parsed, notes: list[dict], host: Host) -> dict:
    """Run one operation and return its document, with the notes on its input and on the files."""
    arguments = parsed.arguments
    config = arguments.get("config")
    root = place.named_root(arguments.get("root"), host.environ, host.cwd)
    if root is None:
        strict = bool(arguments.get("fleet") or host.environ.get("WORK_LOG_FLEET"))
        root = place.configured_root(config, strict, host.environ, host.cwd)
    store = Store(root, host.environ, host.clock(), localtime=host.localtime)
    commands = Commands(
        store, lambda: place.author(config, host.environ, host.cwd),
        lambda: refs.known_types(fleet_config.config_folder(host.environ), notes))
    given = {key: value for key, value in arguments.items() if value is not None}
    document = getattr(commands, parsed.command.replace("-", "_"))(given)
    found = [*notes, *store.notes]
    once = [note for number, note in enumerate(found) if note not in found[:number]]
    refused = [records.error_document(error)["error"] for error in store.refused]
    return {**document, **({"notes": once} if once else {}), **({"errors": refused} if refused else {})}
