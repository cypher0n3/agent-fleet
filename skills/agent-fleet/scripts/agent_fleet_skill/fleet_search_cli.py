"""The command line of `fleet_search.py`: search the decision logs, work logs, task boards, and inboxes together.

Satisfies R-FLEET-244 (the shared rg-style matcher, a pattern from the positional or `-e`, an invalid one refused as
a usage error that names it), R-FLEET-245 (`--source`), R-FLEET-246 (`--fleet` and `--all-fleets`), R-FLEET-247
to R-FLEET-249 (the YAML output, `--limit`, `-l`, `-c`), and docs/specs/cli-tolerance.md#fleet_searchpy (the synonyms
`--search`, `--query`, `--sources`, `--fleet-name`; a usage error carries a corrected example). The tool only reads.
"""

from __future__ import annotations

import sys
from collections.abc import Mapping
from typing import TextIO

from agent_fleet_lib import tolerant_cli
from agent_fleet_lib.errors import FleetError, UsageError, remedy
from agent_fleet_lib.input_repair import CommandSpec, Field
from agent_fleet_lib.text_matcher import Matcher, Options
from agent_fleet_lib.tolerant_cli import Command

from . import cli_run, search_hits, search_items, search_places
from .cli_run import Handled, Process
from .search_places import Place

EXAMPLE = ["fleet_search.py", "PATTERN", "--source", "decision,todos", "--limit", "10"]
FLAGS = ("fixed_strings", "ignore_case", "case_sensitive", "smart_case", "word_regexp", "line_regexp", "invert_match",
         "multiline", "all_fleets", "list", "count")
LISTS = ("regexp", "source", "fleet")
VALUES = ("pattern", "limit", "context", "config")
SHORT = {"e": "regexp", "F": "fixed_strings", "i": "ignore_case", "s": "case_sensitive", "S": "smart_case",
         "w": "word_regexp", "x": "line_regexp", "v": "invert_match", "U": "multiline", "C": "context", "l": "list",
         "c": "count"}
CASES = {"i": "ignore", "ignore_case": "ignore", "s": "sensitive", "case_sensitive": "sensitive", "S": "smart",
         "smart_case": "smart"}
SYNONYMS = {"search": "regexp", "query": "regexp", "sources": "source", "fleet_name": "fleet"}
COMMAND = Command(CommandSpec("", tuple(Field(item) for item in (*VALUES, *LISTS, *FLAGS)), SYNONYMS),
                  frozenset(FLAGS), frozenset(LISTS), ("pattern",), SHORT,
                  summary="Search the decision logs, work logs, task boards, and inboxes of a fleet together")
CLI = tolerant_cli.Cli((COMMAND,))


def _usage(message: str, subject: str) -> UsageError:
    return UsageError(message, subject=subject, remedies=[remedy("a corrected example", EXAMPLE)])


def _number(given: Mapping[str, object], key: str, least: int) -> int | None:
    """Return the whole number of a switch, or None when it is not given; a lower or unreadable one is a usage error."""
    value = given.get(key)
    if value is None:
        return None
    try:
        number = int(str(value))
    except ValueError:
        number = least - 1
    if number < least:
        raise _usage(f"--{key.replace('_', '-')} must be a whole number of {least} or more, not {value!r}", key)
    return number


def sources(given: Mapping[str, object]) -> list[str]:
    """Return the sources to search, in the order of `search_items.SOURCES`; the names are folded to lower case."""
    words = [word.strip().lower() for item in given.get("source") or [] for word in str(item).split(",")]
    words = [word for word in words if word]
    for word in words:
        if word not in search_items.SOURCES:
            raise _usage(f"{word!r} is not a source; the sources are {', '.join(search_items.SOURCES)}", "source")
    return [name for name in search_items.SOURCES if name in words or not words]


def case_mode(argv: list[str], given: Mapping[str, object]) -> str:
    """Return the case mode: the last of `-i`, `-s`, and `-S` on the command line, else the first of them in `given`.

    A bundle such as `-iw` counts for each letter; a value after `-e` or `-C` is not a switch.
    """
    mode = None
    for token in argv[:argv.index("--")] if "--" in argv else argv:
        if token.startswith("--"):
            mode = CASES.get(token[2:].replace("-", "_"), mode)
        elif token.startswith("-") and len(token) > 1 and not token[1] in "eC":
            letters = [letter for letter in token[1:] if letter in "isS"]
            mode = CASES[letters[-1]] if letters else mode
    if mode is None:
        mode = next((CASES[key] for key in ("ignore_case", "case_sensitive", "smart_case") if given.get(key)), None)
    return mode or "smart"


