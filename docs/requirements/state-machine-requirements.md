# State Machine Requirements

## Overview

These requirements cover every item whose behavior depends on which state it is in.

## Requirements

Each requirement ends with a `Carries:` line, and with an `Amends:` line where it changes an existing requirement.

### R-STATE-001: Closed State Sets

Each state machine SHALL have a closed list of states.

Carries: new.

### R-STATE-002: Closed Transition Sets

Each state machine SHALL have a closed list of allowed transitions between its states.

Carries: new.

### R-STATE-003: One Owning Module

The states and transitions of each state machine SHALL be defined in one module, and every other part of the code SHALL change the state only through that module.

Carries: new.

### R-STATE-004: One Stored State Field

A stored item with a state SHALL hold that state in one field whose value comes from the closed list.

Rationale: a state spread over several flags can hold a combination that no one intended.

Carries: new.

### R-STATE-005: Refused Transitions Are Named

A request for a transition that is not allowed SHALL fail, change nothing, and name the current state, the requested state, and the states that are allowed next.

Carries: new.

### R-STATE-006: Unknown States Are Errors

A tool that reads a state value outside the closed list SHALL fail with an error that names the file, the item, and the value, and SHALL NOT replace the value with a default.

Carries: new.

### R-STATE-007: The Published Table Matches the Code

The specification SHALL publish each state machine's states and transitions, and a test SHALL fail when the published table and the code differ.

Carries: new.

### R-STATE-008: Counters and Times Are Not States

A count, a clock value, or a hash that a state machine needs SHALL be stored as data beside the state field, and SHALL NOT stand in for the state.

Carries: new.

### R-STATE-009: Task Status is a State Machine

A task's status SHALL be one of a declared set of states, and a status change SHALL follow a declared set of allowed transitions.

Amends: R-TODOS-036 through R-TODOS-041, R-TODOS-057, R-TODOS-084.

Carries: new.

### R-STATE-010: Task Status History

Every task status change SHALL add one entry to the task's history with the new status, the time, and the actor, and no command SHALL edit or remove a history entry.

Amends: R-TODOS-110, R-TODOS-111, R-TODOS-112.

Carries: new.

### R-STATE-011: Decision Card Status is the State

A decision card's `status` field SHALL be the only thing that says whether the card is open or resolved.

Carries: new.

### R-STATE-012: One State per Watched Seat

The fleet monitor SHALL store one state from a closed list for each seat it watches.

Carries: new.

### R-STATE-013: One State per Captain

The fleet monitor SHALL store one state from a closed list for each captain it wakes.

Carries: new.

### R-STATE-014: Saved Message Life Cycle

A message saved for later delivery SHALL be in one state from a closed list, and the reason a message died SHALL come from a closed list.

Carries: existing behavior, no earlier id (finding F09).

### R-STATE-015: Every State Has a Way out or is Final

Each state SHALL either be marked final or have at least one allowed transition out, and each waiting state SHALL have a time limit or an operator action that ends it.

Carries: new.

### R-STATE-016: One Outcome per Send

Each send attempt SHALL report one outcome from a closed list.

Carries: existing behavior, no earlier id.

### R-STATE-017: One Meaning per Send Exit Code

Each exit code of the send tool SHALL have one meaning, and SHALL NOT cover both a refusal worth retrying and one that is not.

Rationale: exit 10 covers typed text and a missing profile today, and exit 13 covers a missing target, a wrong target, and a dead saved message.

Carries: new.

### R-STATE-018: Closed Send Reasons

Each reason the send tool gives for a refusal SHALL come from a closed list, and the list SHALL say for each reason whether a retry can succeed.

Carries: new.

### R-STATE-019: The Send Report Says What to Do

Each send report SHALL hold the outcome, the reason, whether a retry can succeed, and whether the caller must stop.

Rationale: the fleet monitor decides between retry and stop today by matching the reason and the message wording.

Carries: new.

### R-STATE-020: A Dead Message is Not a Target Error

The send tool SHALL report a saved message that died with its own outcome and its own exit code.

Carries: new.

### R-STATE-021: Dead Messages Say Whether Delivery Was Possible

The state of a dead saved message SHALL say whether the message was never sent or may have been delivered.

Amends: R-STATE-014.

Carries: new.

### R-STATE-022: One Reading of Card Status

Every tool that asks whether a card is open or resolved SHALL get the answer from one shared function that reads only the card's `status`.

Rationale: four modules read it four ways today, and one counts answered cards as open.

Carries: new.

### R-STATE-023: Decision Card States

A decision card's `status` SHALL be one of `open`, `interim`, `deferred`, `answered`, `withdrawn`, `superseded`, and `duplicate`, where only the last four are final, and every status change SHALL add an entry to the card's history.

