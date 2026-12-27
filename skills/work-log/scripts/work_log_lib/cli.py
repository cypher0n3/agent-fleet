"""The command line: every command's switches, and the run of one or more operations (R-FLEET-077, R-WORKLOG-005)."""

from __future__ import annotations

from collections.abc import Mapping

from agent_fleet_lib import assets, caller, fleet_config, records, tolerant_cli
from agent_fleet_lib.errors import FleetError
from agent_fleet_lib.input_repair import CommandSpec, Field
from agent_fleet_lib.tolerant_cli import Cli, Command, Parsed

from . import place, refs
from .commands import CASES, Commands
from .host import Host
from .store import Store

_LISTS = assets.load_asset("closed-lists")
_ENTRY_TYPE = Field("type", allowed=tuple(_LISTS["work_log_entry_types"]))
_NEW_TYPE = Field("type", allowed=tuple(_LISTS["work_log_entry_types"]), required=True)
_APPEND_TYPES = tuple(_LISTS["work_log_append_types"])
_EVERYWHERE = ("root", "config", "fleet")
_NEW = ("body", "task", "repo", "ref", "key", "agent")
_FILTERS = ("date", "from", "to", "agent", "task", "repo", "search")
_MATCHING = ("fixed", "word", "line", "invert", "multiline", *CASES)
_KIND = {"kind": "type"}
_DAY = {"day": "date"}
_FIND = {**_KIND, **_DAY, "append_kind": "append_type", "query": "search", "regexp": "search", "since": "from",
         "until": "to", "e": "search", "F": "fixed", "w": "word", "x": "line", "v": "invert", "U": "multiline",
         "i": "ignore_case", "s": "case_sensitive", "S": "smart_case"}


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
        resolved = tolerant_cli.resolve(CLI, argv, host.stdin, host.environ, fleet_config.config_folder(host.environ))
        if len(resolved.operations) == 1:
            parsed = resolved.operations[0]
            document = _run(parsed, [*resolved.notes, *parsed.notes], host)
            if parsed.command == "export":  # its one document is Markdown
                host.stdout.write(document["markdown"])
                return None
            return document
        document, status[0] = tolerant_cli.run_batch(
            resolved.operations, lambda parsed: _run(parsed, list(parsed.notes), host))
        return {**document, **({"notes": resolved.notes} if resolved.notes else {})}

    return records.run(command, host.stdout, host.stderr) or status[0]


def _run(parsed: Parsed, notes: list[dict], host: Host) -> dict:
    """Run one operation and return its document, with the notes on its input and on the files."""
    arguments = parsed.arguments
    folder = fleet_config.config_folder(host.environ)

    def config() -> fleet_config.FleetConfig:
        return fleet_config.load(arguments.get("config"), host.environ, host.cwd)

    def author() -> str | None:
        try:
            return caller.identify(config(), host.cwd).address
        except FleetError as error:
            if error.code != "caller_unknown":
                raise
            return None

    root = place.named_root(arguments.get("root"), host.environ, host.cwd)
    if root is None:
        strict = bool(arguments.get("fleet") or host.environ.get("WORK_LOG_FLEET"))
        root = place.configured_root(config(), strict, host.environ, host.home)
    store = Store(root, host.environ, host.clock, localtime=host.localtime)
    commands = Commands(store, author, lambda: refs.known_kinds(folder, notes))
    given = {key: value for key, value in arguments.items() if value is not None}
    document = getattr(commands, parsed.command.replace("-", "_"))(given)
    found = [*notes, *store.notes]
    return {**document, **({"notes": found} if found else {})}
