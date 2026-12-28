# Herdr State Machines

## Overview

This document specifies the state machines owned by the `herdr` skill: the result of one send attempt, the saved message, and background delivery with steering.
It applies the rules of [State Machines](state-machines.md) and meets the [State Machine Requirements](../requirements/state-machine-requirements.md).
The checks that produce these results are in [Safe-Send Behavior](safe-send.md).

## Send Outcomes

Traces To: R-STATE-016, R-STATE-017, R-STATE-018, R-STATE-019, R-STATE-020, R-STATE-001, R-STATE-002, R-OUT-012, R-OUT-009

Machine: `outcomes.SEND_OUTCOME`.
Inventory machine 13.
Each send attempt ends in one outcome from a closed list.
The report holds `outcome`, `reason`, `retryable`, `stop`, and `exit_code`, and no caller matches a reason string or a message to decide between a retry and a stop.
`retryable` says whether a corrected call or a later call by the caller can succeed (R-OUT-022), and `stop` says whether the same call can never succeed, so the caller must stop and report.
A refusal caused by bad input has `retryable: true` and carries its remedy, even when `stop` is true, and `retryable: false` is kept for an integrity failure or a condition only the operator can clear.

Each outcome maps to one reason of the shared [exit-code table](output-contracts.md#exit-codes), so one code never covers both a refusal worth retrying and one that is not (R-STATE-017).
The finer distinctions, such as a busy input box against a blocked dialog, are in the `reason` of the report and not in the exit status.

The states are the attempt's start and its outcomes:

- `attempt`: the checks are about to run.
- `sent`: the message was typed and the send was confirmed.
  Final.
- `queued`: the wait ran out, the message stayed saved, and the background deliverer was handed it.
  Final.
- `refused_retryable`: a check refused, and a later attempt can pass.
  Final.
- `refused_permanent`: a check refused for a reason that waiting cannot fix.
  Final.
- `target_missing`: no agent matches the target now.
  Final.
- `target_invalid`: the target can never be sent to by this call.
  Final.
- `message_dead`: a saved message died, with its own outcome (R-STATE-020).
  Final.
- `usage_error`: the command line is wrong.
  Final.
- `not_in_herdr`: the caller is not inside herdr and did not ask to be external.
  Final.
- `herdr_error`: a herdr command failed.
  Final.
- `invalid_input`: the text, a header part, or a file is invalid.
  Final.
- `uncertain`: the send may have been typed, and delivery cannot be known.
  Final.

The transitions are:

- `attempt` to `sent` on `claim_send_mark_sent`.
- `attempt` to `queued` on `wait_ran_out_with_handoff`.
- `attempt` to `refused_retryable` on `check_refused_retryable`: the result with `--no-handoff`, or with `--wait 0`.
- `attempt` to `refused_permanent` on `check_refused_permanent`.
- `attempt` to `target_missing` on `no_agent_found`.
- `attempt` to `target_invalid` on `target_cannot_be_used`.
- `attempt` to `message_dead` on `saved_message_died`.
- `attempt` to `usage_error` on `bad_usage`.
- `attempt` to `not_in_herdr` on `not_in_herdr`.
- `attempt` to `herdr_error` on `herdr_command_failed`.
- `attempt` to `invalid_input` on `bad_input`.
- `attempt` to `uncertain` on `send_failed_after_typing_began`.

A refusal is retried inside the tool, with backoff, until the wait ends, and only then does the outcome apply.
The outcome does not depend on the switches `--wait` and `--no-handoff`, except that a handoff turns an exhausted wait into `queued`.
Other commands report a `result` from the closed list `ready`, `dry_run`, `listed`, `dropped`, and `done`, and they are not send attempts.
A caller outside the suite never sees the daemon's synthetic code `124`, and the daemon's own class `ambiguous` is the outcome `uncertain`.

### Reasons

Traces To: R-STATE-018, R-STATE-017, R-STATE-019, R-SEND-008

Each refusal reason is in this closed list, with its outcome and whether a retry can succeed.
The report's `reason` is always one of these, and its detail text is a separate field.

- `typed_text`: `refused_retryable`, retry can succeed.
- `unrecognized_chrome`: `refused_retryable`, retry can succeed.
- `no_input_frame`: `refused_retryable`, retry can succeed.
- `no_prompt_row`: `refused_retryable`, retry can succeed.
- `state_changed`: `refused_retryable`, retry can succeed.
- `unsafe_submit`: `refused_retryable`, retry can succeed.
- `raw_unsafe`: `refused_retryable`, retry can succeed.
- `claimed_elsewhere`: `refused_retryable`, retry can succeed.
- `recheck`: `refused_retryable`, retry can succeed.
- `blocked`: `refused_retryable`, retry can succeed once the dialog is closed.
- `not_ready`: `refused_retryable`, retry can succeed.
- `working`: `refused_retryable`, retry can succeed; it is raised only for a caller that passed `--disable-working`.
- `unknown_state`: `refused_retryable`, a case or separator variant or known alias that resolves to one state is mapped with a note (R-OUT-023), and otherwise a retry can succeed.
- `not_interactive_ready`: `refused_retryable`, retry can succeed; this reason replaces the old use of `unknown_state` for the same case.
- `no_profile`: `refused_permanent`, no retry can succeed until a profile or `--tui` is given.
- `missing_field`: `refused_retryable`, the field is filled when it can be derived, with a note, and otherwise the refusal is retryable once the kind's state field is defined (R-OUT-023).
- `target_missing`: `target_missing`, retry can succeed later.
- `no_agents_found`: `target_missing`, retry can succeed later; it is no longer raised under a default reason.
- `own_pane`, `wrong_kind`, `ambiguous_target`, `agent_owned_run_target`, and `target_error`: `target_invalid`, no retry can succeed.
- `send_failed_after_typing`: `uncertain`, a retry may duplicate the message.
- `not_in_herdr`: `not_in_herdr`, no retry can succeed.
- `herdr_error`: `herdr_error`, retry can succeed.
- `invalid_input`, `missing_header_part`, and `unreadable_file`: `invalid_input`, no retry can succeed.
- `external_caller_misuse`, `reserved_sender`, and `no_header_not_slash_command`: `usage_error`, no retry can succeed.
- `header_lookalike`: `usage_error` with `retryable: true`, as every bad-input usage error has, because the agent can fix the input; the fix is rewording the message or sending one line, and resending the identical text fails again.
  It is a maintainer addition: a later line of the message starts like a sender header, which the target could take as a second sender (R-SEND-014).

The `stop` field is true for `refused_permanent`, `target_invalid`, `usage_error`, `not_in_herdr`, and `invalid_input`, and false for every other outcome.
The list is the specification's initial closed list, and the classification of `unknown_state` and `missing_field` follows the owner's ruling (OQ-05).

### Daemon Use

Traces To: R-STATE-019, R-OUT-013

The fleet monitor decides between a retry, a backoff, and a stop from `outcome`, `retryable`, and `stop` only.
It never tests the wording of a reason or a detail.
An `uncertain` outcome keeps the wake record as `ambiguous` (see [Uncertain Wake](state-machines-agent-fleet.md#uncertain-wake)) and a retry reuses the wake id.

## Saved Message

Traces To: R-STATE-014, R-STATE-021, R-STATE-004, R-STATE-001, R-STATE-002, R-STATE-015, R-FMT-027

Machine: `pending.SAVED_MESSAGE`.
Inventory machine 14.
A message saved for later delivery is one NDJSON record (see [Saved Message File](file-formats-herdr.md#saved-message-file)) with one `state` field.
The record is the only state: all records are in the one `saved-messages.ndjson` file, each with a `pane` field, and the state does not depend on a folder or a file name.
A new record is appended under the file's lock, which `locked_file` provides.
Every change of state rewrites the file atomically through a temporary file and a rename, under the same lock, so a crash leaves the old file or the new one.
The claim is a state check under that lock and not a rename, so no tool ever reads a state from a file name.

The states are:

- `waiting`: saved and not yet sent.
  Waits: the deliverer or the next prompt sends it, it expires, or it is dropped.
- `claimed`: one sender holds it and is sending.
  Waits: the claim is older than 60 seconds, after which a sweep applies `interrupted_during_send`.
- `sent`: delivered.
  Final.
- `dead_unsent`: it died and it was never sent.
  Final.
- `dead_possibly_delivered`: it died and may have been delivered.
  Final.
- `dropped`: a person or the sender dropped it.
  Final.

The transitions are:

- `absent` to `waiting` on `save`.
- `waiting` to `claimed` on `claim`: record `claimed_at`.
- `claimed` to `sent` on `send_ok`.
- `claimed` to `dead_possibly_delivered` on `send_error` or `stale_claim`: set the dead reason.
- `waiting` to `dead_unsent` on `expired` or `target_gone` or `failed_hard` or `sender_name_cutover`: set the dead reason.
- `waiting` to `dropped` on `drop`.

The dead reasons are a closed list.
For `dead_unsent` they are `expired`, `target_gone`, `failed` (with the refusal's reason in `refusal_reason`), and `sender_name_cutover`.
For `dead_possibly_delivered` they are `interrupted_during_send` and `send_failed`.
The schema rejects a record whose dead reason does not belong to its state.
A state and its dead reason are written in the same record, so a crash never leaves a dead record without a reason.

A record is deleted when its retention passes: a `sent` or `dropped` record after 3600 seconds, and a dead record after 7 days.
The sweep that removes it from the file runs on every `pending list`, and on each deliverer pass, and it is one atomic rewrite under the lock.
A dead message is reported to the next prompt to its target once, and the report is recorded as `reported_at`, a time and not a state.
The count of attempts, the time and status of the last refusal, and the claim time stay on the record after a claim.
A stray line that fails its schema is reported with its line number and is never silently dropped.

## Background Delivery and Steering

Traces To: R-STATE-014, R-STATE-001, R-STATE-002, R-STATE-015, R-OUT-012, R-OUT-018

Machine: `handoff.DELIVERER`.
Inventory machine 15.
One background deliverer runs per pane.
Its only process state is an exclusive lock on the file `deliverer-<pane>.lock` in the send state folder, which the kernel drops when the process ends.

The states are:

- `idle`: no deliverer holds the lock.
- `running`: a deliverer holds the lock and works the pane's waiting messages, oldest first.
  Waits: no message is waiting.

The transitions are:

- `idle` to `running` on `handoff_started`: the prompt wait ran out and started a deliverer.
- `running` to `idle` on `nothing_waiting`: the deliverer exits.

A prompt reports the deliverer as `running` when it found the lock held, `started` when it launched one and saw it hold the lock within its start wait, and `start_failed` otherwise, with `handoff_error` set.
It no longer reports `started` before the child runs.

### Closed Lists

The steering method in a TUI profile is one of `enter`, `enter_then_enter`, `setting`, and `none_verified`.
The steering result in a send report is one of `not_applicable`, `agent_handles`, `not_needed`, `steered`, `already_steering`, `sent_not_steered_ambiguous`, and `sent_not_steered_check_failed`.
The state of the queued row is one of `queued`, `steering`, `absent`, and `ambiguous`.
The deliverer's log events are `started`, `claimed`, `sent`, `retried`, `skipped_other_sender`, `expired`, `killed`, `target_gone`, and `error`.
The event `killed` replaces the old event `dead`, so the word names a state only in the saved-message machine.
The log's record shape is in [Deliverer Log](file-formats-herdr.md#deliverer-log).
