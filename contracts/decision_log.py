"""The decision log, kind agent-fleet-decision-log (docs/specs/decision-log.md, Storage, Card, and Card Status).

Rules that tie fields together are checked by the tool, not here: unique letters; `historical` and `recorded_at`
together or neither; unique ruling numbers none above `meta.last_ruling` (an id counter, never reduced); at most
one unresolved card per key; `answer` only when answered (or answered then superseded); `closed` only when
withdrawn, superseded, or duplicate; a decision holds 2 to 26 options, a recommendation, and a ruling on every
answer; a question holds an owner and context; a `ruling` card holds a `statement`, an `evidence` with a non-empty
quote, a ruling number, and status `answered` or `superseded`, and no `question`, `options`, `recommendation`, or
`answer`; `status` equals the last `history` status; `supersedes` and `closed.superseded_by` name each other; an
`ask` label exactly when in a session; `parent` names a top-level card of the same session; `revisit_at` exactly
while `deferred`; `archived_at` only on a resolved card; the recommendation and each answer name existing option
ids; each `option_history` options list is a prefix of the current one.

The spec stores `archived_at`, `followed_up_at`, and `answer.recorded_by.pane` as present with a null value
meaning "not done"; the schema subset allows no null, so here the key is absent instead.
"""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import Field

from .common import Identity, Instant, Record, Text

Letter = Annotated[str, Field(pattern=r"^[A-Z]+$")]
OptionId = Annotated[str, Field(pattern=r"^[A-Z]$")]
LogId = Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9._-]*$")]
AskLabel = Annotated[str, Field(pattern=r"^Q[0-9]+[a-z]?$")]
Status = Literal["open", "interim", "deferred", "answered", "withdrawn", "superseded", "duplicate"]


class Option(Record):
    id: OptionId
    text: Text


class OptionChange(Record):
    """The option list from before a change, with the exact text given for the new option."""

    at: Instant
    options: list[Option]
    given: Text


class Recommendation(Record):
    option: OptionId
    reason: Text


class HistoryEntry(Record):
    status: Status
    at: Instant
    actor: Identity
    note: Text | None = None


class Interim(Record):
    option: OptionId
    reason: Text
    applied_by: Identity
    at: Instant


class BlockRef(Record):
    """A typed reference whose type is from `card_ref_types`."""

    type: Literal["card", "issue", "pull_request", "task", "url"]
    id: Text
    tracker: Text | None = None
    url: Text | None = None


class NoteInfo(Record):
    """The record of a `note` card."""

    level: Literal["urgent", "fyi"] | None = None
    link: Text | None = None
    captain: Text | None = None


class EvidenceWhere(Record):
    type: Literal["session", "pane", "channel", "file", "url"]
    ref: Text


class Evidence(Record):
    quote: Text
    where: EvidenceWhere
    when: Instant


class RecordedBy(Record):
    pane: Text | None = None
    agent: Text | None = None


class Answer(Record):
    option: OptionId | None = None
    note: Text | None = None
    by: Text | None = None
    ruling: int | None = Field(None, ge=1)
    record: Text | None = None
    evidence: Evidence
    recorded_by: RecordedBy
    at: Instant
    interim_result: Literal["confirms", "overrides"] | None = None


class Closed(Record):
    note: Text | None = None
    superseded_by: Letter | None = None
    duplicate_of: Letter | None = None
    at: Instant


class Card(Record):
    letter: Letter
    type: Literal["decision", "question", "note", "ruling"]
    key: Text | None = None
    session: Text | None = None
    ask: AskLabel | None = None
    parent: Letter | None = None
    follows: Letter | None = None
    question: Text | None = None
    statement: Text | None = None
    scope: Text | None = None
    tags: list[Text] | None = None
    ruling: int | None = Field(None, ge=1)
    context: Text | None = None
    owner: Text | None = None
    options: list[Option] | None = None
    option_history: list[OptionChange] | None = None
    recommendation: Recommendation | None = None
    blocking: bool | None = None
    note: NoteInfo | None = None
    status: Status
    history: list[HistoryEntry]
    interim: Interim | None = None
    revisit_at: Instant | None = None
    archived_at: Instant | None = None
    followed_up_at: Instant | None = None
    supersedes: list[Letter] | None = None
    requester: Text | None = None
    blocks: list[BlockRef] | None = None
    created: Instant
    historical: Literal[True] | None = None
    recorded_at: Instant | None = None
    answer: Answer | None = None
    closed: Closed | None = None
    evidence: Evidence | None = None


class Meta(Record):
    id: LogId
    title: Text | None = None
    created: Instant
    updated: Instant
    last_ruling: int = Field(ge=0)


class DecisionLogFile(Record):
    """The whole file."""

    schema_: Literal[1] = Field(alias="schema")
    kind: Literal["agent-fleet-decision-log"]
    meta: Meta
    cards: list[Card]
