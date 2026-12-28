"""Changing a card's status: interim ruling, deferral, reopening, superseding, closing, archiving, and follow-up.

Satisfies R-STATE-023 and R-STATE-024 (every change goes through the card table and adds a history entry; a
refused change writes nothing), R-STATE-048 (an interim ruling records the option, the reason, who applied it,
and when), R-STATE-050 (no silent default exists to apply), R-STATE-051 (archiving and follow-up set dated fields
and leave the card in the one list), R-STATE-052 (a deferred card names `revisit_at`), R-STATE-024 and OQ-13
(`answered` is final: no reopen, and a new card supersedes it through the guarded `supersede` event), R-FLEET-011
(`close --key` lets a requester close what it opened), OQ-05 (a refusal is retryable and names the remedy).
"""

from __future__ import annotations

import argparse

from agent_fleet_lib.errors import FleetError, remedy
from agent_fleet_lib.time_forms import format_instant

from . import cards, fixes, options, output, states, store, when
from .fixes import refuse
from .session import Session


def _one(session: Session, body: dict, args: argparse.Namespace) -> dict:
    return cards.find(body["cards"], fixes.letter(session, "LETTER", args.letter))


def _reply(session: Session, card: dict, **fields: object) -> dict:
    return output.document(session, result=output.result(session, "updated", card["letter"]),
                           letter=card["letter"], status=card["status"], **fields)


def interim(session: Session, args: argparse.Namespace) -> dict:
    """Record an interim ruling: the agent acted on `--option` before the owner answered."""
    fixes.require(args.option, "--option", "A")
    fixes.require(args.reason, "--reason", "TEXT")
    held: dict = {}

    def change(body: dict) -> None:
        card = held["card"] = _one(session, body, args)
        chosen = options.resolve(session, card.get("options", []), args.option, "--option", may_add=False)
        recorder = session.recorder(args.by)
        states.set_status(card, states.INTERIM, at=session.stamp(), actor=recorder)
        card["interim"] = {"option": chosen.option, "reason": fixes.text(session, "--reason", args.reason),
                           "applied_by": recorder, "at": session.stamp()}

    store.mutate(session, change)
    return _reply(session, held["card"], interim=held["card"]["interim"])


def defer(session: Session, args: argparse.Namespace) -> dict:
    """Put an open card off until `revisit_at`."""
    fixes.require(args.until, "--until", "7d")
    held: dict = {}

    def change(body: dict) -> None:
        card = held["card"] = _one(session, body, args)
        moment = when.parse(args.until, session.now())
        if moment <= session.now():
            raise refuse(f"--until {args.until} is not in the future", args.until, switch="--until",
                         remedies=[remedy("give a later time or a duration such as 7d", ["--until", "7d"])])
        states.set_status(card, states.DEFERRED, at=session.stamp(), actor=session.recorder(args.by),
                          note=args.note and fixes.text(session, "--note", args.note))
        card["revisit_at"] = format_instant(moment)

    store.mutate(session, change)
    return _reply(session, held["card"], revisit_at=held["card"]["revisit_at"])


def reopen(session: Session, args: argparse.Namespace) -> dict:
    """Return a deferred card to open; an answered card is final and is refused, naming the supersede remedy."""
    held: dict = {}

    def change(body: dict) -> None:
        card = held["card"] = _one(session, body, args)
        if card["status"] == states.ANSWERED:
            raise cards.refuse_final(card)
        states.set_status(card, states.OPEN, at=session.stamp(), actor=session.recorder(args.by),
                          note=args.note and fixes.text(session, "--note", args.note))

    store.mutate(session, change)
    return _reply(session, held["card"])


def require_answered(cards_held: list[dict], letters: list[str]) -> None:
    """Refuse the whole command, before any change, when a card `--supersedes` names is not answered (OQ-13).

    A card that is not answered is closed with `close --superseded-by`, not replaced.
    """
    for letter in letters:
        card = cards.find(cards_held, letter)
        if card["status"] != states.ANSWERED:
            raise refuse(f"card {letter} is {card['status']}, not answered; only an answered card is superseded "
                         "by a new card", letter, [remedy(f"close card {letter} as superseded by the new card",
                                                          ["close", letter, "--superseded-by", "LETTER"])],
                         switch="--supersedes")


