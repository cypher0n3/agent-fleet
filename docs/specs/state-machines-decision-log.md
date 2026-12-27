# Decision Log State Machines

## Overview

This document specifies the state machine owned by the `decision-log` skill, the decision card.
It applies the rules of [State Machines](state-machines.md) and meets the [State Machine Requirements](../requirements/state-machine-requirements.md).
The card's stored shape is in [Decision Log File](file-formats-decision-log.md).

## Decision Card

Traces To: R-STATE-011, R-STATE-022, R-STATE-023, R-STATE-024, R-STATE-001, R-STATE-002, R-STATE-003, R-STATE-004, R-STATE-015

Machine: `states.CARD`.
Inventory machine 20.
A card's `status` field is the only thing that says whether the card is open or resolved.
The section a card is filed in says nothing, because the file holds one list of cards (R-FMT-008).
The type of a card, `decision` or `question`, is a separate field, and `promote` changes a question to a decision once, in one direction.

The states are:

- `open`: the card needs the owner's answer.
- `interim`: an agent acted on its own ruling and the owner has not answered.
  Waits: the owner answers, or the card is withdrawn, superseded, or marked duplicate.
- `deferred`: the question is put off until `revisit_at`.
  Waits: the time `revisit_at` passes, after which the card is reported as due.
- `answered`: the owner answered.
  Final.
- `withdrawn`: the card was closed without an answer.
  Final.
- `superseded`: another card replaces it.
  Final.
- `duplicate`: another card already asks the same thing.
  Final.

The transitions are:

- `open` to `interim` or `deferred` or `answered` or `withdrawn` or `superseded` or `duplicate` on `status_set`.
- `interim` to `answered` or `withdrawn` or `superseded` or `duplicate` on `status_set`.
- `deferred` to `open` or `answered` or `withdrawn` or `superseded` on `status_set`.
- `answered` to `superseded` on `superseded`, when a replacement card is named.

The table has no other transition, so `withdrawn`, `superseded`, and `duplicate` have no way out.
`answered` is final: no command reopens it, revises its answer, or clears it, and the owner changes an answer only by opening a new card.
The one move out of `answered` is to `superseded`, on `superseded`, when the new card is added with `--supersedes LETTER ...`.
The new card records `supersedes` as the list of the old cards' letters, each old card records `closed.superseded_by` with the new letter, all in the same locked write, and each old card keeps its answer.
A card that is not `answered` is superseded the same way by `close --superseded-by`.
A refused change gives the `transition_refused` error of [Refused Transitions](state-machines.md#refused-transitions).

### History

Traces To: R-STATE-023, R-STATE-011

Every status change appends one entry to the card's `history`: `status`, `at`, `actor` (the recorder's identity record), and an optional `note`.
No command edits or removes a history entry.
The card's current `status` always equals the last history entry's status.
The file validation checks that equality.

### Interim Rulings

Traces To: R-STATE-048, R-STATE-049, R-STATE-050

An agent that acts on its own ruling for an open card moves the card to `interim` and records an `interim` mapping of `option` (an option id), `reason`, `applied_by` (an identity record), and `at`.
Only the owner's answer, or the status `withdrawn`, `superseded`, or `duplicate`, closes an `interim` card.
An answer to a card that holds an interim record carries `interim_result`, `confirms` or `overrides`, and a missing value is a usage error.
A card has no silent default, no default deadline, and no defaulted status, so the `silent_default` key and the switches that set it are removed from the schema and the commands.
Interim rulings take the place of silent defaults, and the fleet monitor does not act on a card's behalf.

### Deferred Cards

Traces To: R-STATE-052

A `deferred` card carries `revisit_at`.
The commands that list cards leave out a deferred card until its `revisit_at` has passed (R-STATE-071), then list it as open with `due: true`, and `due` is computed on read and never stored.
An `interim` card is listed as open.
A deferred card is not moved by time.
It stays `deferred` until a command changes its status.

### Archive and Follow-Up

Traces To: R-STATE-051, R-FMT-008

`archive` sets `archived_at` on a resolved card and leaves the card in the one list.
Completing the follow-up on a resolved card sets `followed_up_at`.
Both are dated fields and neither is a status.
`archive` of a card that is not resolved fails with an error record that names its status.

### One Reading of Card Status

Traces To: R-STATE-022, R-STATE-043

The module offers `is_open(card)` and `is_resolved(card)`, which read only `status`.
A card is resolved when its status is `answered`, `withdrawn`, `superseded`, or `duplicate`, and it is open otherwise, so `open`, `interim`, and `deferred` are open.
Every tool that asks whether a card is open calls these functions, and the fleet tools reach them through `require_skill("decision-log")`.
No tool reads a list or a default for a missing status, and a missing status fails the schema.

### Check Result

Traces To: R-STATE-025, R-STATE-071, R-STATE-072, R-OUT-012

`check LETTER` prints the card's `status` and its result code, and exits `0` for a result that needs no attention, since the result is data in the record; a missing card is the error record `card_missing` with exit `1`, and the two overdue results below exit `1`.
The result is one of these.

- `open`: the card's status is `open`, or it is `interim` and not older than the age limit, or it is `deferred` and its `revisit_at` has not passed; exit `0`.
- `deferred_due`: the card is `deferred` and its `revisit_at` has passed; exit `1`.
- `interim_stale`: the card is `interim` and older than the age limit; exit `1`.
- `answered`: the card is answered; exit `0`.
- `closed_without_answer`: the status is `withdrawn`, `superseded`, or `duplicate`; exit `0`.
- `missing`: no card holds the letter; the error record `card_missing`, exit `1`.

Only the `answered`, `closed_without_answer`, and `missing` results mark a blocker stale; `open`, `deferred_due`, and `interim_stale` keep it, and an interim or deferred card reads as open for a blocker ledger.
An exit `1` with a `card_missing` or other error record means the check itself failed or found no card.
The age limit is the switch `--interim-max-age-seconds`, with the environment variable `DECISION_LOG_INTERIM_MAX_AGE_SECONDS` below it and the default 604800 seconds, by the configuration precedence of [Tolerant CLI](cli-tolerance.md).
An `interim` card's age is the time since its last status change, read from the card's history.
