"""Agent notes: the rate limits, the quiet-hours rule, the held line, and the counters kept in the `notes` key.

Satisfies R-FLEET-165 (an `urgent` note is limited to one per sender per interval and is sent in quiet hours by
default; an `fyi` note to one per fleet per interval and is held in quiet hours by default), R-FLEET-166 (a held
note is counted, and the next note shown says how many were held since the last one), R-FLEET-168 (the limits are
policy keys with defaults, checked for range), R-FLEET-171 (`notify` results and the `notifications` map), R-STATE-026
(a rate limit reads the `last_shown` and `recent` lists of the monitor state `notes` key, and the held line reads
`held`; the event log is never read, and neither is a rotated backup of it), R-STATE-001 to R-STATE-004 (a note's
record in the `notifications` map follows the `NOTIFICATION` machine).

`submit` decides, sends through the function it is given, and records, so the notifier and the card writer stay
outside this module. A note that is not shown is still a card; this module never touches the card.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta

from agent_fleet_lib import time_forms
from agent_fleet_lib.errors import FleetError
from agent_fleet_lib.machine_tables import NOTIFICATION
from agent_fleet_lib.schema_lite import iter_errors

from .state_access import StateAccess

DAY = timedelta(hours=24)
SHOWN, FAILED, SKIPPED = "sent", "failed", "skipped"
_COUNT = {"type": "integer", "minimum": 0}
CONFIG_NODE = {
    "type": "object", "additionalProperties": False, "properties": {
        "title_max": {"type": "integer", "minimum": 1, "maximum": 200},
        "body_max": {"type": "integer", "minimum": 1, "maximum": 400},
        "urgent": {"type": "object", "additionalProperties": False, "properties": {
            "per_sender_seconds": _COUNT, "quiet_hours": {"enum": ["send", "hold"]}}},
        "fyi": {"type": "object", "additionalProperties": False, "properties": {
            "per_fleet_seconds": _COUNT, "quiet_hours": {"enum": ["hold", "send", "drop"]}}}}}
Send = Callable[[str | None], str]


@dataclass(frozen=True)
class Config:
    """The note limits of the policy's `notify.notes`, each with its default."""

    title_max: int = 60
    body_max: int = 300
    urgent_seconds: int = 900
    urgent_quiet: str = "send"
    fyi_seconds: int = 3600
    fyi_quiet: str = "hold"

    def interval(self, level: str) -> int:
        """Return the level's rate-limit interval in seconds; 0 turns the limit off."""
        return self.urgent_seconds if level == "urgent" else self.fyi_seconds

    def quiet(self, level: str) -> str:
        """Return what the level does in quiet hours: `send`, `hold`, or `drop`."""
        return self.urgent_quiet if level == "urgent" else self.fyi_quiet


def parse_config(node: Mapping | None) -> Config:
    """Return the note limits of `notify.notes`, or raise `policy_invalid` naming the problems."""
    node = node or {}
    found = iter_errors(node, CONFIG_NODE)
    if found:
        raise FleetError("policy_invalid", "notify.notes does not match its schema", subject="notify.notes",
                         problems=found[:20])
    urgent, fyi = node.get("urgent", {}), node.get("fyi", {})
    return Config(node.get("title_max", 60), node.get("body_max", 300), urgent.get("per_sender_seconds", 900),
                  urgent.get("quiet_hours", "send"), fyi.get("per_fleet_seconds", 3600),
                  fyi.get("quiet_hours", "hold"))


@dataclass(frozen=True)
class Facts:
    """What the gate needs of one note: its card key, its level, its sender, and its own time (the card's `created`)."""

    key: str
    level: str
    sender: str
    created: datetime


@dataclass(frozen=True)
class Decision:
    """What the gate decided: `show` with the held line, `hold` with its cause, or `drop`."""

    action: str
    cause: str | None = None
    line: str | None = None
    counted: tuple[str, ...] = ()


