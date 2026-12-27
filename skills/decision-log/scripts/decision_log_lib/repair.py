"""Repair of a hand-edited log: only what has exactly one meaning, each repair reported, and a copy kept first.

Satisfies R-FLEET-094 (a hand-edited tool file is repaired), R-FLEET-095 (a copy of the original precedes
every repair, in a private folder under the temporary directory, never beside the file), R-FLEET-096 (an
ambiguity is never guessed: whatever is left is refused by the schema), R-FMT-014 (a time outside the stored
form is rewritten in it), OQ-05 (repair first, then refuse).

The repairs are: key order, the case of `type` and `status` values, a time in another form, a missing
`archived_at` and `followed_up_at` (null), a missing `history` (one entry from the status and the creation
time), and a counter `meta.last_ruling` that is absent or lower than a held ruling.
"""

from __future__ import annotations

import os
import re
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from agent_fleet_lib import time_forms
from agent_fleet_lib.errors import FleetError

from . import when
from .cards import FIELD_ORDER, rulings
from .states import STATUSES

META_ORDER = ("id", "title", "created", "updated", "last_ruling")
_STORED = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d[+-]\d\d:\d\d")
_TIME_FIELDS = ("created", "recorded_at", "revisit_at", "archived_at", "followed_up_at")
_ENUMS = {"type": ("decision", "question", "note"), "status": STATUSES}


def _in_order(mapping: dict, order: tuple[str, ...]) -> dict:
    return {**{name: mapping[name] for name in order if name in mapping},
            **{name: value for name, value in mapping.items() if name not in order}}


def _time(value: object) -> object:
    if not isinstance(value, str) or _STORED.fullmatch(value):
        return value
    try:
        stamp, _ = when.moment(value, datetime.now().astimezone().tzinfo or timezone.utc)
    except FleetError:
        return value
    return time_forms.format_instant(stamp)


def _times(holder: dict, names: tuple[str, ...], where: str, found: list[str]) -> None:
    for name in names:
        if name in holder and _time(holder[name]) != holder[name]:
            found.append(f"read {name} {holder[name]} as {_time(holder[name])} in {where}")
            holder[name] = _time(holder[name])


def _answer_times(answer: object, where: str, found: list[str]) -> None:
    if not isinstance(answer, dict):
        return
    _times(answer, ("at",), where, found)
    if isinstance(answer.get("evidence"), dict):
        _times(answer["evidence"], ("when",), where, found)


def _card(card: dict, found: list[str]) -> dict:
    where = f"card {card.get('letter', '?')}"
    for name, values in _ENUMS.items():
        match = [value for value in values if isinstance(card.get(name), str) and value == card[name].casefold()]
        if match and match[0] != card[name]:
            found.append(f"read {name} {card[name]} as {match[0]} in {where}")
            card[name] = match[0]
    for name in ("archived_at", "followed_up_at"):
        if name not in card:
            card[name] = None
            found.append(f"added {name} null in {where}")
    if "history" not in card and card.get("status") in STATUSES and "created" in card:
        card["history"] = [{"status": card["status"], "at": card["created"], "by": None}]
        found.append(f"added the history from the status in {where}")
    _times(card, _TIME_FIELDS, where, found)
    for name, holder in (("interim", ("applied_at",)), ("closed", ("at",))):
        if isinstance(card.get(name), dict):
            _times(card[name], holder, where, found)
    for entry in [*card.get("history", ()), *card.get("option_history", ())]:
        if isinstance(entry, dict):
            _times(entry, ("at",), where, found)
    _answer_times(card.get("answer"), where, found)
    ordered = _in_order(card, FIELD_ORDER)
    if list(ordered) != list(card):
        found.append(f"moved the keys of {where} into order")
    return ordered


def repair(body: object) -> tuple[object, list[str]]:
    """Return the body with every repair applied and what each repair did; a body of another shape is returned as is."""
    if not isinstance(body, dict) or not isinstance(body.get("meta"), dict) or not isinstance(body.get("cards"), list):
        return body, []
    found: list[str] = []
    cards = [_card(card, found) if isinstance(card, dict) else card for card in body["cards"]]
    meta = body["meta"]
    _times(meta, ("created", "updated"), "meta", found)
    held = max((number for card in cards if isinstance(card, dict) and isinstance(card.get("answer", {}), dict)
                for number in rulings(card)), default=0)
    if not isinstance(meta.get("last_ruling"), int) or meta["last_ruling"] < held:
        meta["last_ruling"] = held
        found.append(f"set last_ruling to {held} in meta")
    return {"meta": _in_order(meta, META_ORDER), "cards": cards}, found


def save_copy(original: str, name: str, moment: datetime) -> Path:
    """Write the original text to the private repair folder and return the copy's path; refuse when it cannot."""
    folder = Path(tempfile.gettempdir()) / "agent-tool-repair" / "decision_log"
    base = f"{moment.astimezone(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}-{name}"
    try:
        folder.mkdir(parents=True, exist_ok=True, mode=0o700)
        copy, number = folder / base, 0
        while copy.exists():
            number += 1
            copy = folder / f"{base}-{number}"
        descriptor = os.open(copy, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            handle.write(original)
    except OSError as error:
        raise FleetError("file_unreadable", f"the repair copy cannot be made, so {name} is unchanged: {error}",
                         subject=name) from error
    return copy
