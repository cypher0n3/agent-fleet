"""The operator alert files of the duty ladder, and the `urgent_push` command.

Satisfies docs/specs/agent-fleet.md#escalation-ladder (a quartermaster or admiral duty that reached the operator rung
writes one alert file to the holder's `operator_inbox`, keyed `quartermaster-alert:<name>:<stamp>` or
`admiral-alert:<name>:<stamp>`, and runs `urgent_push` where the policy sets one; no decision-log card is opened),
docs/specs/file-formats-agent-fleet.md#alert-file (an inbox file with `message_kind: alert`, the episode's `key` and
`class`, a `state` of `open` or `closed`, and `closed_at`), and docs/specs/fleet-budget.md#urgent-push (the argv runs
without a shell, with the alert's text as its last argument, ended after 30 seconds; the file is written whether or
not the command succeeds).

The spec names no `class` for these alerts, so this module uses `duty_no_outcome` and `duty_pane_hung`. A push that
fails is reported as a `notify` result of `failed`; the budget watch's delivery book and its retry are not used here.
"""

from __future__ import annotations

import subprocess
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

from agent_fleet_lib import time_forms
from agent_fleet_lib.errors import FleetError
from agent_fleet_lib.fileio import write_text_atomic

from . import inbox
from .daemon_ports import Holder

PUSH_SECONDS = 30
Push = Callable[[list[str]], str | None]


def run_push(argv: list[str]) -> str | None:
    """Run the push command without a shell; return None when it succeeded, else the cause."""
    try:
        done = subprocess.run(argv, capture_output=True, text=True, check=False, timeout=PUSH_SECONDS)
    except (OSError, subprocess.SubprocessError) as error:
        return f"{type(error).__name__}: {error}"
    return None if not done.returncode else f"exit status {done.returncode}"


class AlertFiles:
    """Writes and closes alert files in the holders' operator inboxes, and runs their pushes."""

    def __init__(self, fleet: str, clock: Callable[[], datetime], push: Push = run_push) -> None:
        self.fleet, self.clock, self.push, self.made = fleet, clock, push, []

    @staticmethod
    def _paths(holder: Holder) -> inbox.Paths | None:
        return None if holder.operator_inbox is None else inbox.Paths(Path(holder.operator_inbox),
                                                                      Path(holder.operator_inbox))

    @staticmethod
    def _find(paths: inbox.Paths, key: str) -> inbox.Item | None:
        return next((item for item in inbox.items(paths, include_read=True)
                     if item.front.get("message_kind") == "alert" and item.front.get("key") == key), None)

    def open(self, holder: Holder, key: str, text: str, kind: str) -> str | None:
        """Write the alert of `key`, then run the push; the file is written whether or not the push succeeds."""
        paths = self._paths(holder)
        if paths is None:
            return f"{holder.name} has no operator_inbox in the policy"
        try:
            paths.inbox.mkdir(parents=True, exist_ok=True)
            if self._find(paths, key) is not None:
                return None
            moment = self.clock()
            front = {"message_kind": "alert", "from": f"fleet-monitor@{self.fleet}", "to": f"operator@{self.fleet}",
                     "sent": time_forms.format_instant(moment), "subject": text.splitlines()[0], "key": key,
                     "class": kind, "state": "open", "closed_at": None}
            with inbox.lock(paths):
                inbox.write_new(paths, moment, "fleet-monitor", kind, front, text + "\n")
        except (OSError, FleetError) as error:
            return str(error)
        self._push(holder, key, text)
        return None

    def _push(self, holder: Holder, key: str, text: str) -> None:
        if not holder.urgent_push:
            self.made.append((key, "skipped", None))
            return
        cause = self.push([*holder.urgent_push, text])
        self.made.append((key, "sent" if cause is None else "failed", cause))

    def close(self, holder: Holder, key: str, moment: datetime) -> str | None:
        """Close the open alert of `key` in place, with the time; a key with no open alert changes nothing."""
        paths = self._paths(holder)
        if paths is None:
            return f"{holder.name} has no operator_inbox in the policy"
        try:
            item = self._find(paths, key) if paths.inbox.is_dir() else None
            if item is not None and item.front["state"] == "open":
                front = {name: value for name, value in item.front.items() if name not in ("schema", "kind")}
                front.update(state="closed", closed_at=time_forms.format_instant(moment))
                write_text_atomic(item.path, inbox.render(front, item.body))
        except (OSError, FleetError) as error:
            return str(error)
        return None

    def pushes(self) -> list[tuple[str, str, str | None]]:
        """Return and forget the pushes made since the last call."""
        made, self.made = self.made, []
        return made