Carries: new (owner decision).

### R-STATE-024: Decision Card Transitions

A card SHALL change status only as follows: `open` to any other status; `interim` to `answered`, `withdrawn`, `superseded`, or `duplicate`; `deferred` to `open`, `answered`, `withdrawn`, or `superseded`; and `answered` back to `open` only when the owner reopens it.

Carries: new (owner decision).

### R-STATE-048: Interim Rulings

An agent that acts on its own ruling for an open card SHALL move the card to `interim` and record the option, the reason, who applied it, and when, and only the owner's answer, or a withdrawn, superseded, or duplicate status, SHALL close an `interim` card.

Carries: new (owner decision).

### R-STATE-049: Answers Say Whether They Confirm the Interim Ruling

An answer to a card that held an interim ruling SHALL record whether it confirms or overrides that ruling.

Carries: new (owner decision).

### R-STATE-050: No Silent Defaults

Decision cards SHALL have no silent default, deadline-driven default, or defaulted status.

Rationale: every open question needs the owner's answer or another closing status; interim rulings replace silent defaults.

Carries: new (owner decision).

### R-STATE-051: Archive and Follow-Up Are Dated Fields

Archiving a card SHALL set its `archived_at` field and leave it in the one card list, and completing the follow-up on a resolved card SHALL set its `followed_up_at` field.

Carries: new (owner decision).

### R-STATE-052: Deferred Cards Name a Revisit Time

A `deferred` card SHALL carry a `revisit_at` time, and SHALL be reported as due when that time passes.

Carries: new (owner decision).

### R-STATE-025: Check Results Tell Resolutions Apart

The decision log's check command SHALL give a different result for an open card, an answered card, a withdrawn or superseded card, and a missing card.

Carries: new.

### R-STATE-026: State is Not Rebuilt From a Log

The current state of each state machine SHALL be stored in the store its owning module names, and no tool SHALL work out a current state by replaying a log.

Rationale: eight machines keep their state as event log lines today, so a rotated or reworded line changes the state.

Carries: new.

### R-STATE-027: The No-Idle Ladder Lives in the Monitor State

The fleet monitor's state file SHALL hold, for each open no-idle check, its state, its miss count, its rung, and the state of its operator card.

Amends: R-FLEET-048, R-FLEET-049, R-FLEET-050.

Carries: new.

### R-STATE-028: One Shape for Outcome Checks

Captain checks and duty checks SHALL use one record shape, with a scope field from a closed list.

Carries: new.

### R-STATE-029: Closed Reset Outcomes

The outcome that ends a no-idle check SHALL come from a closed list.

Carries: new.

### R-STATE-030: One Record per Uncertain Wake

A wake whose delivery is uncertain SHALL be recorded once, under its wake id, with one state from a closed list.

Rationale: the same fact is held in four places today.

Amends: R-FLEET-065.

Carries: new.

### R-STATE-031: Protected Wake Files Are Derived

Whether a wake file is protected from cleanup SHALL be worked out from the state of its wake record, and SHALL NOT be a second stored list.

Carries: new.

### R-STATE-032: Normalized Seat States

The suite SHALL read each seat's reported status through one shared function that returns a state from a closed list.

Carries: new.

### R-STATE-033: An Unrecognized Reported Status is Unknown

A status from herdr that is not in the list SHALL be read as `unknown`, with its cause recorded.

Rationale: this is the one exception to R-STATE-006, because the value comes from outside the suite.

Carries: R-FLEET-026.

### R-STATE-034: The Cause of Blocked is Kept

A seat read as blocked SHALL carry its cause from a closed list: an open dialog, a screen pattern, or idle with assigned work.

Carries: new.

### R-STATE-035: The Cause of Unknown is Kept

A seat read as unknown SHALL carry its cause from a closed list: unclassified by herdr, a missing status field, or a pane with no agent listed.

Carries: new.

### R-STATE-036: One Meaning per Exit Code Across the Suite

Exit codes `0`, `1`, and `2` SHALL mean success, error, and usage error in every tool, and every other code SHALL have one meaning across the whole suite, from a block of numbers reserved for its tool in one shared table.

Rationale: exit 3 has six unrelated meanings today, and the owner approved renumbering documented codes in the rebuild.

Amends: R-OUT-015.

Carries: new (owner decision).

### R-STATE-037: Episodes Outlive a Restart

An episode that opened a card, an alert, or a file SHALL be stored, so that the tool can close what it opened after a restart.

Carries: new.

### R-STATE-038: One Miss Counter per Watched Name

The count of consecutive misses for a watched name SHALL be stored once and used by every tool that drops or adds the name.

Amends: R-FLEET-019, R-FLEET-034.

