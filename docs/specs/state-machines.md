# State Machines

## Overview

This specification fixes how every state machine of the suite is defined, stored, checked, and published.
It meets the [State Machine Requirements](../requirements/state-machine-requirements.md).
The 27 machines of the requirements' [State Inventory](../requirements/state-machine-requirements.md#state-inventory) are specified in these documents, one per owning skill.

- [Shared Machines](#shared-machines), in this document: seat state, locks, and grants.
- [Agent Fleet State Machines](state-machines-agent-fleet.md): the monitor, wake, check, alert, backend, trust, and budget machines.
- [Herdr State Machines](state-machines-herdr.md): the send result, the saved message, and background delivery.
- [Decision Log State Machines](state-machines-decision-log.md): the decision card.
- [Task Management State Machines](state-machines-task-management.md): the task status and the task claim.

Machine 27, the exit codes, is not a state machine of a stored item.
Its one table is in the [output contracts](output-contracts.md#exit-codes).
The work log has no state machine.

## Machine Definition Rules

Traces To: R-STATE-001, R-STATE-002, R-STATE-003, R-STATE-004, R-STATE-015

Each machine is defined once, in one module of its owning skill, as a table with these parts.

- `states`: the closed tuple of state names.
- `final`: the subset of states that resolve the item.
  A final state has no transition out, except one whose event is a named guard: the task's `reopen` (R-STATE-054), and the decision card's `superseded`, which moves an answered card to `superseded` (R-STATE-024).
- `transitions`: a mapping from each state to the closed tuple of states that may follow it, with the event name that causes each.
  `absent` is not a state: it is the entry source of a machine whose item does not exist yet, so a table writes `absent` as the source of an entry transition only, never lists it under `states`, and has no transition into it.
  An item that is removed ends in a final state instead.
- `waiting`: for each state that is neither final nor ended by an ordinary event, the time limit or the operator action that ends it.
  A state with no way out and not in `final` is a defect, and the table test below fails on it.

The owning module is the only code that defines these tables or writes the state field.
Every other module changes a state only by calling the owning module's `transition` function, which checks the table, writes the new state field, and records the history where the machine keeps one.
A state name is a lowercase snake_case word, and the same rule holds for every closed list in the suite (see [Closed Lists](file-formats.md#closed-lists)).

A stored item holds its state in one field.
The field is named `state`, except where a schema already names it `status`: a task, a decision card, and a backend keep `status`.
No other field of the item may carry part of the state, and a count, a time, or a hash that the machine needs sits beside the state field as data.
The [Monitor State File](file-formats-agent-fleet.md#monitor-state-file) shows that placement for the fleet monitor.

## Refused Transitions

Traces To: R-STATE-005, R-OUT-008

`transition(item, requested)` fails with the error record `transition_refused` when the requested state is not in the current state's allowed tuple.
The record holds `subject` (the item's kind and id), `current`, `requested`, and `allowed`, the sorted allowed states.
The command that asked exits with the reason `refused_retryable` (exit 10) for a refused change that a corrected or later call can clear, and otherwise with `general_error` (exit 1), and nothing is written, so a refused request changes no field and adds no history entry.

## Unknown Stored States

Traces To: R-STATE-006, R-STATE-033, R-OUT-008

A tool that reads a stored state value outside the machine's `states` tuple fails with the error record `state_unknown_value`.
The record holds `subject` (the file path and the item id), `value`, and `allowed`.
The tool does not replace the value with a default, and it leaves the file unchanged.
The one exception is a status that herdr reports, which comes from outside the suite; see [Seat State](#seat-state).

## No State From Logs and No Unread Fields

Traces To: R-STATE-026, R-STATE-040, R-OUT-013

The current state of a machine is stored in the store its owning module names, and no tool computes it by reading a log back.
The event log is an audit trail only, written after the state is stored, and no tool reads a value from it to decide anything.
The event log's old line families whose state moved to a store are listed in the owning machine's section, and the event log's rotation therefore carries no line forward.
The monitor state file holds no field that no tool reads.
The schema test fails when a schema key has no reader, found by a registry of readers kept beside the schema.

## Published Tables and Their Test

Traces To: R-STATE-007, R-OUT-015

The sections of these documents publish each machine as lists in one fixed form so a test can read them.

- A machine section has a line `Machine: <module>.<table name>`.
- Each state is a list item `` - `state`: meaning. `` and a final state ends its meaning with `Final.`
- Each transition is a list item `` - `from` to `to` on `event`: effect. ``, where `from` or `to` may name several states joined by `or`, and `*` stands for every state of the machine.
- A waiting state's item ends with `Waits:` and the limit or action.

The gate's table test parses these items, imports each owning module, and fails when the published states, finals, transitions, or events differ from the module's table in any way.
The same test compares the exit-code table of the [output contracts](output-contracts.md#exit-codes) and each closed list of [File Formats](file-formats.md#closed-lists) with its data file.

## Shared Machines

Traces To: R-STATE-001, R-STATE-002, R-STATE-003

These machines are used by more than one skill, and their modules live in `agent-fleet-lib`.

### Seat State

Traces To: R-STATE-032, R-STATE-033, R-STATE-034, R-STATE-035, R-STATE-012, R-STATE-001, R-STATE-002

Machine: `seat_state.SEAT_STATE`.
Inventory machine 1.
The state of one live agent seat is read fresh from herdr on every read.
The fleet monitor also stores the last state it read for each seat it watches (R-STATE-012) in the seat record of the [monitor state file](file-formats-agent-fleet.md#monitor-state-file), as `state`, `blocked_cause`, and `unknown_cause`.

The suite reads every seat through one function, `seat_state.normalize(herdr_row, kind, overrides)`, which returns the triple of state, blocked cause, and unknown cause.
The caller supplies the inputs of steps 7 to 9 in `overrides`, since the function reads nothing itself: `pane_process` (`shell` or `other`, from `herdr pane process-info`) for step 7, `screen` (the visible screen text, from `herdr pane read`) for step 8, and `in_progress_tasks` (the count of `in_progress` tasks assigned to the seat, from the captain's board) for step 9.
A key the caller does not supply skips its step, so the seat watcher, which reads no board, passes no `in_progress_tasks`, and only the daemon applies step 9.
No other code reads a herdr status string.

The states are:

- `working`: the agent is busy.
- `ready`: the agent is at its prompt and can take input.
- `blocked`: the agent cannot proceed without a person, with a `blocked_cause`.
- `unknown`: the seat's state cannot be read, with an `unknown_cause`.

Blocked causes: `dialog` (herdr reports an open dialog), `screen_pattern` (the kind's blocked pattern matches the visible screen of a ready seat), and `idle_with_work` (a watcher-role seat is idle while a task is `in_progress` and assigned to it).
Unknown causes: `unclassified` (herdr reports `unknown`, or a status string outside the list below), `missing_field` (the kind's state field is absent), and `pane_without_agent` (the pane holds a non-shell process and no agent is listed for it).
The state is `blocked` with a cause exactly when it is `blocked`, and a cause field is absent for every other state.

Mapping, applied in this order, once, inside `normalize`:

1. A herdr status `working` gives `working`.
2. A herdr status `idle` or `done` gives `ready`.
3. A herdr status `blocked` gives `blocked` with cause `dialog`.
4. A herdr status `unknown` gives `unknown` with cause `unclassified`.
5. A missing state field gives `unknown` with cause `missing_field`.
6. A herdr status outside the four above gives `unknown` with cause `unclassified`, and the record keeps the raw string in `herdr_status`.
   This is the one place a state value outside the list is accepted, because herdr is outside the suite (R-STATE-033); it is read as `unknown` and not refused.
7. A pane with no agent listed gives `unknown` with cause `pane_without_agent`.
8. A `ready` seat whose visible screen matches the kind's blocked pattern becomes `blocked` with cause `screen_pattern`.
9. A `ready` watcher-role seat that has an `in_progress` task assigned to it becomes `blocked` with cause `idle_with_work`.

The `interactive_ready` field of herdr stays a separate field with the values `true`, `false`, and `null`, and is not a state.
The send checks read it beside the state (see [Safe-Send Checks](safe-send.md#checks)).

Transitions: herdr is the source, so the fleet does not own the order of states.
Every ordered pair of states is allowed, and the monitor stores the new state, its cause, and the time of the change when a read differs from the stored state.

- `*` to `*` on `read`: store the new state and cause.

No state is final, and none waits, because each read can leave any state.

Consumers use the state and its cause only:

- A captain wake is skipped as `captain_not_wakeable` unless the captain's state is `ready` or `working`.
- A no-idle hung check treats `blocked` and `unknown` as hung.
- Backend load counts a seat as working only when its state is `working`, and counts capacity as unknown when any seat is `unknown`.
- A send is refused when the target is `blocked` or `unknown`, and a `working` target passes by default.

### Locks

Traces To: R-STATE-001, R-STATE-002, R-STATE-003, R-STATE-004

Machine: `locked_file.LOCK`.
Inventory machine 24, the lock half.
A lock is not a stored item with a state field.
Its state is held by the operating system's file lock or by a sidecar file beside the locked file, and it is read through `locked_file` only.

The states are:

- `free`: nobody holds the lock.
- `held`: one process holds the lock.
- `stale`: a sidecar lock older than the stale limit of 60 seconds, which exists only on a platform that uses sidecar files.
- `breaking`: one waiter holds the breaker file and is removing a stale sidecar.

The transitions are:

- `free` to `held` on `acquire`: the caller takes the lock.
- `held` to `free` on `release`: the caller releases the lock, or the kernel drops a file lock when the process ends.
- `held` to `stale` on `age_exceeds_limit`: a sidecar lock older than 60 seconds is read as stale by a waiter.
- `stale` to `breaking` on `waiter_claims_breaker`: one waiter creates the breaker file exclusively.
- `breaking` to `free` on `sidecar_removed`: the waiter removes the stale sidecar and the breaker file.
- `breaking` to `held` on `breaker_acquires`: the waiter that broke the lock takes it.

A caller that cannot take the lock within its timeout fails with the error record `lock_timeout` and changes nothing.

### Grants

Traces To: R-STATE-001, R-STATE-002, R-STATE-003, R-STATE-004, R-STATE-026

Machine: `grants.GRANT`.
Inventory machine 24, the grant half.
Each grant keeps its own stored status in the `grants` map of the [monitor state file](file-formats-agent-fleet.md#monitor-state-file), keyed by the grant id, and the event log holds an audit copy of each change (P-14, OQ-17c).
The log's `grant_start` line is no longer the state.
The grant's definition, its amount, expiry, and scope, is the grant record of [Writing Records](fleet-budget.md#writing-records) in the budget record store, and the policy holds no grant status and no grant definition.
The policy holds only who may grant what: the guard of [Budget Allowance Policy](agent-fleet.md#budget-allowance-policy), and the operator-only rules for changing it do not change.

The states are:

- `granted`: the grant exists and has not been used.
- `started`: the grant's first use has happened.
- `expired`: the grant's window ended.
  Final.
- `revoked`: an operator removed the grant.
  Final.

The transitions are:

- `granted` to `started` on `first_use`: the budget gate records the first use.
- `granted` to `expired` on `window_end`: the window passed before any use.
- `granted` to `revoked` on `operator_removes`.
- `started` to `expired` on `window_end`.
- `started` to `revoked` on `operator_removes`.

Caller authorization is computed from the caller's pane on every call, and it is not a state.