def supersede(session: Session, card: dict, by_letter: str, by: str | None) -> None:
    """Move an answered card to superseded by the new card `by_letter`, through the guarded move."""
    if card["letter"] == by_letter:
        raise refuse("a card cannot replace itself", by_letter, switch="--supersedes")
    reason = f"superseded by card {by_letter}"
    states.set_status(card, states.SUPERSEDED, at=session.stamp(), actor=session.recorder(by), note=reason,
                      guard=states.SUPERSEDE)
    card["closed"] = {"note": reason, "at": session.stamp(), "superseded_by": by_letter}


def _close_one(session: Session, card: dict, args: argparse.Namespace, status: str, target: str | None) -> None:
    if card["status"] == states.ANSWERED:
        raise cards.refuse_final(card)
    reason = fixes.text(session, "--reason", args.reason)
    states.set_status(card, status, at=session.stamp(), actor=session.recorder(args.by), note=reason)
    closed = {"note": reason, "at": session.stamp()}
    if target:
        closed["superseded_by" if status == "superseded" else "duplicate_of"] = target
    card["closed"] = closed


def close(session: Session, args: argparse.Namespace) -> dict:
    """Close a card without an answer: withdrawn, superseded by another card, or a duplicate of one."""
    fixes.require(args.reason, "--reason", "TEXT")
    status = "superseded" if args.superseded_by else "duplicate" if args.duplicate_of else "withdrawn"
    chosen = [name for name in (args.superseded_by, args.duplicate_of) if name]
    if len(chosen) > 1 or (args.key and chosen) or bool(args.letter) == bool(args.key):
        raise refuse("give one of LETTER or --key, and at most one of --superseded-by and --duplicate-of",
                     args.letter or args.key, switch="--key")
    closed: list[str] = []

    def change(body: dict) -> None:
        target = fixes.letter(session, "--superseded-by" if args.superseded_by else "--duplicate-of",
                              chosen[0]) if chosen else None
        if target:
            cards.find(body["cards"], target)
        victims = ([card for card in body["cards"] if card.get("key") == args.key and states.is_open(card)]
                   if args.key else [_one(session, body, args)])
        for card in victims:
            if card["letter"] == target:
                raise refuse("a card cannot replace itself", target, switch="--superseded-by")
            _close_one(session, card, args, status, target)
            closed.append(card["letter"])

    store.mutate(session, change)
    outcome = "updated" if closed else "unchanged"
    return output.document(session, result=output.result(session, outcome, ",".join(closed) or args.key),
                           status=status, closed=closed)


def _resolved_cards(session: Session, body: dict, args: argparse.Namespace, field: str) -> list[dict]:
    if not args.letter:
        return [card for card in body["cards"] if states.is_resolved(card) and card.get(field) is None]
    picked = [cards.find(body["cards"], fixes.letter(session, "LETTER", letter)) for letter in args.letter]
    for card in picked:
        if states.is_open(card):
            raise FleetError("transition_refused", f"card {card['letter']} is {card['status']}, not resolved",
                             subject=card["letter"], current=card["status"], requested=field)
    return picked


def _stamped(session: Session, args: argparse.Namespace, field: str) -> dict:
    done: list[str] = []

    def change(body: dict) -> None:
        stamp = session.stamp()
        for card in _resolved_cards(session, body, args, field):
            if card.get(field) is None:
                card[field] = stamp
                done.append(card["letter"])

    store.mutate(session, change)
    return output.document(session, result=output.result(session, "updated" if done else "unchanged",
                                                         ",".join(done) or "none"), letters=done)


def archive(session: Session, args: argparse.Namespace) -> dict:
    """Set `archived_at` on resolved cards; a card that is not resolved is refused, naming its status."""
    return _stamped(session, args, "archived_at")


def follow_up(session: Session, args: argparse.Namespace) -> dict:
    """Set `followed_up_at` on resolved cards once their follow-up is done."""
    return _stamped(session, args, "followed_up_at")