def _local(moment: str | datetime) -> str:
    when = time_forms.parse(moment) if isinstance(moment, str) else moment
    return when.astimezone().strftime("%H:%M")


def _recent_shown(notes: dict, level: str, sender: str | None, now: datetime, interval: int) -> bool:
    """Whether a note of the level (and sender, for urgent) was shown inside the interval, from the stored lists."""
    if interval <= 0:
        return False
    cutoff = now - timedelta(seconds=interval)
    if level == "urgent":
        return any(item["result"] == SHOWN and item["level"] == "urgent" and item.get("sender") == sender
                   and time_forms.parse(item["at"]) > cutoff for item in notes["recent"])
    last = notes["last_shown"].get(level)
    return last is not None and time_forms.parse(last) > cutoff


def held_line(notes: dict) -> tuple[str | None, tuple[str, ...]]:
    """Return the line `+N more since HH:MM; see the decision log` for the held notes, and their keys.

    `HH:MM` is the last note shown, or the first held note's when none was shown. No held note, no line.
    """
    held = notes["held"]
    if not held:
        return None, ()
    since = max(notes["last_shown"].values(), key=time_forms.parse, default=None) or min(
        (item["at"] for item in held), key=time_forms.parse)
    return f"+{len(held)} more since {_local(since)}; see the decision log", tuple(item["key"] for item in held)


def decide(notes: dict, config: Config, facts: Facts, now: datetime, quiet: bool) -> Decision:
    """Decide one note from the stored lists: quiet hours first, then its level's rate limit."""
    if quiet:
        rule = config.quiet(facts.level)
        if rule == "drop":
            return Decision("drop", "quiet_hours_dropped")
        if rule == "hold":
            return Decision("hold", "quiet_hours")
    if _recent_shown(notes, facts.level, facts.sender, now, config.interval(facts.level)):
        return Decision("hold", "rate_limit")
    line, counted = held_line(notes)
    return Decision("show", line=line, counted=counted)


def _trim(notes: dict, now: datetime) -> None:
    cutoff = now - DAY
    notes["recent"] = [item for item in notes["recent"] if time_forms.parse(item["at"]) >= cutoff]


def _enter(notifications: dict, key: str, state: str, now: datetime, detail: str) -> None:
    """Record a note's first state, which the machine's `notify` entry allows."""
    notifications[key] = {"state": NOTIFICATION.require_known(state), "at": time_forms.format_instant(now),
                          "detail": detail}


def _settle(notifications: dict, key: str, state: str, now: datetime, detail: str) -> None:
    """Move a note's record to a later state by the machine, or enter it there when it has none."""
    if key in notifications:
        NOTIFICATION.transition(notifications[key], state, subject=key)
        notifications[key].update(at=time_forms.format_instant(now), detail=detail)
    else:
        _enter(notifications, key, state, now, detail)


def _record(access: StateAccess, facts: Facts, decision: Decision, result: str | None, now: datetime) -> None:
    at = time_forms.format_instant(now)
    entry = {"at": at, "level": facts.level, "sender": facts.sender}

    def change(values: dict) -> None:
        notes, notifications = values["notes"], values["notifications"]
        if decision.action == "show" and result == SHOWN:
            notes["last_shown"][facts.level] = at
            notes["held"] = [item for item in notes["held"] if item["key"] not in decision.counted]
            notes["recent"].append({**entry, "result": SHOWN})
            _enter(notifications, facts.key, "sent", now, "shown")
        elif decision.action == "show":
            notes["recent"].append({**entry, "result": FAILED})
            _enter(notifications, facts.key, "failed", now, str(result))
        elif decision.action == "hold":
            notes["held"].append({"key": facts.key, "at": at, "cause": decision.cause})
            notes["recent"].append({**entry, "result": SKIPPED})
            _enter(notifications, facts.key, f"held_{decision.cause}", now, decision.cause)
        else:
            notes["recent"].append({**entry, "result": SKIPPED})
            _enter(notifications, facts.key, "held_quiet_hours", now, decision.cause)
            NOTIFICATION.transition(notifications[facts.key], "dropped", subject=facts.key)
        _trim(notes, now)

    access.update_keys(change, "notes", "notifications")


