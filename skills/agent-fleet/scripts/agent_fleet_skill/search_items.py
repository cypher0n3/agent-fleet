"""The items of the four sources that `fleet_search.py` searches, each with its parts, date, and card.

Satisfies R-FLEET-245 (decision logs, work logs, task boards, and inboxes, every card, day, task, and message,
and never the `dead/` folder of an inbox), R-FLEET-247 (the tier of each part and the whole card), and the
"Items and Their Parts" section of docs/specs/fleet-search.md.

Every reader only reads. An absent file has no items; a file that cannot be read or parsed is a problem record
and the search goes on without it.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from agent_fleet_lib import file_check, time_forms, yaml_subset
from agent_fleet_lib.errors import FleetError
from agent_fleet_lib.fileio import read_text

from . import inbox
from .monitor_state import plain

TITLE, DESCRIPTION, BODY = 0, 1, 2
SOURCES = ("decision", "worklog", "todos", "mail")
OPEN_CARDS = ("open", "interim", "deferred")
CLOSED_TASKS = ("done", "cancelled")
_MONTH = re.compile(r"\d{4}-\d{2}-([a-z0-9]+)")
_DAY = re.compile(r"\d{4}-\d{2}-\d{2}\.yaml")


@dataclass(frozen=True)
class Part:
    """One text of an item, named by its field, in a tier."""

    field: str
    text: str
    tier: int


@dataclass(frozen=True)
class State:
    """The latest time of an item, None when it has none, and whether the item is still open."""

    moment: datetime | None
    open: bool


@dataclass
class Item:
    """One searchable item: where it is, its parts, its state, its stored card, and `parent` or `inbox`."""

    source: str
    file: Path
    id: str
    parts: list[Part]
    state: State
    card: dict
    extra: dict = field(default_factory=dict)


def problem(path: Path | str, code: str, message: str) -> dict:
    """Return the record of a file that could not be read."""
    return {"file": str(path), "code": code, "message": message}


def _text(value: object) -> str | None:
    if isinstance(value, str):
        return value
    return str(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def _add(parts: list[Part], name: str, value: object, tier: int) -> None:
    text = _text(value)
    if text:
        parts.append(Part(name, text, tier))


def _mapping(value: object) -> dict:
    return value if isinstance(value, dict) else {}


def _mappings(value: object) -> list[dict]:
    return [item for item in value if isinstance(item, dict)] if isinstance(value, list) else []


def moment(value: object) -> datetime | None:
    """Return the instant a stored time names, or None when it is not a readable time."""
    if not isinstance(value, str):
        return None
    try:
        return time_forms.parse(value)
    except FleetError:
        return None


def latest(*values: object) -> datetime | None:
    """Return the latest instant among the readable times in `values`, or None when there is none."""
    found = [item for item in (moment(value) for value in values) if item is not None]
    return max(found) if found else None


def document(path: Path, kind: str, problems: list[dict]) -> dict | None:
    """Return the mapping in the file, or None when it is absent, or when it is a problem, which is recorded."""
    if not path.exists():
        return None
    try:
        text = read_text(path)
        file_check.check_text(text, path, kind)
        data = yaml_subset.loads(text)
    except FleetError as error:
        problems.append(problem(path, error.code, error.message))
        return None
    except yaml_subset.YamlError as error:
        problems.append(problem(path, "yaml_invalid", f"{path}: {error}"))
        return None
    return data


def _list(data: dict, key: str, path: Path, problems: list[dict]) -> list[dict]:
    """Return the mappings of the list `key`; anything else in it, or the key not being a list, is a problem."""
    value = data.get(key, [])
    if not isinstance(value, list):
        problems.append(problem(path, "file_invalid", f"{path}: {key} is not a list"))
        return []
    for index, item in enumerate(value, 1):
        if not isinstance(item, dict):
            problems.append(problem(path, "file_invalid", f"{path}: item {index} of {key} is not a mapping"))
    return _mappings(value)


def card_item(path: Path, card: dict) -> Item | None:
    """Return the item of a decision card, or None when it has no letter."""
    letter = _text(card.get("letter"))
    if letter is None:
        return None
    parts: list[Part] = []
    _add(parts, "key", card.get("key"), TITLE)
    _add(parts, "question", card.get("question"), DESCRIPTION)
    _add(parts, "context", card.get("context"), DESCRIPTION)
    for option in _mappings(card.get("options")):
        _add(parts, f"options.{option.get('id')}", option.get("text"), DESCRIPTION)
    _add(parts, "answer.note", _mapping(card.get("answer")).get("note"), BODY)
    settled = _mapping(card.get("answer")).get("at") or _mapping(card.get("closed")).get("at")
    return Item("decision", path, letter, parts,
                State(latest(settled or card.get("created")), card.get("status") in OPEN_CARDS), plain(card))


def decisions(path: Path, problems: list[dict]) -> list[Item]:
    """Return the items of a decision log: every card, archived and closed ones too."""
    data = document(path, "agent-fleet-decision-log", problems)
    if data is None:
        return []
    found = [card_item(path, card) for card in _list(data, "cards", path, problems)]
    if None in found:
        problems.append(problem(path, "file_invalid", f"{path}: a card has no letter"))
    return [item for item in found if item is not None]


def entry_item(path: Path, code: str, entry: dict) -> Item | None:
    """Return the item of a work log entry, or None when it has no number."""
    number = _text(entry.get("id"))
    if number is None:
        return None
    parts: list[Part] = []
    _add(parts, "title", entry.get("title"), TITLE)
    _add(parts, "body", entry.get("body"), BODY)
    appends = _mappings(entry.get("appends"))
    for index, append in enumerate(appends, 1):
        _add(parts, f"appends.{index}.text", append.get("text"), BODY)
    return Item("worklog", path, f"{path.stem}@{code}:{number}", parts,
                State(latest(entry.get("created"), *(append.get("at") for append in appends)), False), plain(entry))


def _day(path: Path, code: str, problems: list[dict]) -> list[Item]:
    """Return the items of one day file; an entry with no number is a problem."""
    data = document(path, "agent-fleet-work-log-day", problems)
    found = [entry_item(path, code, entry) for entry in _list(data or {}, "entries", path, problems)]
    if None in found:
        problems.append(problem(path, "file_invalid", f"{path}: an entry has no id"))
    return [item for item in found if item is not None]


def worklog(root: Path, problems: list[dict]) -> list[Item]:
    """Return the items of a work log: every entry of every day file under `<root>/YYYY-MM-<code>/`."""
    found: list[Item] = []
    for folder in sorted(root.iterdir()) if root.is_dir() else []:
        month = _MONTH.fullmatch(folder.name)
        if month is not None and folder.is_dir():
            for path in sorted(folder.iterdir()):
                if _DAY.fullmatch(path.name):
                    found.extend(_day(path, month.group(1), problems))
    return found


def task_item(path: Path, task: dict, parent: str | None) -> Item | None:
    """Return the item of a task without its subtasks, or None when it has no id."""
    task_id = _text(task.get("id"))
    if task_id is None:
        return None
    parts: list[Part] = []
    _add(parts, "id", task_id, TITLE)
    _add(parts, "title", task.get("title"), TITLE)
    _add(parts, "description", task.get("description"), DESCRIPTION)
    for index, ref in enumerate(_mappings(task.get("refs")), 1):
        _add(parts, f"refs.{index}.id", ref.get("id"), DESCRIPTION)
    history = (step.get("at") for step in _mappings(task.get("status_history")))
    card = plain({key: value for key, value in task.items() if key != "subtasks"})
    state = State(latest(task.get("created"), task.get("completed"), *history), task.get("status") not in CLOSED_TASKS)
    return Item("todos", path, task_id, parts, state, card, {"parent": parent} if parent else {})


def _tasks(path: Path, tasks: list[dict], parent: str | None, problems: list[dict]) -> list[Item]:
    found: list[Item] = []
    for task in tasks:
        item = task_item(path, task, parent)
        if item is None:
            problems.append(problem(path, "file_invalid", f"{path}: a task has no id"))
            continue
        found.append(item)
        found.extend(_tasks(path, _list(task, "subtasks", path, problems), item.id, problems))
    return found


def todos(path: Path, problems: list[dict]) -> list[Item]:
    """Return the items of a task board: every task and subtask, done and cancelled ones too."""
    data = document(path, "agent-fleet-todo", problems)
    return [] if data is None else _tasks(path, _list(data, "todos", path, problems), None, problems)


def _files(folder: Path) -> list[Path]:
    if not folder.is_dir():
        return []
    return sorted(path for path in folder.iterdir() if path.is_file() and not path.name.startswith("."))


def message_item(agent: str, message: inbox.Item) -> Item:
    """Return the item of an inbox message: its listing and its text are the card."""
    parts: list[Part] = []
    _add(parts, "subject", message.front.get("subject"), TITLE)
    _add(parts, "from", message.front.get("from"), DESCRIPTION)
    _add(parts, "text", message.body, BODY)
    card = {**plain(message.fields()), "text": message.body}
    return Item("mail", message.path, f"{agent}/{message.id}", parts,
                State(latest(message.front.get("sent")), message.unread), card, {"inbox": agent})


def mail(agent: str, paths: inbox.Paths, problems: list[dict]) -> list[Item]:
    """Return the items of one inbox: the unread messages and those in `read/`, and never `dead/`."""
    found: list[Item] = []
    for folder, unread in ((paths.inbox, True), (paths.read, False)):
        for path in _files(folder):
            try:
                found.append(message_item(agent, inbox.read_item(path, unread)))
            except FleetError as error:
                problems.append(problem(path, error.code, error.message))
    return found
