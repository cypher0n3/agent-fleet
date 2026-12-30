"""The decision log, kind agent-fleet-decision-log (docs/specs/decision-log.md, Storage, Card, and Card Status).

Card ids are `D-` and ruling ids `U-` followed by a lowercase hex counter in digit pairs (`D-01`, ..., `D-ff`,
`D-0100`); `meta.last_card` and `meta.last_ruling` hold the bare hex counter, written quoted. Rules that tie
fields together are checked by the tool, not here: unique card ids none above `meta.last_card` and unique ruling
ids none above `meta.last_ruling` (id counters, never reduced); at most one unresolved card per key; `answer` only
when answered (or answered then superseded); `closed` only when withdrawn, superseded, or duplicate; a decision holds \
2 to 26
options, a recommendation, and a ruling on every answer; a question holds an owner and context; a `ruling` card
holds a `statement`, an `evidence` with a non-empty quote, a ruling id, and status `answered` or `superseded`,
and no `question`, `options`, `recommendation`, or `answer`; `status` equals the last `history` status (the first
entry is the card's creation); `supersedes` and `closed.replaced_by` name each other for a superseded card;
`follows` names an existing card; `blocks`, when present, is non-empty (a card is blocking exactly when it holds
one), and its `task` and `card` refs name existing items when the card is added; `revisit_at` exactly while
`deferred`; `archived_at` only on a resolved card; the keys of `options` are single uppercase letters, and the
recommendation and each answer name existing option letters.
"""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import Field

from .common import CardId, EvidenceWhere, HexId, Identity, Instant, Record, RulingId, Text

OptionId = Annotated[str, Field(pattern=r"^[A-Z]$")]
LogId = Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9._-]*$")]
Status = Literal["open", "interim", "deferred", "answered", "withdrawn", "superseded", "duplicate"]


class Recommendation(Record):
    """The option the agent recommends and why."""

    option: OptionId
    reason: Text


class HistoryEntry(Record):
    """One status change of a card, with its time, actor, and note."""

    status: Status
    at: Instant
    actor: Identity
    note: Text | None = None


class Interim(Record):
    """An interim ruling applied before the owner answers."""

    option: OptionId
    reason: Text
    applied_by: Identity
    at: Instant


class BlockRef(Record):
    """A typed reference whose type is from `card_ref_types`.

    `task`, `card`, `issue`, and `pull_request` name an item. `fleet` (id: the fleet name) blocks all of that fleet's
    work; `system` (id: the component, such as `budget:<pool>`, `monitor`, `herdr`, or `send:<captain>`) blocks that
    component of the system.
    """

    type: Literal["task", "card", "issue", "pull_request", "fleet", "system"]
    id: Text
    tracker: Text | None = None
    url: Text | None = None


class Evidence(Record):
    """The owner's quoted words that back a ruling, with where and when they were said."""

    quote: Text
    where: EvidenceWhere
    when: Instant


class RecordedBy(Record):
    """The agent that recorded a ruling."""

    agent: Text | None = None


class Answer(Record):
    """The owner's answer to a card: the option chosen, who gave it, and its evidence."""

    option: OptionId | None = None
    note: Text | None = None
    by: Text | None = None
    ruling: RulingId | None = None
    record: Text | None = None
    evidence: Evidence
    recorded_by: RecordedBy
    at: Instant
    interim_result: Literal["confirms", "overrides"] | None = None


class Revision(Record):
    """Answer values replaced by `answer --revise` (Q-REVISE)."""
    replaced: Answer
    recorded_by: RecordedBy
    at: Instant


class Closed(Record):
    """Why and when a card was closed, and the card that replaced it."""

    note: Text | None = None
    replaced_by: CardId | None = None
    at: Instant


class Card(Record):
    """One decision, question, or ruling card of a decision log."""

    id: CardId
    type: Literal["decision", "question", "ruling"]
    key: Text | None = None
    follows: CardId | None = None
    question: Text | None = None
    statement: Text | None = None
    evidence: Evidence | None = None
    scope: Text | None = None
    tags: list[Text] | None = None
    ruling: RulingId | None = None
    context: Text | None = None
    owner: Text | None = None
    options: dict[str, Text] | None = Field(None, description="Option letter (one uppercase letter) to option text.")
    recommendation: Recommendation | None = None
    status: Status
    history: list[HistoryEntry]
    interim: Interim | None = None
    revisit_at: Instant | None = None
    archived_at: Instant | None = None
    supersedes: list[CardId] | None = None
    requester: Text | None = None
    blocks: list[BlockRef] | None = None
    answer: Answer | None = None
    revisions: list[Revision] | None = None
    closed: Closed | None = None


class Meta(Record):
    """The decision log's identity, dates, and last card and ruling counters."""

    id: LogId
    title: Text | None = None
    created: Instant
    updated: Instant
    last_card: HexId = Field(json_schema_extra={"x-id-counter": True},
                             description="The highest card counter assigned; 00 before any.")
    last_ruling: HexId = Field(json_schema_extra={"x-id-counter": True},
                               description="The highest ruling counter assigned; 00 before any.")


class DecisionLogFile(Record):
    """The whole file."""

    schema_: Literal[1] = Field(alias="schema")
    kind: Literal["agent-fleet-decision-log"]
    meta: Meta
    cards: list[Card]
