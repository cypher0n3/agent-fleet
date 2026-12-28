"""The daemon's desktop notes: show a note through the notifier, hold it in quiet hours, and remember a failing send.

Satisfies docs/specs/fleet-notifications.md#note-recording (the result of each note is `sent`, `failed`, or `skipped`
with a cause code and a detail text, and a note held for quiet hours is `skipped` with the cause `quiet_hours`) and
#failure (a failing send holds the `notifier_failing` condition until a later send succeeds; the daemon reads the
condition through `found`).

The module shows nothing itself: `notifier.send` runs the platform command.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from datetime import datetime

from . import budget_policy, notifier
from .notice_policy import Notice
from .notifier_health import Found

QUIET = "quiet_hours"


class DeskNotes:
    """Shows notes on this host's desktop for one fleet, in the policy's mode, urgency, and quiet hours."""

    def __init__(self, host: notifier.Host, notice: Notice, clock: Callable[[], datetime]) -> None:
        self.host, self.notice, self.clock, self.failed = host, notice, clock, False

    def found(self) -> Found:
        """Return what the notifier shows now: the resolved mode and facts, and whether the last send failed."""
        found = notifier.resolve(self.notice.desktop, self.host).found
        return replace(found, send_failed=True) if self.failed else found

    def show(self, title: str, body: str) -> tuple[str, str | None, str | None]:
        """Show one note; return its result (`sent`, `failed`, `skipped`), the cause code, and the detail text."""
        if budget_policy.in_quiet_hours(self.notice.quiet_hours, self.clock().astimezone().strftime("%H:%M")):
            return notifier.SKIPPED, QUIET, None
        outcome = notifier.send(self.host, self.notice.desktop, title, body, self.notice.urgency)
        if outcome.result != notifier.SKIPPED:
            self.failed = outcome.result == notifier.FAILED
        return outcome.result, outcome.cause, outcome.detail
