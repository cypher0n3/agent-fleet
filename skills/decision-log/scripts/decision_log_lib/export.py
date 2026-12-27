"""Exporting a session as Markdown for the document it refines.

Satisfies R-FLEET-074 (the session's cards in ask order, as a `Resolved Questions` section with lists and no
tables, one sentence a line, so the text passes the Markdown lint), R-FMT-029 (an evidence place is printed from
its kind and reference), R-OUT-001 (export is the one command whose output is Markdown, by design), R-OUT-008
(a session with no cards is a retryable error).
"""

from __future__ import annotations

import argparse
import re

from . import cards, fixes, store
from .session import Session

_SENTENCE_END = re.compile(r"(?<=[.!?])\s+(?=[A-Z`])")


def _lines(text: str, indent: str) -> list[str]:
    """Return text as list-item lines, each sentence on its own line, continuation lines indented."""
    pieces = [piece for part in text.splitlines() for piece in _SENTENCE_END.split(part.strip()) if piece]
    return [f"{indent}{piece}" for piece in pieces]


def _item(label: str, text: object) -> list[str]:
    first, *rest = _lines(str(text), "") or [""]
    return [f"- {label}: {first}", *(f"  {line}" for line in rest)]


def _answer(label: str, answer: dict) -> list[str]:
    found = [f"- {label}:"]
    if "option" in answer:
        found.append(f"  - Option: {answer['option']}")
    if "note" in answer:
        found += [f"  - Note: {line}" for line in _lines(answer["note"], "")[:1]]
        found += [f"    {line}" for line in _lines(answer["note"], "")[1:]]
    if "ruling" in answer:
        found.append(f"  - Ruling: {answer['ruling']}")
    if "by" in answer:
        found.append(f"  - Answered by: {answer['by']}")
    evidence = answer["evidence"]
    found.append(f"  - Evidence: {evidence['quote'].splitlines()[0] if evidence['quote'] else ''}")
    found.append(f"  - Given at: {evidence['where']['kind']}:{evidence['where']['ref']}, {evidence['when']}")
    return found


def _card(session: Session, card: dict) -> list[str]:
    level = "####" if "parent" in card else "###"
    found = [f"{level} {card['ask']}", "",
             f"- Card: {session.log_id}:{card['letter']}", f"- Type: {card['type']}", f"- Status: {card['status']}"]
    if "follows" in card:
        found.append(f"- Follows: {session.log_id}:{card['follows']}")
    found += _item("Question", card["question"])
    if "context" in card:
        found += _item("Context", card["context"])
    if "owner" in card:
        found.append(f"- Owner: {card['owner']}")
    if card.get("options"):
        recommended = card.get("recommendation", {}).get("option")
        found.append("- Options:")
        found += [f"  - {option['id']}: {option['text']}{' (recommended)' if option['id'] == recommended else ''}"
                  for option in card["options"]]
    if "recommendation" in card:
        found += _item("Recommendation reason", card["recommendation"]["reason"])
    if "interim" in card:
        found += _item("Interim ruling", f"{card['interim']['option']}, {card['interim']['reason']}")
    if "answer" in card:
        found += _answer("Answer", card["answer"])
    if "closed" in card:
        found += _item("Closed", card["closed"]["note"])
    return [*found, ""]


def export(session: Session, args: argparse.Namespace) -> str:
    """Return the session as a Markdown section titled `Resolved Questions`."""
    body = store.view(session)
    chosen = [card for card in body["cards"] if card.get("session") == args.session]
    if not chosen:
        raise fixes.refuse(f"the session {args.session!r} holds no cards", args.session, switch="--session",
                           candidates=sorted({card["session"] for card in body["cards"] if "session" in card}))
    lines = ["## Resolved Questions", "",
             f"The questions of session `{args.session}` in decision log `{session.log_id}`, "
             "in the order they were asked.", ""]
    for card in sorted(chosen, key=cards.ask_order):
        lines += _card(session, card)
    return "\n".join(lines).rstrip("\n") + "\n"
