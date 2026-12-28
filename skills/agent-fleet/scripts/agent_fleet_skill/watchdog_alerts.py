"""The outside watchdog's alerts: one inbox file per episode in the operator's inbox, or a decision-log card.

Satisfies docs/specs/agent-fleet.md#outside-watchdog (the alert is a file in the operator inbox, the policy key
`operator_inbox` or else `quartermaster.operator_inbox`, and with neither it is a card in the first captain's decision
log; the open alert is the episode record, so no state file exists beside it; recovery appends `recovered <stamp>` and
closes it; a repeated run in the same episode writes nothing), docs/specs/file-formats-agent-fleet.md#alert-file
(`message_kind: alert` with `key`, `class`, `state`, and `closed_at`), and
docs/specs/state-machines-agent-fleet.md#operator-alert (`open`, `closed`, `damaged`: a file that fails its schema is
reported by path and otherwise left alone).
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Protocol

from agent_fleet_lib import time_forms
from agent_fleet_lib.errors import FleetError
from agent_fleet_lib.fileio import write_text_atomic

from . import inbox

REASON = "The watchdog closes this card itself when the cause clears."
SENDER = "fleet-monitor"
RECIPIENT = "operator"


class Cards(Protocol):
    """The decision log, for the fallback when the policy names no operator inbox."""

    def open_card(self, captain: str, key: str, question: str, reason: str = ...) -> tuple[str | None, bool]:
        """Open the card of `key`; return the error text or None, and whether it is new."""

    def close_card(self, captain: str, key: str, reason: str) -> tuple[str | None, bool]:
        """Close the open card of `key`; return the error text or None, and whether a card was closed."""


class Alerts(Protocol):
    """Opens and closes the alert of one episode; both are safe to repeat."""

    def damaged(self) -> list[str]:
        """Return the paths of the alert files that failed their schema in the last call."""

    def open(self, key: str, episode: str, text: str, moment: datetime) -> tuple[bool, str | None]:
        """Open the alert unless one of `key` is open; return whether it is new, and the error text or None."""

    def close(self, key: str, moment: datetime) -> bool:
        """Close the open alert of `key`; return whether one was closed."""


class InboxAlerts:
    """Alerts as files in the operator's inbox."""

    def __init__(self, folder: Path, fleet: str) -> None:
        self.paths, self.fleet, self.found = inbox.Paths(folder, folder), fleet, []

    def damaged(self) -> list[str]:
        """Return the paths of the alert files that fail their schema, found by the last scan."""
        return list(self.found)

    def _open_items(self, key: str) -> list[inbox.Item]:
        self.found = []
        opened = []
        for folder, unread in ((self.paths.inbox, True), (self.paths.read, False)):
            for path in inbox.files(folder):
                try:
                    item = inbox.read_item(path, unread)
                except FleetError:
                    self.found.append(str(path))
                    continue
                if item.front["message_kind"] == "alert" and item.front.get("key") == key \
                        and item.front.get("state") == "open":
                    opened.append(item)
        return opened

    def open(self, key: str, episode: str, text: str, moment: datetime) -> tuple[bool, str | None]:
        """Write the alert file of a new episode; an open alert of `key` already there is left as it is."""
        self.paths.inbox.mkdir(parents=True, exist_ok=True)
        with inbox.lock(self.paths):
            if self._open_items(key):
                return False, None
            front = {"message_kind": "alert", "from": f"{SENDER}@{self.fleet}", "to": f"{RECIPIENT}@{self.fleet}",
                     "sent": time_forms.format_instant(moment), "subject": key, "state": "open", "key": key,
                     "class": episode, "closed_at": None}
            inbox.write_new(self.paths, moment, SENDER, key, front, text)
        return True, None

    def close(self, key: str, moment: datetime) -> bool:
        """Append `recovered <stamp>` to the open alert of `key` and close it."""
        with inbox.lock(self.paths):
            items = self._open_items(key)
            stamp = time_forms.format_instant(moment)
            for item in items:
                front = {**item.front, "state": "closed", "closed_at": stamp}
                write_text_atomic(item.path, inbox.render(front, f"{item.body.rstrip()}\n\nrecovered {stamp}\n"))
        return bool(items)


class CardAlerts:
    """Alerts as cards in the first captain's decision log, the fallback when there is no operator inbox."""

    def __init__(self, cards: Cards, captain: str) -> None:
        self.cards, self.captain = cards, captain

    def damaged(self) -> list[str]:
        """A card has no file that can be damaged."""
        return []

    def open(self, key: str, episode: str, text: str, moment: datetime) -> tuple[bool, str | None]:
        """Open the card; the decision log answers whether it was new."""
        del episode, moment
        error, created = self.cards.open_card(self.captain, key, text, REASON)
        return created and error is None, error

    def close(self, key: str, moment: datetime) -> bool:
        """Close the card, which the watchdog's own text says is over; an error leaves it open and counts as none."""
        error, closed = self.cards.close_card(self.captain, key, f"recovered {time_forms.format_instant(moment)}")
        return closed and error is None
