"""The hung-captain notification: its title, its body, and the masked excerpt of the captain's pane.

Satisfies docs/specs/fleet-notifications.md#notifications-carry-detail: the title is `<fleet>: <what happened>`, the
body says what is wrong, then what the operator can do, then `Card <key> in <where>`; the body carries the last two
useful lines of the captain's pane output when the herdr read finishes within 1 second, joined by ` / ` and cut to 120
characters ending in `…`; the formatter reserves room for the action, the card key, and the whole card path in the
400-character body and then shortens or leaves out the excerpt; before it is shown, anything that looks like a secret
is masked; and the policy's `notify.hung_excerpt` set to false leaves the excerpt out.

The daemon and the watchdog call `hung_captain`; the herdr read comes in as a function, so nothing here talks to herdr.
"""

from __future__ import annotations

import re
import threading
from collections.abc import Callable
from dataclasses import dataclass

from .notifier import BODY_CAP, TITLE_CAP, one_line

READ_SECONDS = 1.0
EXCERPT_LINES = 2
EXCERPT_CAP = 120
MASK = "***"
_BLOCK = re.compile(r"-----BEGIN [A-Z ]*KEY-----.*?(?:-----END [A-Z ]*KEY-----|\Z)", re.DOTALL)
_NAMED = re.compile(r"(\b[\w.-]*(?:KEY|TOKEN|SECRET|PASSWORD|PASSWD)[\w.-]*)(\s*[=:]\s*)(\S+)", re.IGNORECASE)
_BEARER = re.compile(r"\bBearer\s+\S+", re.IGNORECASE)
_PREFIXED = re.compile(r"\b(?:sk-|ghp_|gho_|github_pat_|glpat-|xoxa-|xoxb-|xoxp-)[A-Za-z0-9_-]+|\bAKIA[0-9A-Z]{16}\b")
_LONG_RUN = re.compile(r"[A-Za-z0-9+/=_-]{32,}")
_BARE = re.compile(r"^[\s>❯$#%]*$")
_BOX = re.compile(r"^[\s─-╿▀-▟]*$")


def mask(text: str) -> str:
    """Return the text with every secret-looking part replaced by `***`; a `NAME=value` keeps its name."""
    text = _BLOCK.sub(MASK, text)
    text = _NAMED.sub(lambda found: f"{found.group(1)}{found.group(2)}{MASK}", text)
    text = _BEARER.sub(f"Bearer {MASK}", text)
    return _LONG_RUN.sub(MASK, _PREFIXED.sub(MASK, text))


def excerpt(output: str) -> str | None:
    """Return the last two lines of a pane's output that say something, masked, joined and cut; None when none do."""
    lines = [one_line(line).strip() for line in mask(output).splitlines()]
    useful = [line for line in lines if line and not _BOX.match(line) and not _BARE.match(line)]
    if not useful:
        return None
    return cut(" / ".join(useful[-EXCERPT_LINES:]), EXCERPT_CAP)


def cut(text: str, limit: int) -> str:
    """Return the text as is when it fits, else cut so that it is `limit` long and ends in `…`."""
    return text if len(text) <= limit else text[:max(limit - 1, 0)].rstrip() + "…"


def bounded_read(read: Callable[[], str], seconds: float = READ_SECONDS) -> str | None:
    """Return what `read` returns when it finishes within `seconds`, else None; a failing read is None too."""
    found: list[str] = []

    def work() -> None:
        try:
            found.append(read())
        except OSError:
            found.clear()

    thread = threading.Thread(target=work, daemon=True)
    thread.start()
    thread.join(seconds)
    return found[0] if found else None


@dataclass(frozen=True)
class Hung:
    """A hung captain: its fleet, names, silence in minutes, and the card the notification points at."""

    fleet: str
    captain: str
    minutes: int
    card_key: str
    card_path: str


def hung_captain(hung: Hung, output: Callable[[], str] | None, show_excerpt: bool = True) -> tuple[str, str]:
    """Return the `(title, body)` of a hung captain's notification, within the notifier's caps."""
    title = cut(one_line(f"{hung.fleet}: captain not responding"), TITLE_CAP)
    wrong = f"{hung.captain} has not responded for {hung.minutes} min"
    action = f"Check its pane, or run agent relaunch {hung.captain}."
    tail = f"Card {hung.card_key} in {hung.card_path}"
    found = bounded_read(output) if show_excerpt and output is not None else None
    seen = None if found is None else excerpt(found)
    if seen is not None:
        room = BODY_CAP - len(f"{wrong}; last output \"\". {action} {tail}")
        seen = None if room < 4 else cut(seen, room)
    middle = f"; last output \"{seen}\"" if seen else ""
    return title, one_line(f"{wrong}{middle}. {action} {tail}")
