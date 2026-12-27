"""Reading the log: `list`, `show`, and `check`.

Satisfies R-FLEET-011 (the open queue), R-FLEET-121 (`--since` and `--until` filter by when a card changed),
R-FLEET-244 and R-KEEP-003 (`--search` uses the shared rg-style matcher), R-FLEET-178 to R-FLEET-181 (a list holds
20 items unless `--all`, what was left out is its own field, and the summary is a field), R-OUT-004 and R-OUT-005,
R-STATE-052 (a deferred card is reported `due` once `revisit_at` passes, computed on read and never stored),
R-STATE-025 and OQ-07 (`check` tells open, deferred, answered, closed, and missing apart; an interim card is open
but a stale one, and a deferred card past `revisit_at`, make it exit `refused_retryable`), R-STATE-022 (open and
resolved are read through `states`), R-FLEET-020 (a read takes no lock and writes nothing).

The age after which an interim ruling is stale is `--interim-max-age` seconds, else
`DECISION_LOG_INTERIM_MAX_AGE_SECONDS`, else 604800; the shared `fleet_config` module will supply it later.
"""

from __future__ import annotations

import argparse
from collections.abc import Callable
from datetime import datetime

from agent_fleet_lib import records, text_matcher
from agent_fleet_lib.time_forms import parse as parse_instant

from . import cards, fixes, output, states, store, when
from .fixes import refuse
from .session import Session

DEFAULT_LIMIT = 20
DEFAULT_INTERIM_MAX_AGE = 604800
MAX_AGE_VARIABLE = "DECISION_LOG_INTERIM_MAX_AGE_SECONDS"
LISTED = ("open", "interim")


def is_due(card: dict, now: datetime) -> bool:
    """Return whether a deferred card's `revisit_at` has passed (computed on read, never stored)."""
    return card["status"] == states.DEFERRED and parse_instant(card["revisit_at"]) <= now


def changed_at(card: dict) -> str:
    """Return when the card last changed: the closing, the answer, the last status change, or its creation."""
    if "closed" in card:
        return card["closed"]["at"]
    if "answer" in card:
        return card["answer"]["at"]
    if card.get("historical") and len(card["history"]) == 1:
        return card["created"]
    return card["history"][-1]["at"]


def _text_of(card: dict) -> str:
    parts = [card["question"], card.get("context", ""), card.get("key", ""),
             *(option["text"] for option in card.get("options", ())), card.get("answer", {}).get("note", "")]
    return "\n".join(part for part in parts if part)


def _summary(card: dict, now: datetime) -> dict:
    found = {name: card[name] for name in ("letter", "type", "blocking", "session", "ask", "owner") if name in card}
    found.update({"status": card["status"], "question": card["question"], "changed_at": changed_at(card)})
    for name in ("revisit_at", "archived_at"):
        if card.get(name):
            found[name] = card[name]
    if is_due(card, now):
        found["due"] = True
    if "answer" in card:
        found["quote"] = card["answer"]["evidence"]["quote"]
        if "ruling" in card["answer"]:
            found["ruling"] = card["answer"]["ruling"]
    if card.get("historical"):
        found.update({"historical": True, "recorded_at": card["recorded_at"]})
    return found


def _status_test(session: Session, args: argparse.Namespace) -> Callable[[dict], bool]:
    """Return the status test: the `--status` values, else everything when a card is looked up, else the queue."""
    if args.status:
        chosen = [fixes.choice(session, "--status", status, ("all", *states.STATUSES)) for status in args.status]
        return (lambda card: True) if "all" in chosen else (lambda card: card["status"] in chosen)
    if args.ruling or args.session or args.key or args.due:
        return lambda card: True
    now = session.now()
    return lambda card: card["status"] in LISTED or is_due(card, now)


def _filters(session: Session, args: argparse.Namespace) -> list[Callable[[dict], bool]]:
    """Return the tests a card must pass to be listed."""
    now = session.now()
    matcher = text_matcher.from_args(args)
    since = when.parse_past(args.since, now) if args.since else None
    until = when.parse_past(args.until, now, end_of_day=True) if args.until else None
    ruling = fixes.ruling(session, args.ruling) if args.ruling else None
    kind = fixes.choice(session, "--type", args.type, ("decision", "question", "note")) if args.type else None
    return [
        _status_test(session, args),
        lambda card: not args.due or is_due(card, now),
        lambda card: args.key is None or card.get("key") == args.key,
        lambda card: args.session is None or card.get("session") == args.session,
        lambda card: kind is None or card["type"] == kind,
        lambda card: ruling is None or ruling in cards.rulings(card),
        lambda card: matcher is None or matcher.accepts(_text_of(card)),
        lambda card: since is None or parse_instant(changed_at(card)) >= since,
        lambda card: until is None or parse_instant(changed_at(card)) <= until,
    ]


