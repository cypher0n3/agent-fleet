# Decision Log File

## Overview

This document specifies the on-disk format of the decision log kept by the `decision-log` skill.
It applies the rules of [File Formats](file-formats.md) and meets the [On-Disk Format Requirements](../requirements/on-disk-format-requirements.md).
The card's states are in [Decision Log State Machines](state-machines-decision-log.md).
The file's location rules, its commands, its locking, and the card text rules stay as the carried decision log specification has them.

## File Layout

Traces To: R-FMT-008, R-FMT-022, R-FMT-021, R-FMT-025, R-FMT-024, R-STATE-011

The decision log is one YAML file, kind `agent-fleet-decision-log`, with these keys, in this order.

- `schema` and `kind`.
- `meta`: `id` (the log identifier), an optional `title`, `created`, `updated`, and `last_ruling`, the highest ruling number assigned so far, an id counter that starts at `0`.
- `cards`: the one list of every card, oldest first.

The file has no `open` list and no `answered` list, so no card is filed in a section that disagrees with its status.
A card's letters and ruling numbers keep their rules: a letter is never reused, a ruling number is assigned only to an operator ruling, and a ruling number is unique across the file's answers.

## Card Fields

Traces To: R-STATE-011, R-STATE-023, R-STATE-048, R-STATE-049, R-STATE-050, R-STATE-051, R-STATE-052, R-FMT-022

A card is a mapping with the fields of the carried card schema, in their order, with these changes.

- `status`: one of the seven card states, and required.
- `history`: a list, oldest first, of `status`, `at`, `actor` (an identity record), and optionally `note`, one entry for each status change.
- `interim`: present while the status is `interim` and after, a mapping of `option`, `reason`, `applied_by` (an identity record), and `at`.
- `revisit_at`: present exactly when the status is `deferred`.
- `archived_at`: set by archiving; null means the card is not archived, which is a value and not a gap, so the key is always present.
- `followed_up_at`: set when the follow-up on a resolved card is done; null means no follow-up was done, which is a value and not a gap, so the key is always present and a migrated card with no follow-up holds null.
- `answer.interim_result`: `confirms` or `overrides`, present exactly when the answered card holds an `interim` mapping.
- `closed`: `note`, `at`, and `superseded_by` or `duplicate_of`, present when the status is `withdrawn`, `superseded`, or `duplicate`; an answered card that is superseded keeps its `answer` beside `closed`.
- `supersedes`: a non-empty list of the letters of the answered cards this card replaces, present only on a replacement card, because one card can replace several.
- `recorded_by.pane` and `answer.by`, `requester`, and `owner`: plain attribution, in the `name@fleet` form, and the pane in its own `pane` field.

The fields `silent_default` and its `deadline` are removed (R-STATE-050).
A change in applied-default time that proposed change P-15 names is not made, because the owner's answer removed defaults (Q-P15).
A timestamp is in the stored time form, so `created`, `recorded_at`, `answer.at`, and every `history.at` are local-offset instants.

## Evidence

Traces To: R-FMT-029, R-FMT-018

An answer's `evidence.where` is a record of `type` and `ref`, in place of text (P-07).
The `type` is one of the closed list `evidence_types`, `session`, `pane`, `channel`, `file`, and `url`, and the `ref` is the identifier within that type, such as a pane id.
The tool's `--evidence-where` switch takes the pair `TYPE:REF`, and a bare text is a usage error that lists the types.
`recorded_by` always holds `pane`, the value of `HERDR_PANE_ID` or null when the recorder is outside herdr, and holds `agent`, a `name@fleet` address, only when the recorder's folder identifies an agent; otherwise `agent` is left out.

## Types and Blocking

Traces To: R-FMT-029, R-OUT-013, R-OUT-014

A card's `type` is one of `decision`, `question`, and `note` (P-08, OQ-14), and the card has no `kind` field, because `kind` names only a file format.
A card also carries the boolean `blocking`, false by default, which is true for a card that blocks work, such as the card an agent opens to ask for direction, so no tool tests the start of its question.
A `note` card is an agent's note to the operator, with `note` holding `level`, `link`, and `captain` as separate fields, so the context carries no `Level:`, `Link:`, or `Captain:` lines.
A card's `blocks` is a list of typed references, records of `type`, `id`, and optionally `tracker` and `url` as [Typed References](file-formats.md#typed-references) shapes them, to the work that it blocks, with `type` from the closed list `card_ref_types` of [Card References](#card-references).
The migration maps the old `kind: blocked` to `blocking: true` and the old `kind: note` to `type: note`.
It maps an old card with a default applied to the interim ruling form: the status becomes `interim`, the applied answer becomes `interim.option`, the old actor becomes `interim.applied_by`, and the applied time becomes `interim.at` (Q-P15).

## Card References

Traces To: R-FMT-029

The closed list `card_ref_types` holds the types that a card's `blocks` may name: `card`, `issue`, `pull_request`, `task`, and `url`.
It is separate from the shared `ref_types` list of [Typed References](file-formats.md#typed-references), and it is neither extended by the `ref_types` setting nor extends it.
A tool refuses a type outside the list with the error code `unknown_ref_type`, the type as its `subject`, and the five types as its `candidates`.
