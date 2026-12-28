"""The daemon's no-idle ladder, missing-captain episodes, and board-unparsable episodes.

Satisfies docs/specs/agent-fleet.md#escalation-ladder: each tick the check of every captain is settled (`noidle`), its
`miss` and `checked` events are written before any card or admiral note, a pane that is blocked or unknown for one
outcome window is hung (kept in memory only, R-FLEET-019), and a captain missing for one full window, or a board that
does not parse, opens one operator card per episode (`noidle.EPISODE`), closed when the episode ends.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from types import SimpleNamespace
from datetime import datetime, timedelta

from agent_fleet_lib import time_forms
from agent_fleet_lib.machine_tables import EPISODE

from . import noidle
from .captain_cards import StuckInput
from .duty_wakes import DutyWakes
from .daemon_ports import Observation, Policy, Ports

Save = Callable[[Callable[[dict], None], str], None]
Emit = Callable[[datetime, str, str, dict], None]
MISSING = "missing_captain"
BOARD = "board_unparsable"
BOARD_OPTIONS = ("Inspect it: open the captain's board file and fix the part that does not parse.",
                 "Leave it: the daemon keeps using the last good copy.")


@dataclass(frozen=True)
class Episode:
    """One kind of episode of a captain: its group and name in the state, its card key, question, and re-fire."""

    group: str
    name: str
    base: str
    question: str
    refire: bool
    options: tuple[str, str] = ()


class Ladder:
    """Runs the ladder and the episodes for every captain of one daemon."""

    def __init__(self, ports: Ports, body: Callable[[], dict], save: Save, emit: Emit,
                 log: Callable[[dict], None]) -> None:
        self.ports, self.body, self.save, self.emit = ports, body, save, emit
        self.stuck = StuckInput(ports, body, save)
        self.memory = SimpleNamespace(hung={}, missing={}, admiral_owed=set(), entries=[], refused=set(), areas=None)
        self.duty = DutyWakes(ports, body, save, emit, log, self.memory)

    def duties(self, policy: Policy, seen: Mapping[str, Observation | None], now: datetime) -> None:
        """Wake the duty holders whose duties are due and settle their checks."""
        self.duty.tick(policy, seen, now)

    # -- the check ---------------------------------------------------------------------------------------------

    def _hung(self, captain: str, seen: Observation | None, now: datetime, window: timedelta) -> bool:
        if seen is None or seen.state not in ("blocked", "unknown"):
            self.memory.hung.pop(captain, None)
            return False
        return now - self.memory.hung.setdefault(captain, now) >= window

    def tick(self, captain: str, seen: Observation | None, policy: Policy, now: datetime) -> None:
        """Settle the captain's check, then its missing-captain episode."""
        escalation = self.ports.escalation
        if escalation is None:
            return
        self.stuck.tick(captain, seen, policy, now)
        window = timedelta(minutes=policy.no_idle.window_minutes)
        hung = self._hung(captain, seen, now, window)
        record = self.body()["checks"].get(noidle.key(captain))
        outcome = escalation.evidence.outcome(captain, record) if record and record["state"] in noidle.LIVE else None
        sight = noidle.Sight(escalation.evidence.level(captain), outcome, hung, captain in policy.no_idle.admirals)
        verdicts: list[noidle.Verdict] = []
        at = time_forms.format_instant(now)

        def change(body: dict) -> None:
            verdict = noidle.settle(body["checks"], captain, now, window, sight)
            woken = body["captains"].get(captain, {}).get("pacing", {}).get("last_wake_at") is not None
            if hung and noidle.key(captain) not in body["checks"] and not woken:
                verdict = noidle.open_hung(body["checks"], captain, window, now)
            verdicts.append(verdict)

        self.save(change, at)
        for event, subject, data in verdicts[0].events:
            self.emit(now, event, subject, data)
        self._act(captain, verdicts[0], policy, now)
        self._missing(captain, seen, policy, now)

    def _act(self, captain: str, verdict: noidle.Verdict, policy: Policy, now: datetime) -> None:
        record = self.body()["checks"].get(noidle.key(captain))
        if record is None:
            return
        cards, at = self.ports.escalation.cards, time_forms.format_instant(now)
        if verdict.admiral or (captain in self.memory.admiral_owed and record["state"] == "admiral_notified"):
            text = f"Captain {captain} missed {record['miss_count']} outcome windows for {record['trigger_reason']}."
            failed = self.ports.sender.notify(policy.no_idle.admirals[captain], text)
            if failed is None:
                self.memory.admiral_owed.discard(captain)
            else:
                self.memory.admiral_owed.add(captain)
        question = noidle.card_question(captain, record)
        if verdict.card == "open" and cards.open(captain, record["card_key"], question) is None:
            self.save(lambda body: noidle.card_opened(body["checks"][noidle.key(captain)], captain), at)
        elif verdict.card == "close" and cards.close(captain, record["card_key"], "closed_by_outcome") is None:
            self.save(lambda body: body["checks"][noidle.key(captain)].update(card="none"), at)

    # -- episodes ----------------------------------------------------------------------------------------------

    def _missing(self, captain: str, seen: Observation | None, policy: Policy, now: datetime) -> None:
        window = timedelta(minutes=policy.no_idle.window_minutes)
        if seen is None:
            active = now - self.memory.missing.setdefault(captain, now) >= window
        else:
            self.memory.missing.pop(captain, None)
            active = False
        question = (f"herdr agent name {captain} not found in its workspace. Run `herdr agent rename <pane> {captain}` "
                    f"on the captain's pane, or update `captains[].name`.")
        self.episode(Episode(MISSING, captain, f"captain-missing:{captain}", question, True), active, policy, now)

    def board(self, captain: str, unparsable: bool, policy: Policy, now: datetime) -> None:
        """Keep the board-unparsable episode of a captain: one card while its board does not parse."""
        question = (f"The board of captain {captain} does not parse, and the daemon is using the last good copy. "
                    f"The daemon keeps checking the board each tick and closes this card itself when it parses.")
        self.episode(Episode(BOARD, captain, f"board-unparsable:{captain}", question, False, BOARD_OPTIONS),
                     unparsable, policy, now)

    def episode(self, spec: Episode, active: bool, policy: Policy, now: datetime) -> None:
        """Move one episode: open it and its card, re-fire the card, or close the card after the episode ends."""
        if self.ports.escalation is None:
            return
        group, name = spec.group, spec.name
        record = self.body()["episodes"][group].get(name)
        at = time_forms.format_instant(now)
        if record is None and active:
            self.save(lambda body: self._begin(body["episodes"][group], name, at), at)
        elif record is not None and record["state"] == "missing" and not active:
            self.save(lambda body: EPISODE.transition(body["episodes"][group][name], "found_closing", subject=name), at)
        record = self.body()["episodes"][group].get(name)
        if record is None:
            return
        if record["state"] == "missing":
            self._card(spec, record, policy, now)
        else:
            self._closing(spec, record, at)

    @staticmethod
    def _begin(episodes: dict, name: str, at: str) -> None:
        episodes[name] = {"state": EPISODE.enter("note_missing", name), "since": at, "last_card_at": None,
                          "cards": [], "end_condition": "lookup"}

    def _card(self, spec: Episode, record: dict, policy: Policy, now: datetime) -> None:
        last = record["last_card_at"]
        refire = timedelta(hours=policy.no_idle.refire_hours)
        if last is not None and not (spec.refire and now - time_forms.parse(last) >= refire):
            return
        number = len(record["cards"])
        key = f"{spec.base}:{number}" if number else spec.base
        if self.ports.escalation.cards.open(spec.name, key, spec.question, spec.options) is None:
            at = time_forms.format_instant(now)

            def change(body: dict) -> None:
                item = body["episodes"][spec.group][spec.name]
                item["cards"].append(key)
                item["last_card_at"] = at

            self.save(change, at)

    def _closing(self, spec: Episode, record: dict, at: str) -> None:
        cards, captain = self.ports.escalation.cards, spec.name
        if not [key for key in record["cards"] if cards.close(captain, key, "closed_by_outcome") is not None]:
            def done(body: dict) -> None:
                EPISODE.transition(body["episodes"][spec.group][spec.name], "closed", subject=spec.name)
                del body["episodes"][spec.group][spec.name]

            self.save(done, at)