def _nest(chosen: list[dict], now: datetime) -> list[dict]:
    letters = {card["letter"] for card in chosen}
    top = [{**_summary(card, now)} for card in chosen if card.get("parent") not in letters]
    for item in top:
        subs = [_summary(card, now) for card in chosen if card.get("parent") == item["letter"]]
        if subs:
            item["subquestions"] = subs
    return top


def list_cards(session: Session, args: argparse.Namespace) -> dict:
    """Print a summary of each matching card, 20 by default, with what was left out and a summary field."""
    body = store.view(session)
    tests = _filters(session, args)
    chosen = [card for card in body["cards"] if all(test(card) for test in tests)]
    if args.session:
        chosen = sorted(chosen, key=cards.ask_order)
    items = _nest(chosen, session.now())
    shown = records.capped(items, len(items) if args.all else DEFAULT_LIMIT, [*args.invocation, "--all"])
    counts = {status: sum(1 for card in chosen if card["status"] == status) for status in states.STATUSES}
    summary = {"matched": len(chosen), **{name: count for name, count in counts.items() if count},
               "text": f"{len(chosen)} cards"}
    return output.document(session, **shown, summary=summary)


def citation(session: Session, text: str) -> tuple[str, str | int]:
    """Return how a citation names a card: `("ruling", number)` for `<log-id>:<number>`, else `("letter", letter)`."""
    _, separator, rest = text.strip().rpartition(":")
    if rest.isdigit() and (separator or text.strip().isdigit()):
        return "ruling", fixes.ruling(session, text)
    return "letter", fixes.letter(session, "CITATION", text)


def show(session: Session, args: argparse.Namespace) -> dict:
    """Print the whole card, found by letter, by `<log-id>:<letter>`, or by ruling number."""
    body = store.view(session)
    if args.ruling is not None:
        how, value = "ruling", fixes.ruling(session, args.ruling)
    elif args.citation is not None:
        how, value = citation(session, args.citation)
    else:
        raise fixes.refuse("show needs a card letter or --ruling NUMBER", "CITATION", switch="CITATION")
    if how == "letter":
        card = cards.find(body["cards"], value)
    else:
        card = next((held for held in body["cards"] if value in cards.rulings(held)), None)
        if card is None:
            raise fixes.refuse(f"no card holds ruling {value}", value, switch="--ruling")
    shown = dict(card)
    if is_due(card, session.now()):
        shown["due"] = True
    return output.document(session, card=shown)


def _verdict(card: dict | None, now: datetime, max_age: int) -> tuple[str, str]:
    """Return the check result and the exit reason for a card, or for a missing one."""
    if card is None:
        return "missing", "refused_retryable"
    status = card["status"]
    if status == states.ANSWERED:
        return "answered", "refused_retryable"
    if states.is_resolved(card):
        return "closed_without_answer", "refused_retryable"
    if is_due(card, now):
        return "open", "refused_retryable"
    if status == states.DEFERRED:
        return "deferred", "success"
    aged = status == states.INTERIM and (now - parse_instant(card["interim"]["applied_at"])).total_seconds() > max_age
    return "open", "refused_retryable" if aged else "success"


def _seconds(value: object, source: str) -> int:
    """Return a count of seconds of zero or more; a value that is not one is refused, retryably."""
    try:
        seconds = int(str(value).strip())
    except ValueError:
        seconds = -1
    if seconds < 0:
        raise refuse(f"{source} {value!r} must be a whole number of seconds", source, switch=source)
    return seconds


def check(session: Session, args: argparse.Namespace) -> dict:
    """Report whether a letter names a card a blocker may still wait for, and exit by the verdict."""
    body = store.view(session)
    letter = fixes.letter(session, "LETTER", args.letter)
    card = next((held for held in body["cards"] if held["letter"] == letter), None)
    max_age = _seconds(args.interim_max_age, "--interim-max-age") if args.interim_max_age is not None else _seconds(
        session.environ.get(MAX_AGE_VARIABLE) or DEFAULT_INTERIM_MAX_AGE, MAX_AGE_VARIABLE)
    result, reason = _verdict(card, session.now(), max_age)
    report = {"letter": letter, "exists": card is not None, "status": card["status"] if card else None,
              "result": result}
    if card is not None and result == "open" and reason != "success":
        report["attention"] = "deferred_due" if card["status"] == states.DEFERRED else "interim_aged"
    return output.document(session, check=report, exit=reason)