def submit(access: StateAccess, config: Config, facts: Facts, now: datetime, quiet: bool, send: Send) -> dict:
    """Gate one note, send it when it is to be shown, and record the outcome in the state file.

    `send` takes the held line, or None, and returns `sent` or the failure text. The answer holds `action`
    (`show`, `hold`, or `drop`), `shown` (true only when `send` returned `sent`), the `cause` of a note not
    shown, and the `line` that was added to a shown note.
    """
    decision = decide(access.read().get("notes", {"last_shown": {}, "held": [], "recent": []}), config, facts, now,
                      quiet)
    result = send(decision.line) if decision.action == "show" else None
    _record(access, facts, decision, result, now)
    return {"action": decision.action, "shown": result == SHOWN, "cause": decision.cause, "line": decision.line}


def counts(notes: dict, now: datetime) -> dict:
    """Return the notes shown (`sent`) and not shown (`held`) in the last 24 hours, for `fleet-monitor status`."""
    cutoff = now - DAY
    recent = [item for item in notes["recent"] if time_forms.parse(item["at"]) >= cutoff]
    return {"sent": sum(item["result"] == SHOWN for item in recent),
            "held": sum(item["result"] == SKIPPED for item in recent)}


def _record_release(access: StateAccess, facts: Facts, decision: Decision, result: str | None,
                    now: datetime) -> None:
    at = time_forms.format_instant(now)
    entry = {"at": at, "level": facts.level, "sender": facts.sender}

    def change(values: dict) -> None:
        notes, notifications = values["notes"], values["notifications"]
        if decision.action == "show" and result == SHOWN:
            gone = {*decision.counted, facts.key}
            notes["last_shown"][facts.level] = at
            notes["held"] = [item for item in notes["held"] if item["key"] not in gone]
            notes["recent"].append({**entry, "result": SHOWN})
            _settle(notifications, facts.key, "sent", now, "shown")
        elif decision.action == "show":
            notes["held"] = [item for item in notes["held"] if item["key"] != facts.key]
            notes["recent"].append({**entry, "result": FAILED})
            _settle(notifications, facts.key, "failed", now, str(result))
        else:
            for item in notes["held"]:
                if item["key"] == facts.key:
                    item["cause"] = "rate_limit"
            notes["recent"].append({**entry, "result": SKIPPED})
            _settle(notifications, facts.key, "held_rate_limit", now, "rate_limit")
        _trim(notes, now)

    access.update_keys(change, "notes", "notifications")


def release(access: StateAccess, config: Config, now: datetime, find: Callable[[str], Facts | None],
            send: Send) -> list[dict]:
    """Show the notes held for quiet hours, the daemon's first tick after they end.

    Each, oldest first, passes through its level's rate limit again. A note that passes is sent, with the held line
    of the others; each other one stays held with the cause `rate_limit`, so the next note shown counts it. `find`
    returns a held note's facts from its card, or None for a card that cannot be read, which leaves it held.
    Return one answer per note it handled.
    """
    waiting = sorted((item for item in access.read().get("notes", {"held": []})["held"]
                      if item["cause"] == "quiet_hours"), key=lambda item: time_forms.parse(item["at"]))
    answers = []
    for item in waiting:
        facts = find(item["key"])
        if facts is None:
            continue
        notes = access.read()["notes"]
        notes = {**notes, "held": [other for other in notes["held"] if other["key"] != facts.key]}
        decision = decide(notes, config, facts, now, False)
        result = send(decision.line) if decision.action == "show" else None
        _record_release(access, facts, decision, result, now)
        answers.append({"key": facts.key, "action": decision.action, "shown": result == SHOWN,
                        "cause": decision.cause})
    return answers