Carries: new.

### R-STATE-039: The Monitor State File Has a Schema

The fleet monitor's state file SHALL have a schema that lists every key, and the monitor SHALL check the file against it on load and before every write.

Carries: R-FLEET-020, R-FLEET-066.

### R-STATE-040: No Unread Fields

The fleet monitor's state file SHALL hold no field that no tool reads.

Rationale: today the backlog time stamp is written and never read; R-STATE-060 now reads it.

Carries: new.

### R-STATE-041: A Claim Exists Only While a Task is in Progress

A task SHALL hold a claim only while its status is `in_progress`, and every change out of `in_progress` SHALL clear the claim.

Amends: R-PEER-006.

Carries: new.

### R-STATE-042: Task Field Rules Are Checked in One Place

One check SHALL enforce that a task has a completion time only when done, a blocked reason only when blocked, and a claim only when in progress.

Amends: R-TODOS-036, R-TODOS-037, R-TODOS-084.

Carries: new.

### R-STATE-043: One Definition of Open and Closed Tasks

Every tool that asks whether a task is open SHALL use the one definition the task tool's module gives.

Carries: new.

### R-STATE-044: Backend Statuses Behave Differently

A backend's status SHALL be one of `available`, `reserved`, `away`, and `suspect`, and each SHALL have its own behavior.

Carries: new (owner decision).

### R-STATE-045: A Reserved Backend Serves Only its Fleet

A `reserved` backend SHALL name the fleet it is reserved for, and only that fleet SHALL be allowed to use it.

Carries: new (owner decision).

### R-STATE-046: An Away Backend Has a Return Time

An `away` backend SHALL carry the time it is expected back, and SHALL return to `available` when that time passes unless it is reported away again.

Carries: new (owner decision).

### R-STATE-047: A Suspect Backend is Re-Checked

A `suspect` backend SHALL be used by no fleet, and SHALL be health-checked again, returning to `available` only when the check passes.

Carries: new (owner decision).

### R-STATE-053: Task States

A task's status SHALL be one of `pending`, `in_progress`, `blocked`, `in_review`, `done`, `cancelled`, `superseded`, and `duplicate`, where the last four are final; `blocked` SHALL require `blocked_reason`, `cancelled` SHALL require `reason`, and `superseded` and `duplicate` SHALL name the task they point to.

Carries: new (owner decision).

### R-STATE-054: Task Transitions

A task SHALL change status only as follows: `pending` to `in_progress`, `blocked`, or a final status; `in_progress` to `in_review`, `done`, `blocked`, `pending`, or another final status; `blocked` to `pending`, `in_progress`, or a final status other than `done`; `in_review` to `done` or `in_progress`; and a final status back to `pending` only with an explicit reopen switch, recorded in the history.

Carries: new (owner decision).

### R-STATE-055: Review is Optional

A task MAY reach `done` from `in_progress` directly or through `in_review`.

Carries: new (owner decision).

### R-STATE-056: No Stored Completion Time

The task file SHALL NOT store a separate completion time, since the status history records it.

Amends: R-TODOS-036, R-TODOS-037.

Carries: new (owner decision).

### R-STATE-057: The Last Session Id Lives in the Monitor State

The fleet monitor's state file SHALL hold each agent's last session id in its seat record, relaunch SHALL read it from there, and this SHALL be the only stored record of an agent's session.

Amends: R-FLEET-019.

Carries: new (owner decision).

### R-STATE-058: Clean Relaunch Starts a Fresh Session

A relaunch asked for with clean context SHALL start a new session, SHALL NOT resume the stored one, and SHALL replace the stored session id with the new session's id once the new session is confirmed.

Rationale: leads and admirals often relaunch an agent with clean context on the owner's instruction.

Carries: new (owner decision).

### R-STATE-059: A Relaunch Says Which Kind It Was

Every relaunch SHALL record and report whether it resumed the stored session or started a clean one, with the old and new session ids.

Carries: new (owner decision).

### R-STATE-060: Backlog-Review Wakes Are Spaced by a Period

The fleet monitor SHALL send a captain a backlog-review wake at most once per configurable period, by default the fleet's wake cadence (R-STATE-063), using the stored time of the last such wake.

Carries: new (owner decision).

### R-STATE-061: Setup Asks for the Wake Cadence

Fleet setup SHALL ask the operator how often the captain is woken, offering `daily` for a standalone captain that runs one system, `hourly` for a captain managing an active fleet, and `every-4-hours` as the default for other fleets, and SHALL store the choice in the fleet's policy.

Carries: new (owner decision).

### R-STATE-062: A Busy Fleet Skips its Scheduled Wake

A scheduled wake SHALL be skipped, with a recorded reason code, when the fleet already has work in progress that keeps the captain informed.

