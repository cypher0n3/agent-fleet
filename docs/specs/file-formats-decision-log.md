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
A card's letters and ruling numbers keep their rules: a letter is never reused, a ruling number is assigned only to an operator ruling, and a ruling number is unique across the file's answers and revisions.

## Card Fields

Traces To: R-STATE-011, R-STATE-023, R-STATE-048, R-STATE-049, R-STATE-050, R-STATE-051, R-STATE-052, R-FMT-022

A card is a mapping with the fields of the carried card schema, in their order, with these changes.

- `status`: one of the seven card states, and required.
- `history`: a list, oldest first, of `status`, `at`, `by`, and optionally `note`, one entry for each status change.
- `interim`: present while the status is `interim` and after, a mapping of `option`, `reason`, `by`, and `at`.
- `revisit_at`: present exactly when the status is `deferred`.
- `archived_at`: set by archiving, null otherwise.
- `followed_up_at`: set when the follow-up on a resolved card is done, null otherwise.
- `answer.interim_result`: `confirms` or `overrides`, present exactly when the answered card holds an `interim` mapping.
- `closed`: `note`, `at`, and `superseded_by` or `duplicate_of`, present when the status is `withdrawn`, `superseded`, or `duplicate`.
- `recorded_by.pane` and `answer.by`, `requester`, and `owner`: addresses, in the `name@fleet` form, and the pane in its own `pane` field.

The fields `silent_default` and its `deadline` are removed (R-STATE-050).
A change in applied-default time that proposed change P-15 names is not made, because the owner's answer removed defaults; [Open Questions](open-questions.md) records the difference.
A timestamp is in the stored time form, so `created`, `recorded_at`, `answer.at`, and every `history.at` are local-offset instants.

## Evidence

Traces To: R-FMT-029, R-FMT-018

An answer's `evidence.where` is a record of `kind` and `ref`, in place of text (P-07).
The `kind` is one of `session`, `pane`, `channel`, `file`, and `url`, and the `ref` is the identifier within that kind, such as a pane id.
The tool's `--evidence-where` switch takes the pair `KIND:REF`, and a bare text is a usage error that lists the kinds.
`recorded_by` holds `agent` as a `name@fleet` address and `pane` as a pane id, or null when the recorder is outside herdr.

## Kinds and Notes

Traces To: R-FMT-029, R-OUT-013, R-OUT-014

A card carries `kind` and, for a note, `note` fields in place of label lines and a question prefix (P-08).
The `kind` is one of `plain`, `blocked`, and `note`, and it is the card's role.
A `blocked` card is the card an agent opens to ask for direction, and its role is stored, so no tool tests the start of its question.
A `note` card is an agent's note to the operator, with `note` holding `level`, `link`, and `captain` as separate fields, so the context carries no `Level:`, `Link:`, or `Captain:` lines.
The `type` field stays `decision` or `question`.
A card's `blocks` is a list of typed references (see [Typed References](file-formats.md#typed-references)).
