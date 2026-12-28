"""The stuck-input card: a draft held in a captain's input box for `prompting.stuck_input_ticks` ticks.

Satisfies R-STATE-015 and docs/specs/state-machines-agent-fleet.md#stuck-input (the stored `stuck` record of the
captain's entry moves only by the published `captain_cards.STUCK_INPUT` table) and docs/specs/agent-fleet.md (an
unchanged draft opens one decision-log card, closed when the box reads empty; an unverified box neither counts nor
closes, and Cursor reflow is no draft). The card key, `stuck-input:<captain>:<first 12 hex of the draft hash>`, is this
module's own choice: the spec names no key.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime

from agent_fleet_lib import time_forms
from agent_fleet_lib.machine_tables import STUCK_INPUT

from .daemon_ports import Observation, Policy, Ports

Save = Callable[[Callable[[dict], None], str], None]
WAKEABLE = ("ready", "working")
CLEAR = {"state": "clear", "draft_hash": None, "ticks": 0, "card_key": None}


def question(captain: str, ticks: int) -> str:
    """Return the card's question."""
    return (f"Captain {captain} has held the same draft in its input box for {ticks} ticks, so the daemon cannot "
            f"wake it. Send or clear the draft in the captain's pane.")


class StuckInput:
    """Counts the drafts of every captain and opens or closes their cards."""

    def __init__(self, ports: Ports, body: Callable[[], dict], save: Save) -> None:
        self.ports, self.body, self.save = ports, body, save

    def tick(self, captain: str, seen: Observation | None, policy: Policy, now: datetime) -> None:
        """Move the captain's stuck record for what its input box shows this tick."""
        if self.ports.escalation is None or seen is None or seen.state not in WAKEABLE or seen.input == "unverified":
            return
        stuck = dict(self.body()["captains"].get(captain, {}).get("stuck", CLEAR))
        at = time_forms.format_instant(now)
        if seen.input == "empty":
            if stuck["state"] != "clear" and self._close(captain, stuck, "box_empty"):
                self._store(captain, dict(CLEAR), "clear", at)
        elif stuck["state"] == "clear":
            self._store(captain, {**CLEAR, "draft_hash": seen.draft_hash, "ticks": 1}, "counting", at)
        elif stuck["draft_hash"] != seen.draft_hash:
            if self._close(captain, stuck, "draft_changed"):
                self._store(captain, {**CLEAR, "draft_hash": seen.draft_hash, "ticks": 1}, "counting", at)
        elif stuck["state"] == "counting":
            self._store(captain, {**stuck, "ticks": stuck["ticks"] + 1}, "counting", at)
        self._open(captain, policy.pacing.stuck_input_ticks, at)

    def _close(self, captain: str, stuck: dict, reason: str) -> bool:
        """Close the card of a stuck record that has one; return True when nothing stays open."""
        if stuck["state"] != "card_open":
            return True
        return self.ports.escalation.cards.close(captain, stuck["card_key"], reason) is None

    def _open(self, captain: str, limit: int, at: str) -> None:
        stuck = self.body()["captains"].get(captain, {}).get("stuck", CLEAR)
        if stuck["state"] != "counting" or stuck["ticks"] < limit:
            return
        key = f"stuck-input:{captain}:{stuck['draft_hash'][:12]}"
        if self.ports.escalation.cards.open(captain, key, question(captain, stuck["ticks"])) is None:
            self._store(captain, {**stuck, "card_key": key}, "card_open", at)

    def _store(self, captain: str, stuck: dict, state: str, at: str) -> None:
        def change(body: dict) -> None:
            record = body["captains"].setdefault(captain, {"state": "skipped"})
            current = record.get("stuck", dict(CLEAR))
            if current["state"] != state:
                STUCK_INPUT.transition(current, state, subject=captain)
            record["stuck"] = {**stuck, "state": state}

        self.save(change, at)
