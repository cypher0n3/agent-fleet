"""Recording an answer: evidence, option resolution, ruling numbers, and interim result.

Satisfies R-FLEET-086 (`--option` resolves an option reference and adds an option when the operator chose
something new, keeping the earlier list in `option_history`), R-FMT-029 (evidence `where` is a kind and a
reference), R-FLEET-035 (a ruling stands on a quoted statement: `--evidence` is required and never derived),
R-FMT-021 (a ruling number is `last_ruling + 1`, never reused), R-STATE-049 (an answer to an interim card says
whether it confirms or overrides the interim ruling), R-STATE-023 and R-STATE-024 (a status change through the
card table, with history), R-FLEET-080 (`--evidence-where` and `--evidence-when` are derived when absent),
OQ-05 (a missing part that cannot be derived is a retryable refusal).

The recorded agent address (`recorded_by.agent`) is the caller's name@fleet from the shared `caller` module, left
out when the working directory is in no agent home (R-FLEET-069).
"""

from __future__ import annotations

import argparse
from datetime import timedelta

from agent_fleet_lib.errors import remedy
from agent_fleet_lib.time_forms import format_instant

from . import cards, fixes, options, output, states, store, when
from .fixes import refuse
from .session import Session

SKEW = timedelta(minutes=5)


def _evidence(session: Session, args: argparse.Namespace) -> dict:
    quote = fixes.text(session, "--evidence", args.evidence)
    if args.evidence_where:
        where = fixes.evidence_where(session, args.evidence_where)
    elif session.pane():
        where = {"kind": "pane", "ref": session.pane()}
        session.note("defaulted", "--evidence-where", None, f"pane:{where['ref']}")
    else:
        raise refuse("--evidence-where is needed outside herdr, as KIND:REF", "--evidence-where",
                     [remedy("say where the words were given", ["--evidence-where", "session:NAME"])])
    moment = when.parse_past(args.evidence_when, session.now()) if args.evidence_when else session.now()
    if moment > session.now() + SKEW:
        raise refuse(f"--evidence-when {args.evidence_when} is in the future", args.evidence_when,
                     switch="--evidence-when")
    if not args.evidence_when:
        session.note("defaulted", "--evidence-when", None, format_instant(moment))
    return {"quote": quote, "where": where, "when": format_instant(moment)}


def _chosen(session: Session, card: dict, args: argparse.Namespace) -> str | None:
    """Return the option id the answer names, adding an option to the card when the answer chose a new one."""
    if args.option is None and args.option_text is None:
        return None
    current = card.get("options", [])
    if args.option is None:
        found = options.add(session, current, fixes.text(session, "--option-text", args.option_text))
        given = args.option_text
    else:
        found = options.resolve(session, current, args.option, "--option", may_add=True)
        given = args.option
        if found.added_text is None and args.option_text and not options.same(
                args.option_text, next(o["text"] for o in current if o["id"] == found.option)):
            raise refuse(f"--option {args.option} names option {found.option}, and --option-text would add another; "
                         "give one of them", args.option_text, [
                             remedy("answer the existing option", ["--option", found.option]),
                             remedy("add the text as a new option", ["--option-text", args.option_text])])
    if found.added_text is not None:
        text = args.option_text or found.added_text
        card.setdefault("option_history", []).append({"at": session.stamp(), "options": list(current), "given": given})
        card["options"] = [*current, {"id": found.option, "text": text}]
    return found.option


def _interim_result(session: Session, card: dict, args: argparse.Namespace, option: str | None) -> str | None:
    if "interim" not in card:
        return None
    if args.interim_result:
        return fixes.choice(session, "--interim-result", args.interim_result, ("confirms", "overrides"))
    if option is None:
        raise refuse("the card holds an interim ruling, so the answer must say whether it confirms or overrides it",
                     "--interim-result", [remedy("say which", ["--interim-result", "confirms"])],
                     candidates=["confirms", "overrides"])
    result = "confirms" if option == card["interim"]["option"] else "overrides"
    session.note("defaulted", "--interim-result", None, result)
    return result


def _answer(session: Session, card: dict, args: argparse.Namespace) -> dict:
    option = _chosen(session, card, args)
    if option is None and not args.note:
        raise refuse("an answer needs --option or --note", "--option",
                     [remedy("name the chosen option", ["--option", "A"])])
    given: dict = {}
    if option:
        given["option"] = option
    if args.note:
        given["note"] = fixes.text(session, "--note", args.note)
    if args.by:
        given["by"] = session.address(args.by, "--by")
    result = _interim_result(session, card, args, option)
    return {**given, "_result": result}


def _stamp_answer(session: Session, body: dict, card: dict, args: argparse.Namespace, held: dict) -> dict:
    result = held.pop("_result")
    full = dict(held)
    if card["type"] == "decision" or args.operator:
        body["meta"]["last_ruling"] += 1
        full["ruling"] = body["meta"]["last_ruling"]
    if args.record:
        full["record"] = args.record
    if result:
        full["interim_result"] = result
    agent = session.agent()
    recorded_by = {**({"agent": agent} if agent else {}), "pane": session.pane()}
    full.update({"evidence": _evidence(session, args), "recorded_by": recorded_by, "at": session.stamp()})
    return full


def answer(session: Session, args: argparse.Namespace) -> dict:
    """Record the owner's answer to a card; an answered card is final."""
    fixes.require(args.evidence, "--evidence", "QUOTE")
    held: dict = {}

    def change(body: dict) -> None:
        card = held["card"] = cards.find(body["cards"], fixes.letter(session, "LETTER", args.letter))
        if card["status"] == states.ANSWERED:
            raise cards.refuse_final(card)
        recorded = _stamp_answer(session, body, card, args, _answer(session, card, args))
        states.set_status(card, states.ANSWERED, at=session.stamp(), actor=session.recorder(args.by))
        card["answer"] = recorded

    store.mutate(session, change)
    card = held["card"]
    fields = {"letter": card["letter"], "status": card["status"]}
    if "ruling" in card["answer"]:
        fields["ruling"] = card["answer"]["ruling"]
    return output.document(session, result=output.result(session, "updated", card["letter"]), **fields)