Rationale: hourly wakes on an active fleet are often unnecessary because work is already flowing.

Carries: existing behavior, no earlier id.

### R-STATE-063: The Backlog-Review Period Follows the Cadence

The default backlog-review period of R-STATE-060 SHALL match the fleet's wake cadence unless the policy sets it separately.

Carries: new.

## State Inventory

The audit found these 27 state machines.
The specification fixes each one's states and transitions; the proposed states below are the audit's.
The work log has no state machine.

- Machine 1, Seat state: proposed states: working, ready, blocked, unknown, with a cause for the last two; owning skill: shared; fix order: 5.
- Machine 2, Agent life cycle: proposed states: absent, starting, awaiting trust, ready, running, exiting, offline, failed; owning skill: agent-fleet; fix order: none given.
- Machine 3, Captain wake cycle: proposed states: one result per tick and a closed list of skip codes; owning skill: agent-fleet; fix order: none given.
- Machine 4, Backlog review: proposed states: idle, pending, delivered; owning skill: agent-fleet; fix order: none given.
- Machine 5, Uncertain wake: proposed states: ambiguous, acknowledged, superseded, abandoned; owning skill: agent-fleet; fix order: 4.
- Machine 6, Wake file: proposed states: unread, read, expired, superseded, deleted; owning skill: agent-fleet; fix order: none given.
- Machine 7, Inbox message: proposed states: unread, read; owning skill: agent-fleet; fix order: none given.
- Machine 8, Operator alert: proposed states: open, closed, damaged; owning skill: agent-fleet; fix order: none given.
- Machine 9, Captain no-idle check: proposed states: no check, window open, reprompt owed, admiral notified, operator card open, hung before any wake, reset; owning skill: agent-fleet; fix order: 3.
- Machine 10, Duty check: proposed states: the same record with a duty scope; owning skill: agent-fleet; fix order: none given.
- Machine 11, Hung pane and missing captain episodes: proposed states: absent, missing, found and closing, closed; owning skill: agent-fleet; fix order: 7.
- Machine 12, Stuck input: proposed states: clear, counting, card open; the input box read as empty, draft, or unverified with a cause; owning skill: agent-fleet; fix order: none given.
- Machine 13, Send result: proposed states: sent, queued, refused and worth retrying, refused for good, target missing, target invalid, message dead, usage error, not in herdr, herdr error, invalid input, uncertain; owning skill: herdr; fix order: 1.
- Machine 14, Saved message: proposed states: waiting, claimed, sent, dead and never sent, dead and possibly delivered, dropped; owning skill: herdr; fix order: none given.
- Machine 15, Background delivery and steering: proposed states: closed lists of steer results and delivery events; owning skill: herdr; fix order: none given.
- Machine 16, Daemon health: proposed states: starting, running, backing off, stopped; degraded conditions from a closed list; owning skill: agent-fleet; fix order: none given.
- Machine 17, Watch list membership: proposed states: absent, watched, missing, dropped, released; owning skill: agent-fleet; fix order: none given.
- Machine 18, Task status: proposed states: pending, in_progress, blocked, in_review, done, cancelled, superseded, duplicate (R-STATE-053 to R-STATE-056); owning skill: task-management; fix order: 8.
- Machine 19, Task claim: proposed states: unclaimed, claimed; owning skill: task-management; fix order: none given.
- Machine 20, Decision card: proposed states: open, interim, deferred, answered, withdrawn, superseded, duplicate; archived and followed-up are dated fields; owning skill: decision-log; fix order: 2.
- Machine 21, Notification outcome: proposed states: sent, failed, held for quiet hours, held for rate limit, dropped; owning skill: agent-fleet; fix order: none given.
- Machine 22, Backend status: proposed states: available, reserved (named fleet only), away (until a return time), suspect (re-checked), per R-STATE-044 to R-STATE-047; owning skill: agent-fleet; fix order: none given.
- Machine 23, Pool task: proposed states: unstarted, assigned, started, closed; derived, not stored; owning skill: agent-fleet; fix order: none given.
- Machine 24, Locks and grants: proposed states: lock: free, held, stale; grant: granted, started, expired, revoked; owning skill: shared, agent-fleet; fix order: none given.
- Machine 25, Trust record: proposed states: trusted, untrusted, refused, unknown, unwritable; owning skill: agent-fleet; fix order: none given.
- Machine 26, Budget reading and alert: proposed states: reading: ok, stale, unknown; alert: pending, partly delivered, delivered, abandoned; owning skill: agent-fleet; fix order: none given.
- Machine 27, Exit codes: proposed states: one table of code, name, meaning, and owning tool; owning skill: shared; fix order: 6.
