"""Cards: their letters, their key order, and how a card is found.

Satisfies R-FLEET-011 (one card per decision), R-FMT-008 (one list of cards, oldest first), R-FMT-022 (a
letter is never reused; the next letter follows the highest held), R-FLEET-074 (letters, asks, and sessions
as the specification fixes them), R-OUT-008 (an unknown letter is a retryable error naming the nearest
choices).
"""

from __future__ import annotations

import string

from agent_fleet_lib.errors import FleetError, remedy

from .fixes import refuse

FIELD_ORDER = (
    "letter", "type", "blocking", "key", "session", "ask", "parent", "follows", "supersedes", "question", "context",
    "owner", "options", "option_history", "recommendation", "status", "requester", "blocks", "note", "created",
    "historical", "recorded_at", "interim", "revisit_at", "answer", "closed", "history", "archived_at",
    "followed_up_at")
MAX_SUBQUESTIONS = 26


def letter_number(letter: str) -> int:
    """Return the position of a letter in spreadsheet-column order: A is 1, Z is 26, AA is 27."""
    number = 0
    for char in letter:
        number = number * 26 + string.ascii_uppercase.index(char) + 1
    return number


def letter_for(number: int) -> str:
    """Return the letter at a position in spreadsheet-column order."""
    letter = ""
    while number:
        number, rest = divmod(number - 1, 26)
        letter = string.ascii_uppercase[rest] + letter
    return letter


def next_letter(cards: list[dict]) -> str:
    """Return the letter after the highest one held, or `A` for an empty log."""
    return letter_for(max((letter_number(card["letter"]) for card in cards), default=0) + 1)


def in_order(mapping: dict, order: tuple[str, ...]) -> dict:
    """Put the keys of `mapping` in `order` (other keys after, as they were), in place, and return it.

    The move goes below the mapping's own `pop`, so a read-in mapping keeps the comments and spelling of its keys.
    """
    names = [*(name for name in order if name in mapping), *(name for name in mapping if name not in order)]
    if names != list(mapping):
        for name in names:
            dict.__setitem__(mapping, name, dict.pop(mapping, name))
    return mapping


def ordered(card: dict) -> dict:
    """Return the card with its keys in the order the specification fixes (a key outside the list goes last)."""
    return in_order(card, FIELD_ORDER)


def find(cards: list[dict], letter: str) -> dict:
    """Return the card that holds `letter`, or raise `card_unknown` listing the letters held."""
    for card in cards:
        if card["letter"] == letter:
            return card
    raise FleetError("card_unknown", f"no card holds the letter {letter}", subject=letter,
                     candidates=[card["letter"] for card in cards])


def ask_label(cards: list[dict], session: str, parent: dict | None) -> str:
    """Return the next ask label of a session: `Q<n>` after the highest, or a parent's label and the next letter."""
    if parent is not None:
        taken = sum(1 for card in cards if card.get("parent") == parent["letter"])
        if taken >= MAX_SUBQUESTIONS:
            raise refuse(f"card {parent['letter']} already holds {MAX_SUBQUESTIONS} sub-questions", parent["letter"])
        return f"{parent['ask']}{string.ascii_lowercase[taken]}"
    numbers = [int(card["ask"][1:]) for card in cards
               if card.get("session") == session and "parent" not in card]
    return f"Q{max(numbers, default=0) + 1}"


def ask_order(card: dict) -> tuple[int, str]:
    """Return the sort key of a session card: its number, then its sub-question letter."""
    label = card["ask"]
    digits = "".join(char for char in label[1:] if char.isdigit())
    return int(digits), label[1 + len(digits):]


def rulings(card: dict) -> list[int]:
    """Return the ruling number the card's answer holds, as a list of zero or one."""
    return [card["answer"]["ruling"]] if "ruling" in card.get("answer", {}) else []


def refuse_final(card: dict) -> FleetError:
    """Return the refusal for a change to an answered card: it is final, and a new card supersedes it (OQ-13)."""
    return refuse(f"card {card['letter']} is answered, which is final; replace it with a new card", card["letter"],
                  [remedy("open a new card that supersedes it", ["add", "QUESTION", "--supersedes", card["letter"]])])
