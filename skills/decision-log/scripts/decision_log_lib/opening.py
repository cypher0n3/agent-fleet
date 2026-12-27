"""Opening a card and promoting a question to a decision.

Satisfies R-FLEET-011 (a decision card holds options and a recommendation), R-STATE-050 (no silent default or
deadline: the card has neither), R-FLEET-074 (types, sessions, asks, sub-questions, follow-ups), R-FLEET-091
(a retried add returns the existing card), R-FLEET-240 (`--at` backdates a card, never into the future),
R-STATE-023 (a new card is `open` with one history entry), R-FMT-029 (`blocking`, the note fields, typed
`blocks`), OQ-13 (`supersedes`), OQ-14 (`type` may be `note`; no `kind`), R-FLEET-087 and R-FLEET-086 (option
input is cleaned; `--recommend` names an option), OQ-05 (a missing part is refused, retryably, naming the switch
that supplies it).
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass

from agent_fleet_lib.time_forms import format_instant

from . import cards, fixes, lifecycle, options, output, states, store, when
from .fixes import refuse
from .session import Session

NOTE_LEVELS = ("urgent", "fyi")


@dataclass(frozen=True)
class Request:
    """The cleaned input of one `add`: the question, the option texts, and the backdated creation time if any."""

    question: str
    texts: list[str]
    created: str | None


def _needs(condition: bool, message: str, switch: str) -> None:
    if not condition:
        raise refuse(message, switch, switch=switch)


def _recommendation(session: Session, args: argparse.Namespace, lettered: list[dict]) -> dict | None:
    _needs((args.recommend is None) == (args.reason is None), "--recommend and --reason go together",
           "--reason" if args.recommend else "--recommend")
    if args.recommend is None:
        return None
    _needs(bool(lettered), "--recommend needs options; give --option at least twice", "--option")
    chosen = options.resolve(session, lettered, args.recommend, "--recommend", may_add=False)
    return {"option": chosen.option, "reason": fixes.text(session, "--reason", args.reason)}


def _check_options(count: int, switch: str = "--option") -> None:
    _needs(count != 1, "a card holds no options or at least two; give --option again", switch)


def _same_request(card: dict, args: argparse.Namespace, request: Request) -> bool:
    return (card["status"] == "open" and card["type"] == args.type and card["question"] == request.question
            and [option["text"] for option in card.get("options", ())] == request.texts
            and (request.created is None or card.get("historical") and card["created"] == request.created))


def _existing(body: dict, args: argparse.Namespace, request: Request) -> dict | None:
    for card in body["cards"]:
        if args.key is not None:
            if card.get("key") == args.key and states.is_open(card):
                return card
        elif _same_request(card, args, request):
            return card
    return None


def _placement(session: Session, body: dict, args: argparse.Namespace) -> dict:
    found: dict = {}
    parent = cards.find(body["cards"], fixes.letter(session, "--parent", args.parent)) if args.parent else None
    if parent is not None:
        _needs("parent" not in parent and "session" in parent, f"card {parent['letter']} cannot hold sub-questions",
               "--parent")
        _needs(args.session in (None, parent["session"]), f"--session must be {parent['session']}, the parent's",
               "--session")
        found["parent"] = parent["letter"]
    session_name = parent["session"] if parent else args.session
    if session_name is not None:
        found = {"session": session_name, "ask": cards.ask_label(body["cards"], session_name, parent), **found}
    if args.follows:
        found["follows"] = cards.find(body["cards"], fixes.letter(session, "--follows", args.follows))["letter"]
    return found


def _note(session: Session, args: argparse.Namespace) -> dict | None:
    given = args.note_level or args.note_link or args.note_captain
    _needs(args.type == "note" or not given, "--note-level, --note-link, and --note-captain go with --type note",
           "--type")
    if args.type != "note":
        return None
    _needs(args.note_level is not None, "a note card needs --note-level urgent or fyi", "--note-level")
    record = {"level": fixes.choice(session, "--note-level", args.note_level, NOTE_LEVELS)}
    if args.note_link:
        record["link"] = args.note_link
    if args.note_captain:
        record["captain"] = session.address(args.note_captain, "--note-captain")
    return record


def _blocks(session: Session, given: list[str]) -> list[dict]:
    refs: list[dict] = []
    for text in given:
        ref = fixes.reference(session, text)
        if ref not in refs:
            refs.append(ref)
    return refs


def _checked(session: Session, args: argparse.Namespace, request: Request) -> tuple[list[dict], dict | None]:
    lettered = options.lettered(request.texts)
    _check_options(len(lettered))
    recommendation = _recommendation(session, args, lettered)
    if args.type == "note":
        _needs(not lettered and not args.recommend, "a note card holds no options", "--option")
    elif args.type == "decision":
        _needs(len(lettered) >= 2, "a decision needs --option at least twice", "--option")
        _needs(recommendation is not None, "a decision needs --recommend and --reason", "--recommend")
    else:
        _needs(bool(args.owner), "a question needs --owner", "--owner")
        _needs(bool(args.context), "a question needs --context", "--context")
    return lettered, recommendation


def _build(session: Session, body: dict, args: argparse.Namespace, request: Request) -> dict:
    lettered, recommendation = _checked(session, args, request)
    now = session.stamp()
    card: dict = {"letter": cards.next_letter(body["cards"]), "type": args.type, "blocking": bool(args.blocking),
                  **({"key": args.key} if args.key else {}), **_placement(session, body, args),
                  "question": request.question}
    if args.context:
        card["context"] = fixes.text(session, "--context", args.context)
    if args.owner:
        card["owner"] = session.address(args.owner, "--owner")
    if args.supersedes:
        card["supersedes"] = sorted({fixes.letter(session, "--supersedes", given) for given in args.supersedes},
                                    key=cards.letter_number)
    card.update({"options": lettered} if lettered else {})
    card.update({"recommendation": recommendation} if recommendation else {})
    card["status"] = "open"
    if args.requester:
        card["requester"] = session.address(args.requester, "--requester")
    if args.blocks:
        card["blocks"] = _blocks(session, args.blocks)
    note = _note(session, args)
    card.update({"note": note} if note else {})
    card["created"] = request.created or now
    if request.created:
        card.update({"historical": True, "recorded_at": now})
    card.update({"history": [{"status": "open", "at": now, "actor": session.recorder(args.by)}],
                 "archived_at": None, "followed_up_at": None})
    return cards.ordered(card)


def _backdate(session: Session, given: str | None) -> str | None:
    if given is None:
        return None
    moment = when.parse_past(given, session.now())
    _needs(moment <= session.now(), f"--at {given} is in the future", "--at")
    return format_instant(moment)


def add(session: Session, args: argparse.Namespace) -> dict:
    """Open a card, or report the open card that already holds the same key or the same request."""
    args.type = fixes.choice(session, "--type", args.type, ("decision", "question", "note"))
    request = Request(fixes.text(session, "QUESTION", args.question),
                      options.clean_texts(session, args.option or []), _backdate(session, args.at))
    made: dict = {}

    def change(body: dict) -> None:
        found = _existing(body, args, request)
        made["card"], made["created"] = (found, False) if found else (_build(session, body, args, request), True)
        if not found:
            lifecycle.require_answered(body["cards"], made["card"].get("supersedes", []))
            for letter in made["card"].get("supersedes", ()):
                lifecycle.supersede(session, cards.find(body["cards"], letter), made["card"]["letter"], args.by)
            body["cards"].append(made["card"])

    store.mutate(session, change)
    card = made["card"]
    outcome = "created" if made["created"] else "unchanged"
    fields = {"letter": card["letter"], **({"ask": card["ask"]} if made["created"] and "ask" in card else {}),
              "created": made["created"]}
    return output.document(session, result=output.result(session, outcome, card["letter"]), **fields)


def promote(session: Session, args: argparse.Namespace) -> dict:
    """Turn an open question into a decision; the result must hold what a decision needs, or nothing is written."""
    letter = fixes.letter(session, "LETTER", args.letter)

    def change(body: dict) -> None:
        card = cards.find(body["cards"], letter)
        _needs(card["type"] == "question" and states.is_open(card), f"card {letter} is not an open question", "LETTER")
        if args.option:
            texts = options.clean_texts(session, args.option)
            _check_options(len(texts))
            card["options"] = options.lettered(texts)
            card.pop("recommendation", None)
        if args.recommend is not None or args.reason is not None:
            card["recommendation"] = _recommendation(session, args, card.get("options", []))
        _needs(len(card.get("options", ())) >= 2, "a decision needs options; give --option at least twice",
               "--option")
        _needs("recommendation" in card, "a decision needs --recommend and --reason", "--recommend")
        card["type"] = "decision"

    store.mutate(session, change)
    return output.document(session, result=output.result(session, "updated", letter,
                                                         [{"field": "type", "old": "question", "new": "decision"}]),
                           letter=letter)
