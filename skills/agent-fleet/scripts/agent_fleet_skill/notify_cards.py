"""The card of an agent note: its key, its content checks, its text, how it is written, and how it is read back.

Satisfies docs/specs/fleet-notifications.md#sending-a-note (the card is a `question` card with owner `operator`;
its key is `note:<fleet>:<sender>:<stamp>`; the card is written first and holds the full title, body, link, level,
and sender), #note-content (limits and sanitizing: the title has control characters replaced by spaces, the body
keeps its breaks, a link is an existing local path made a `file://` URL or an `https://` URL; nothing is truncated),
and the rule that a card whose key does not end in a stamp, whose level is not `urgent` or `fyi`, or whose `created`
is not a timestamp is not read as a note.

The card is written through `decision_log.py`, so this module holds no card format of its own.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from agent_fleet_lib import time_forms
from agent_fleet_lib.errors import FleetError, UsageError

from .notify_notes import Config, Facts

LEVELS = ("urgent", "fyi")
LINK_MAX = 1000
_KEY = re.compile(r"note:[^:\s]+:(?P<sender>[A-Za-z0-9_.-]+):(?P<stamp>\d{8}T\d{12}[+-]\d{4})")
_CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f]")
_BODY_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]")
RunLog = Callable[[list[str]], tuple[int, str]]


def sender_slug(name: str) -> str:
    """Return the sender's name with each run of characters outside `[A-Za-z0-9_.-]` replaced by `-`."""
    return re.sub(r"[^A-Za-z0-9_.-]+", "-", name)


def stamp(moment: datetime) -> str:
    """Return the local send time as a compact time with microseconds and offset, `20261227T150405123456-0500`."""
    return moment.astimezone().strftime("%Y%m%dT%H%M%S%f%z")


def note_key(fleet: str, sender: str, moment: datetime) -> str:
    """Return the card key `note:<fleet>:<sender>:<stamp>`."""
    return f"note:{fleet}:{sender_slug(sender)}:{stamp(moment)}"


def _clean(value: object) -> str:
    return str(value).replace("\r\n", "\n").replace("\r", "\n")


def check_content(config: Config, fields: dict, exists: Callable[[str], bool]) -> dict:
    """Return `title`, `body`, and `link` ready to write, or raise a usage error naming the limit that was broken.

    The title and body are sanitized and trimmed first, and each limit applies to the text as it is shown.
    """
    title = _CONTROL.sub(" ", _clean(fields.get("title") or "")).strip()
    body = _BODY_CONTROL.sub("", _clean(fields.get("body") or "")).strip()
    for name, text, limit in (("title", title, config.title_max), ("body", body, config.body_max)):
        if not text:
            raise UsageError(f"the {name} is empty", subject=name)
        if len(text) > limit:
            raise UsageError(f"the {name} is {len(text)} characters; the limit is {limit}", subject=name)
    link = fields.get("link")
    return {"title": title, "body": body, "link": None if link in (None, "") else link_url(str(link), exists)}


def link_url(link: str, exists: Callable[[str], bool]) -> str:
    """Return an existing local path as an absolute `file://` URL, or an `https://` URL as it is; refuse the rest."""
    text = _CONTROL.sub(" ", link).strip()
    if len(text) > LINK_MAX:
        raise UsageError(f"the link is {len(text)} characters; the limit is {LINK_MAX}", subject="link")
    if text.startswith("https://") and len(text) > len("https://"):
        return text
    if text and exists(text):
        return Path(text).absolute().as_uri()
    raise UsageError("the link is neither an existing local path nor an https:// URL", subject="link")


def context(body: str, level: str, link: str | None, captain_line: str | None) -> str:
    """Return the card's context: the body, a blank line, `Level:`, `Link:` when given, and a coder's captain line."""
    lines = [body, "", f"Level: {level}"]
    if link:
        lines.append(f"Link: {link}")
    if captain_line:
        lines.append(captain_line)
    return "\n".join(lines)


def notice_body(body: str, captain_line: str | None, held_line: str | None, link: str | None) -> str:
    """Return the notification's body: the body, the captain line, the held line, then the link on its own line."""
    return "\n".join(part for part in (body, captain_line, held_line, link) if part)


@dataclass(frozen=True)
class Card:
    """The card to write: where it goes, its key, its question, its context, and who asked."""

    fleet: str
    key: str
    question: str
    context: str
    requester: str


class DecisionLog:
    """Write cards through `decision_log.py`, creating the fleet's log with `init --fleet` when it is missing."""

    def __init__(self, run: RunLog) -> None:
        self.run = run

    def write(self, card: Card) -> None:
        """Add the card; an error from the tool is raised as `card_failed`."""
        add = ["decision_log.py", "add", card.question, "--type", "question", "--owner", "operator", "--context",
               card.context, "--requester", card.requester, "--key", card.key, "--fleet", card.fleet]
        status, text = self.run(add)
        if not status:
            return
        status, text = self.run(["decision_log.py", "init", "--fleet", card.fleet])
        if not status:
            status, text = self.run(add)
        if status:
            raise FleetError("card_failed", f"the card was not written: {text.strip() or status}", subject=card.key)


def facts_of(card: dict) -> Facts | None:
    """Return the facts of a card read as a note, or None for a card that is not one (never an error)."""
    found = _KEY.fullmatch(str(card.get("key", "")))
    level = str(card.get("level", ""))
    if found is None or level not in LEVELS:
        return None
    try:
        created = time_forms.parse(str(card.get("created", "")))
    except FleetError:
        return None
    return Facts(str(card["key"]), level, str(card.get("sender") or found.group("sender")), created)
