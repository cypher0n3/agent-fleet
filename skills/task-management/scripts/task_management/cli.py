"""The command line of `todos.py`: the commands' fields, repaired by the shared tolerant command line, and dispatch.

Satisfies R-TODOS-001 (the thirteen commands), R-TODOS-002 (`--file`, else `TODOS_FILE`, else `todos.yaml`),
R-TODOS-004 to R-TODOS-006 (exit codes come from the shared table), R-OUT-001 and R-OUT-002 (one YAML document; no
JSON mode), R-OUT-008 (an error is a record), OQ-05 (each argument is repaired by case, separator, synonym, and alias
before any refusal, and each repair is a note), R-FLEET-151 to R-FLEET-155 (`--input`, a document, a batch).
The tolerant command line itself is `agent_fleet_lib.tolerant_cli`; this module only declares the commands.
"""

from __future__ import annotations

import os
import sys
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import TextIO

from agent_fleet_lib import fleet_config, identity, records, tolerant_cli
from agent_fleet_lib.input_repair import CommandSpec, Field, fold

from . import commands, config_command, queries, seams
from .session import Caller, Session, board_path
from .vocabulary import PRIORITIES, STATUSES, TRACKER_TYPES

SKILLS_ROOT = Path(__file__).resolve().parents[3]
ENUMS = {"status": (STATUSES, "task_status"), "priority": (PRIORITIES, "task_priority"),
         "kind": (("all", "human", "agent", "unassigned"), None), "type": (TRACKER_TYPES, None)}
EXACT = frozenset(("task_id", "id", "parent", "new_id", "assignee", "add_depends_on", "remove_depends_on"))
LIST_KEYS = ("depends_on", "tags", "repos", "acceptance_criteria")
STATUS_KEYS = ("status", "blocked_reason", "reason", "superseded_by", "duplicate_of", "at")
FIELD_KEYS = (*STATUS_KEYS, "description", "priority", "due", "assignee", "assignee_type")
FIELD_FLAGS = ("requires_human_review", "no_requires_human_review", "lands_together", "no_lands_together")
ADD_LISTS = tuple(f"add_{key}" for key in LIST_KEYS) + ("add_ref", "add_file")
UPDATE_LISTS = (*ADD_LISTS, *(f"remove_{key}" for key in LIST_KEYS), "remove_ref", "remove_file", "file_op",
                "file_reason", "file_renamed_to")
UPDATE_FLAGS = (*FIELD_FLAGS, "reopen", "clear_priority", "clear_assignee", "clear_refs", "clear_files",
                *(f"clear_{key}" for key in LIST_KEYS))
MATCHER_FLAGS = ("fixed_strings", "ignore_case", "case_sensitive", "smart_case", "word_regexp", "line_regexp",
                 "invert_match", "multiline")
SYNONYMS = {"state": "status", "path": "file", "desc": "description", "dependencies": "add_depends_on",
            "depends_on": "add_depends_on", "depends": "add_depends_on", "tags": "add_tags", "labels": "add_tags",
            "repos": "add_repos", "criteria": "add_acceptance_criteria",
            "acceptance_criteria": "add_acceptance_criteria", "ref": "add_ref", "refs": "add_ref",
            "files": "add_file", "regexp": "search", "ref_kind": "ref_type",
            "remove_ref_kind": "remove_ref_type"}
LIST_SYNONYMS = {"tags": "tag", "labels": "tag", "repos": "repo", "refs": "ref"}
COMMON = ("file", "as")
MUTATING = ("init", "add", "update", "done", "start", "remove", "move", "clean", "meta", "config")
DRY_RUN = ("add", "update", "done", "start", "remove", "move", "clean")


SUMMARIES = {
    "init": "create an empty task file", "list": "list the open tasks, or those a filter selects",
    "show": "show one task with its subtasks, links, and derived fields", "add": "add a task or a subtask",
    "update": "change a task: fields, lists, assignee, refs, status", "done": "mark a task done",
    "start": "start a task, and claim it in a fleet", "remove": "remove a task",
    "move": "move a task under another task, or to the top", "clean": "remove the finished tasks",
    "meta": "show or change the file's title and creation time", "refs": "list the refs in use, or one ref's rollup",
    "config": "show or change the ref kinds and trackers",
}
MATCHER_SHORT = {"e": "search", "F": "fixed_strings", "i": "ignore_case", "s": "case_sensitive",
                 "S": "smart_case", "w": "word_regexp", "x": "line_regexp", "v": "invert_match", "U": "multiline"}


def _command(name: str, keys: Sequence[str], flags: Sequence[str] = (), lists: Sequence[str] = (),
             positionals: Sequence[str] = (), synonyms: Mapping[str, str] | None = None,
             short: Mapping[str, str] | None = None) -> tolerant_cli.Command:
    every = (*COMMON, *keys, *flags, *lists, *positionals, *(("dry_run",) if name in DRY_RUN else ()))
    needed = [key for key in positionals if key not in ("kind", "spec")]
    fields = tuple(Field(key, *ENUMS.get(key, (None, None)), required=key in needed, exact=key in EXACT)
                   for key in dict.fromkeys(every))
    names = {item.name for item in fields}
    wanted = {key: value for key, value in (synonyms or SYNONYMS).items() if value in names}
    return tolerant_cli.Command(
        CommandSpec(name, fields, wanted, changes=name in MUTATING),
        frozenset((*flags, *(("dry_run",) if name in DRY_RUN else ()))), frozenset(lists), tuple(positionals),
        dict(short or {}), SUMMARIES[name])