def matcher_of(argv: list[str], given: Mapping[str, object]) -> Matcher:
    """Return the matcher the switches ask for; no pattern, or an invalid one, is a usage error naming it."""
    first = [] if given.get("pattern") is None else [given["pattern"]]
    patterns = tuple(str(pattern) for pattern in (*first, *(given.get("regexp") or [])))
    if not patterns:
        raise _usage("give a pattern: fleet_search.py PATTERN, or -e PATTERN", "pattern")
    options = Options(patterns, bool(given.get("fixed_strings")), case_mode(argv, given),
                      bool(given.get("word_regexp")), bool(given.get("line_regexp")), bool(given.get("invert_match")),
                      bool(given.get("multiline")))
    try:
        return Matcher(options)
    except FleetError as error:
        raise _usage(error.message, str(error.subject or "pattern")) from error


def _places(given: Mapping[str, object], process: Process, problems: list[dict]) -> list[Place]:
    """Return the places to search, each work root once: the named fleets, else the current one, else the user's."""
    environ, cwd = process.environ, process.cwd
    here = search_places.current(given.get("config"), environ, cwd, problems)
    known = search_places.policy_fleets(environ)
    chosen: list[Place] = []
    if given.get("fleet"):
        for name in (str(item).lower() for item in given["fleet"]):
            if here is not None and name == here.fleet.lower():
                chosen.append(here)
            elif name in known:
                chosen.extend(search_places.named(name, environ, problems, True))
            else:
                raise search_places.unknown(name, sorted({*known, *([here.fleet] if here else [])}))
    else:
        chosen.append(here or search_places.user_place(environ, cwd))
        if given.get("all_fleets"):
            for name in (name for name in known if here is None or name != here.fleet):
                chosen.extend(search_places.named(name, environ, problems, False))
    unique: dict = {}
    for place in chosen:
        unique.setdefault(place.key, place)
    return list(unique.values())


def _items(place: Place, wanted: list[str], problems: list[dict]) -> list[search_items.Item]:
    found: list[search_items.Item] = []
    if "decision" in wanted:
        found.extend(search_items.decisions(place.decision, problems))
    if "worklog" in wanted:
        found.extend(search_items.worklog(place.worklog, problems))
    if "todos" in wanted:
        found.extend(search_items.todos(place.todos, problems))
    if "mail" in wanted:
        for agent, paths in search_places.inboxes(place, problems):
            found.extend(search_items.mail(agent, paths, problems))
    return found


def search(argv: list[str], given: Mapping[str, object], process: Process) -> dict:
    """Run one search and return its document."""
    context = _number(given, "context", 0) or 0
    limit = _number(given, "limit", 1)
    if given.get("list") and given.get("count"):
        raise _usage("-l and -c cannot be combined; give one", "count")
    matcher = matcher_of(argv, given)
    wanted = sources(given)
    problems: list[dict] = []
    places = _places(given, process, problems)
    hits = [hit for place in places for item in _items(place, wanted, problems)
            if (hit := search_hits.choose(matcher, place.fleet, item, context)) is not None]
    hits = search_hits.ranked(hits)
    fleets = list(dict.fromkeys(place.fleet for place in places))
    mode = "list" if given.get("list") else "count" if given.get("count") else "hits"
    document = {**({"problems": [item for index, item in enumerate(problems) if item not in problems[:index]]}
                   if problems else {}),
                "fleets": fleets, "sources": wanted, "patterns": list(matcher.options.patterns),
                **search_hits.body(hits, wanted, mode, limit, len(fleets))}
    shown = len(document["hits"]) if mode == "hits" else len(hits)
    document["summary"] = search_hits.summary(len(hits), shown)
    return {**document, **({"exit": "general_error"} if problems else {})}


def handler(argv: list[str]) -> cli_run.Handler:
    """Return the handler of one call; it holds `argv` since the case mode is the last of `-i`, `-s`, and `-S`."""

    def handle(operation: tolerant_cli.Parsed, process: Process, extra: list[dict]) -> Handled:
        document = search(argv, operation.arguments, process)
        notes = [*extra, *operation.notes]
        summary = document.pop("summary")
        return {**document, **({"notes": notes} if notes else {}), "summary": summary}, []

    return handle


def main(argv: list[str] | None = None, stdout: TextIO | None = None, stderr: TextIO | None = None,
         process: Process | None = None) -> int:
    """Run the command line and return the exit status."""
    words = sys.argv[1:] if argv is None else argv
    return cli_run.main(CLI, handler(words), words, stdout, stderr, process)
