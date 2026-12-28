"""The default outside of the budget watch: the operator inbox file and the urgent push command.

Satisfies docs/specs/fleet-budget.md#stops-and-breaches (one keyed file in the operator inbox that
`quartermaster.operator_inbox` names, as the watchdog does) and #urgent-push (the role holder's `urgent_push`, run
without a shell with the alert's text as the last argument and ended after 30 seconds; a run that fails is a `blocked`
outcome of the recipient `operator`, tried again on the next tick).
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from pathlib import Path

from agent_fleet_lib import time_forms

from . import inbox as inbox_files, meter

PUSH_TIMEOUT_SECONDS = 30
SENDER = "budget-watch"


def file_inbox(folder: str | None, fleet: str,
               clock: Callable[[], datetime]) -> Callable[[str, str, str], None] | None:
    """Return the writer of the operator inbox, or None for no inbox.

    It writes one alert file of docs/specs/file-formats-agent-fleet.md#alert-file for `(event name, key, text)`:
    `message_kind: alert`, `class` the event name, `key` the key, the text as the body, and a name that is the inbox id.
    """
    if not folder:
        return None

    def write(event: str, key: str, text: str) -> None:
        moment = clock()
        inbox = Path(folder)
        inbox.mkdir(parents=True, exist_ok=True)
        front = {"message_kind": "alert", "from": f"{SENDER}@{fleet}", "to": f"operator@{fleet}",
                 "sent": time_forms.format_instant(moment), "key": key, "class": event, "state": "open",
                 "closed_at": None}
        inbox_files.write_new(inbox_files.Paths(inbox.parent, inbox), moment, SENDER, event, front, text)

    return write


def command_push(argv: tuple[str, ...], run: meter.Run = meter.run_command) -> Callable[[str], str] | None:
    """Return the push: it runs `argv` with the text added, and is `delivered` on exit 0, else `blocked`."""
    if not argv:
        return None

    def push(text: str) -> str:
        try:
            status, _ = run([*argv, text], PUSH_TIMEOUT_SECONDS)
        except (meter.Timeout, OSError):
            return "blocked"
        return "blocked" if status else "delivered"

    return push