def build_cli() -> tolerant_cli.Cli:
    """Return the thirteen commands of `todos.py` with their fields, flags, repeatable switches, and positionals."""
    by_id = ("task_id",)
    return tolerant_cli.Cli((
        _command("init", ("title",)),
        _command("list", ("kind", "status", "priority"), ("any", "all", "ready", *MATCHER_FLAGS),
                 ("tag", "repo", "ref", "search"), ("kind",),
                 {**LIST_SYNONYMS, "state": "status", "path": "file", "regexp": "search"}, MATCHER_SHORT),
        _command("show", (), (), (), by_id),
        _command("add", ("id", "parent", *FIELD_KEYS), FIELD_FLAGS, ADD_LISTS, ("title",)),
        _command("update", ("title", "created", "new_id", *FIELD_KEYS), UPDATE_FLAGS, UPDATE_LISTS, by_id),
        _command("done", ("at",), (), (), by_id),
        _command("start", ("at",), (), (), by_id),
        _command("remove", (), ("recursive",), (), by_id),
        _command("move", ("parent",), ("root",), (), by_id),
        _command("clean", ()),
        _command("meta", ("title", "created"), ("show",)),
        _command("refs", (), ("all",), (), ("spec",)),
        _command("config", ("tracker", "type", "url"), ("user",), ("ref_type", "remove_ref_type", "remove_tracker")),
    ))


CLI = build_cli()
HANDLERS: dict[str, Callable[[Session, dict], dict]] = {
    "init": commands.init, "list": queries.list_tasks, "show": queries.show, "add": commands.add,
    "update": commands.update, "remove": commands.remove, "move": commands.move, "clean": commands.clean,
    "meta": commands.meta, "refs": queries.refs_command, "config": config_command.config,
    "done": lambda session, args: commands.update(session, {**args, "status": "done"}),
    "start": lambda session, args: commands.update(session, {**args, "status": "in_progress"}),
}


def _repeatable_names(command: tolerant_cli.Command) -> set[str]:
    """Return every spelling, folded, that names a repeatable switch of the command, synonyms included."""
    names = {name for name in command.lists if name not in command.positionals}
    names |= {key for key, target in command.spec.synonyms.items() if target in names}
    return {fold(name) for name in names}


def spread_values(line: list[str]) -> list[str]:
    """Turn `--tags a b` into `--tags a --tags b`: the words after a repeatable switch are its values."""
    named = next((CLI.find(word) for word in line if not word.startswith("--")), None)
    if named is None:
        return line
    names = _repeatable_names(named)
    spread: list[str] = []
    current: str | None = None
    for word in line:
        if word.startswith("--"):
            current = word if "=" not in word and fold(word[2:]) in names else None
            spread.append(word)
        elif current is not None and spread[-1] != current:
            spread.extend([current, word])
        else:
            spread.append(word)
    return spread


def run_operation(operation: tolerant_cli.Parsed, extra_notes: list[dict], environment: Mapping[str, str],
                  skills_root: Path, hooks: dict) -> dict:
    """Run one parsed operation against a new session; the operation's repair notes lead its output's notes."""
    arguments = operation.arguments
    cwd = hooks.pop("cwd", None) or Path.cwd()
    source = seams.type_source(skills_root)
    notes = [*extra_notes, *operation.notes]
    actor = seams.caller_record(arguments.get("as"), environment, cwd, lambda: identity.agent_types(source), notes)
    caller = Caller(actor, seams.lane_of(actor, environment, cwd)) if actor else None
    session = Session(board_path(arguments.get("file"), environment), caller, environment, type_source=source, **hooks)
    session.notes.extend(notes)
    return HANDLERS[operation.command](session, arguments)


def main(argv: Sequence[str] | None = None, stdout: TextIO | None = None, stderr: TextIO | None = None,
         environment: Mapping[str, str] | None = None, skills_root: Path = SKILLS_ROOT, stdin: TextIO | None = None,
         **hooks: object) -> int:
    """Run `todos.py`; print one YAML document and return the exit status."""
    line = list(sys.argv[1:] if argv is None else argv)
    environ = os.environ if environment is None else environment
    status = [0]

    def command() -> dict:
        folder = fleet_config.config_folder(environ)
        resolved = tolerant_cli.resolve(CLI, spread_values(line or ["--help"]), stdin or sys.stdin, environ, folder)
        if resolved.help is not None:
            return resolved.help

        def run(operation: tolerant_cli.Parsed) -> dict:
            return run_operation(operation, resolved.notes, environ, skills_root, dict(hooks))

        if len(resolved.operations) == 1:
            return run(resolved.operations[0])
        document, status[0] = tolerant_cli.run_batch(resolved.operations, run)
        return document

    code = records.run(command, stdout or sys.stdout, stderr or sys.stderr)
    return code or status[0]
