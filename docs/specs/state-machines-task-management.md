# Task Management State Machines

## Overview

This document specifies the state machines owned by the `task-management` skill, the task status and the task claim.
It applies the rules of [State Machines](state-machines.md) and meets the [State Machine Requirements](../requirements/state-machine-requirements.md).
The stored shape is in [Task File](file-formats-task-management.md).

## Task Status

Traces To: R-STATE-009, R-STATE-053, R-STATE-054, R-STATE-055, R-STATE-056, R-STATE-001, R-STATE-002, R-STATE-003, R-STATE-004, R-STATE-015

Machine: `models.TASK`.
Inventory machine 18.
A task's `status` is required and is one of the states below.
A task with no status is repaired to `pending` with a `repaired` note when the file is read (OQ-05, R-TODOS-057, R-OUT-023), and the repaired file is written at the next save, so no reader acts on a missing status.

The states are:

- `pending`: not started.
- `in_progress`: started, and holding a claim in a fleet.
- `blocked`: it cannot proceed, and `blocked_reason` is required.
  Waits: an operator or the captain changes its status.
- `in_review`: the work is done and awaits review.
  Waits: the reviewer's verdict moves it to `done` or back to `in_progress`.
- `done`: finished.
  Final.
- `cancelled`: dropped, and `reason` is required.
  Final.
- `superseded`: replaced by the task named in `superseded_by`, which is required.
  Final.
- `duplicate`: a copy of the task named in `duplicate_of`, which is required.
  Final.

The transitions are:

- `pending` to `in_progress` or `blocked` or `done` or `cancelled` or `superseded` or `duplicate` on `status_set`.
- `in_progress` to `in_review` or `done` or `blocked` or `pending` or `cancelled` or `superseded` or `duplicate` on `status_set`.
- `blocked` to `pending` or `in_progress` or `cancelled` or `superseded` or `duplicate` on `status_set`.
- `in_review` to `done` or `in_progress` on `status_set`.
- `done` or `cancelled` or `superseded` or `duplicate` to `pending` on `reopen`.

A reopen needs the explicit switch `--reopen`, and its history entry says it is a reopen.
A reopen clears `reason`, `superseded_by`, and `duplicate_of`.
`blocked` to `done` is refused.
Review is optional, so `done` follows `in_progress` directly or through `in_review` (R-STATE-055).
The `--at` switch for a past change keeps its rules: it adds `historical: true` and `recorded_at` to the history entry, and a time that runs backwards is refused.

### Field Rules in One Check

Traces To: R-STATE-042, R-STATE-041, R-STATE-056

One validator, `models.check_task`, runs on load and before every write, and no other code enforces these rules.

- `blocked_reason` is present exactly when the status is `blocked`.
- `reason` is present exactly when the status is `cancelled`.
- `superseded_by` is present exactly when the status is `superseded`, and `duplicate_of` exactly when it is `duplicate`, and each names a task that exists.
- `claim` is present only when the status is `in_progress`.
- The file stores no `completed` time.
  The time a task was done is the time of its last history entry whose status is `done`.

A status change clears each field that its new status does not allow, and sets the fields the new status requires from the command's switches, and refuses the change when a required value is missing.

### History

Traces To: R-STATE-010, R-FMT-007

Every status change, `add` included, appends one entry to the task's `status_history`: `status`, `at`, `actor` (an identity record), and an optional `reopen: true`, `historical`, and `recorded_at`.
No command edits or removes an entry, and a backdated completion stays in the history when a reopen follows.
The current status equals the last entry's status, and the validator checks it.

### One Definition of Open

Traces To: R-STATE-043

The module offers `is_open(task)`, true exactly when the status is `pending`, `in_progress`, `blocked`, or `in_review`.
The task commands and every fleet tool that asks whether a task is open use it, and the fleet's own `CLOSED` set and the inline status lists are removed.
A retried `add` matches an open task with the same title through the same function.

## Task Claim

Traces To: R-STATE-041, R-STATE-001, R-STATE-002, R-STATE-003, R-STATE-004, R-PEER-006

Machine: `claims.CLAIM`.
Inventory machine 19.
A claim is a record, `claim`, of `by` (the claimant's identity record) and `at` (the time it was taken, proposed change P-16).
It exists only while the status is `in_progress`.

The states are:

- `unclaimed`: the task has no claim.
- `claimed`: the claim names the agent that holds the task.
  Waits: the status leaves `in_progress`, which clears the claim.

The transitions are:

- `unclaimed` to `claimed` on `start`: the assigned agent, or a peer of the assigned lane, starts the task in a fleet, and the claim and the status are written in one locked write.
- `claimed` to `claimed` on `same_claimant_starts_again`: allowed, including after compaction, and it keeps `at`.
- `claimed` to `unclaimed` on `status_leaves_in_progress`: every change out of `in_progress` clears the claim in the same write, whether to `pending`, `blocked`, `in_review`, `done`, or another final status.

A start by another peer is refused and writes nothing, and the error names the claimant.
A captain that dispatches a lane releases a claim by setting the task `pending`.
Peers do not take claims by pane state.
Outside a fleet, `start` records no claim, and its result carries a note with the code `claim_skipped_no_fleet`, so the difference from a fleet start is reported.
