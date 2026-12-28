"""The no-idle ladder's real ports: operator cards through `decision_log.py`, and the board as evidence.

Satisfies docs/specs/agent-fleet.md#escalation-ladder (a card is a decision-log card keyed `no-idle:<captain>`,
`captain-missing:<captain>[:<k>]` or `board-unparsable:<captain>`; the CLI runs with `--strict` and `AGENT_WORK_ROOT`
set to the captain's work area and `DECISION_LOG_FILE` removed from its environment) and
docs/specs/agent-fleet.md#outcome-checks (a board change is a different digest of the board's task ids, statuses and
assignees).

CLI shapes checked against the decision-log skill on `origin/feat/decision-log`: `add QUESTION --option TEXT ...
--recommend A --reason TEXT --key KEY --requester NAME@FLEET --by NAME@FLEET --strict --fleet FLEET` answers
`created: true` or, for a repeated key, `created: false`; `close --key KEY --reason TEXT ...` closes the open card of
that key, and closing a key with no open card changes nothing. A refusal prints an `error:` record and exits non-zero.

The fleet's level comes from its capacity (`fleet_capacity.LiveCapacity`): `full`, `minimum`, or `below`; with no
capacity it is `below`. Notional work and blocked cards are not read.
"""

from __future__ import annotations

import hashlib
import sys
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Protocol

from agent_fleet_lib import yaml_subset

from .herdr_ports import Run, system_run

Show = Callable[[str, str], tuple[str, str | None, str | None]]

OPTIONS = ("Inspect it", "Leave it")  # the pair every card has unless it words its own
REASON = "The daemon keeps checking and closes this card itself when the cause clears."


class Levels(Protocol):
    """Where the fleet stands on its minimum of working agents."""

    def level(self, captain: str) -> str:
        """Return `below`, `minimum`, or `full`."""


class DecisionCards:
    """Opens and closes the operator's cards through the decision log tool."""

    def __init__(self, script: Path, environ: Mapping[str, str], fleet: str, work_areas: Mapping[str, str],
                 run: Run = system_run, show: Show | None = None) -> None:
        self.script, self.environ, self.fleet, self.work_areas, self.run = script, environ, fleet, work_areas, run
        self.show, self.made = show, []

    @property
    def sender(self) -> str:
        """The name the daemon signs its cards with."""
        return f"fleet-monitor@{self.fleet}"

    def _ask(self, captain: str, command: list[str]) -> tuple[str | None, dict]:
        """Run the decision log tool for `captain`; return the error text or None, and the answer document."""
        area = self.work_areas.get(captain)
        if area is None:
            return f"the policy gives {captain} no work_area, so its decision log cannot be found", {}
        environ = {key: value for key, value in self.environ.items() if key != "DECISION_LOG_FILE"}
        environ["AGENT_WORK_ROOT"] = area
        argv = [sys.executable, str(self.script), *command, "--by", self.sender, "--strict", "--fleet", self.fleet]
        status, out = self.run(argv, None, environ)
        if status:
            return out.strip() or f"decision_log.py exited {status}", {}
        try:
            document = yaml_subset.loads(out)
        except yaml_subset.YamlError:
            document = {}
        return None, document if isinstance(document, dict) else {}

    def open_card(self, captain: str, key: str, question: str, reason: str = REASON,
                  options: tuple[str, str] | tuple = ()) -> tuple[str | None, bool]:
        """Open the card of `key`, or find it open already; return the error text or None, and whether it is new."""
        add = ["add", question, *(part for text in options or OPTIONS for part in ("--option", text)),
               "--recommend", "A", "--reason", reason, "--key", key, "--requester", self.sender]
        error, document = self._ask(captain, add)
        created = document.get("created") is True
        if created and error is None and self.show is not None:
            result, cause, detail = self.show(f"{self.fleet}: decision needed",
                                              f"{captain}: {question} (decision log card {key})")
            self.made.append((key, result, cause, detail))
        return error, created

    def close_card(self, captain: str, key: str, reason: str) -> tuple[str | None, bool]:
        """Close the open card of `key`; return the error text or None, and whether a card was closed."""
        error, document = self._ask(captain, ["close", "--key", key, "--reason", reason])
        return error, bool(document.get("closed"))

    def open(self, captain: str, key: str, question: str, options: tuple[str, str] | tuple = ()) -> str | None:
        """Open the card of `key`, or find it open already; return None, or the error text."""
        return self.open_card(captain, key, question, options=options)[0]

    def close(self, captain: str, key: str, reason: str) -> str | None:
        """Close the open card of `key`; return None, or the error text."""
        return self.close_card(captain, key, reason)[0]

    def pushes(self) -> list[tuple[str, str, str | None, str | None]]:
        """Return and forget the notes shown for new cards, each as `(key, result, cause, detail)`."""
        made, self.made = self.made, []
        return made


class TodosEvidence:
    """The board as evidence: its digest, and a board change as the visible outcome."""

    def __init__(self, script: Path, board: Path, environ: Mapping[str, str], run: Run = system_run,
                 capacity: Levels | None = None, boards: Mapping[str, Path] | None = None) -> None:
        self.script, self.board, self.environ, self.run, self.capacity = script, board, environ, run, capacity
        self.boards = dict(boards or {})

    def level(self, captain: str) -> str:
        """Return the fleet's level (`below`, `minimum`, or `full`) from its capacity; `below` with no capacity."""
        return self.capacity.level(captain) if self.capacity is not None else "below"

    def digest(self, captain: str) -> str:
        """Return the digest of the captain's board: its task ids, statuses and assignees; empty when unreadable."""
        board = self.boards.get(captain, self.board)
        argv = [sys.executable, str(self.script), "list", "--file", str(board), "--all"]
        status, out = self.run(argv, None, self.environ)
        try:
            items = yaml_subset.loads(out).get("items") if not status else None
        except (yaml_subset.YamlError, AttributeError):
            items = None
        if not isinstance(items, list):
            return ""
        rows = sorted(f"{item.get('id')}|{item.get('status')}|{item.get('assignee')}" for item in items
                      if isinstance(item, dict))
        return hashlib.sha256("\n".join(rows).encode("utf-8")).hexdigest()

    def outcome(self, captain: str, check: dict) -> str | None:
        """Return `board` when the board's digest differs from the one taken at the wake."""
        now = self.digest(captain)
        return "board" if now and check.get("digest") and now != check["digest"] else None
