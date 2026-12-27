"""The rules of a decision log that the schema subset cannot express.

Satisfies R-FMT-008 (one list; the status says open or resolved), R-FMT-021 (ruling numbers never exceed the
counter), R-FMT-022 and R-STATE-023 (the status equals the last history entry), R-STATE-048 to R-STATE-052
(interim, deferred, answered, and closed data sit exactly with their statuses; no silent default exists),
R-FMT-024 (a file that breaks a rule is refused before it is written), R-OUT-008 (the error lists problems).

Each rule is a function of one card that returns problem codes; `problems` adds the rules across cards.
"""

from __future__ import annotations

from collections.abc import Callable

from agent_fleet_lib.errors import FleetError

from . import states
from .cards import rulings

MAX_PROBLEMS = 20
CLOSING = ("withdrawn", "superseded", "duplicate")


def _shape(card: dict) -> list[str]:
    found = []
    if card["type"] == "decision":
        found += [f"decision_needs_{name}" for name in ("options", "recommendation") if not card.get(name)]
        found += ["decision_has_no_ruling" for answer in [card.get("answer", {"ruling": 0})] if "ruling" not in answer]
    elif card["type"] == "question":
        found += [f"question_needs_{name}" for name in ("owner", "context") if name not in card]
    if len(card.get("options", ())) > 26:
        found.append("too_many_options")
    if ("session" in card) != ("ask" in card):
        found.append("session_and_ask_go_together")
    if ("historical" in card) != ("recorded_at" in card):
        found.append("historical_and_recorded_at_go_together")
    if (card["type"] == "note") != ("note" in card):
        found.append("note_goes_with_type_note")
    return found


def _status(card: dict) -> list[str]:
    status = card["status"]
    held = {"closed": status in CLOSING, "revisit_at": status == "deferred"}
    held["answer"] = status == "answered" or ("answer" in card and status == "superseded")
    found = [f"{name}_does_not_fit_status" for name, wanted in held.items() if (name in card) != wanted]
    if status == "interim" and "interim" not in card:
        found.append("interim_missing")
    if "answer" in card and ("interim_result" in card["answer"]) != ("interim" in card):
        found.append("interim_result_goes_with_interim")
    if not card["history"] or card["history"][-1]["status"] != status:
        found.append("status_differs_from_history")
    return found


def _options(card: dict) -> list[str]:
    ids = [option["id"] for option in card.get("options", ())]
    named = [answer["option"] for answer in [card.get("answer", {})] if "option" in answer]
    named += [card["recommendation"]["option"]] if "recommendation" in card else []
    named += [card["interim"]["option"]] if "interim" in card else []
    found = ["option_not_on_card" for option in named if option not in ids]
    for entry in card.get("option_history", ()):
        before = [option["id"] for option in entry["options"]]
        if ids[:len(before)] != before:
            found.append("option_history_not_a_prefix")
    return found


def _closing(card: dict, letters: set[str]) -> list[str]:
    found = []
    closed = card.get("closed", {})
    for name, status in (("superseded_by", "superseded"), ("duplicate_of", "duplicate")):
        target = closed.get(name)
        if (target is not None) != (card["status"] == status):
            found.append(f"{name}_does_not_fit_status")
        elif target is not None and target not in letters - {card["letter"]}:
            found.append(f"{name}_names_no_other_card")
    return found


def _links(card: dict, by_letter: dict[str, dict]) -> list[str]:
    found = []
    if "follows" in card and card["follows"] not in by_letter:
        found.append("follows_names_no_card")
    if "supersedes" in card and (not card["supersedes"] or any(
            name not in by_letter or name == card["letter"] for name in card["supersedes"])):
        found.append("supersedes_names_no_other_card")
    if "parent" in card:
        parent = by_letter.get(card["parent"])
        if parent is None or "parent" in parent or parent.get("session") != card.get("session"):
            found.append("parent_is_not_a_top_level_card_of_the_session")
    return found


def _card_problems(card: dict, by_letter: dict[str, dict]) -> list[str]:
    rules: tuple[Callable[[dict], list[str]], ...] = (
        _shape, _status, _options, lambda c: _closing(c, set(by_letter)), lambda c: _links(c, by_letter))
    return [problem for rule in rules for problem in rule(card)]


def _file_problems(body: dict, by_letter: dict[str, dict]) -> list[dict]:
    cards = body["cards"]
    found = []
    if len(by_letter) != len(cards):
        found.append({"path": ".cards", "problem": "letters_repeat"})
    numbers = [number for card in cards for number in rulings(card)]
    if len(numbers) != len(set(numbers)) or any(number > body["meta"]["last_ruling"] for number in numbers):
        found.append({"path": ".meta.last_ruling", "problem": "rulings_repeat_or_exceed_the_counter"})
    keys = [card["key"] for card in cards if "key" in card and states.is_open(card)]
    if len(keys) != len(set(keys)):
        found.append({"path": ".cards", "problem": "two_open_cards_hold_one_key"})
    return found


def problems(body: dict) -> list[dict]:
    """Return every rule the body breaks, each as a record of its path and a code."""
    by_letter = {card["letter"]: card for card in body["cards"]}
    found = _file_problems(body, by_letter)
    for index, card in enumerate(body["cards"]):
        found += [{"path": f".cards[{index}]", "letter": card["letter"], "problem": code}
                  for code in _card_problems(card, by_letter)]
    return found


def validate(body: dict, subject: str, code: str = "validation_failed") -> None:
    """Raise `code` (`file_invalid` for a stored file) naming the first problems when the body breaks a rule."""
    found = problems(body)
    if found:
        raise FleetError(code, f"{subject} breaks the decision log rules", subject=subject,
                         problem_count=len(found), problems=found[:MAX_PROBLEMS])
