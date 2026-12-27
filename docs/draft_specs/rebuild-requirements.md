# Agent Fleet Rebuild Requirements

## Overview

Status: draft, not approved.
This document states the requirements for rebuilding the agent fleet suite in its own repository.
The suite is five skills and their shared code: `agent-fleet`, `herdr`, `decision-log`, `work-log`, and `task-management`.
The suite's existing requirement documents move to this repository and keep their ids.
This document adds only what the rebuild changes or newly requires.
The [Carry-Forward Register](#carry-forward-register) lists every existing requirement document and what happens to it.
A specification for each area says how these requirements are met.

Each requirement below ends with a `Carries:` line.
The line names the existing id it carries forward, or says `new`, or says `existing behavior, no earlier id`.
An `Amends:` line names an existing requirement whose text must change to agree.

Two audits feed this document.
The unstructured-text audit is folded in, and its findings are cited as F01 to F21.
The state-machine audit is folded in, and [State Inventory](#state-inventory) lists its 27 machines.

## Terms

- Host skills collection: the repository that installs this suite as an external skill.
- Tool-maintained file: a file that only one of the suite's tools may change.
- Record: a stored or printed item with named fields, as opposed to a sentence.
- Closed list: a fixed set of allowed values, defined in one place.
- Old format: a tool-maintained file written before the changes in [On-Disk Format Requirements](#on-disk-format-requirements).

## Packaging and Install Requirements

These requirements cover what the repository holds and how it installs.

### R-PKG-001: One Repository Holds the Suite

The repository SHALL hold the five skills and all code they share, with no code needed from the host skills collection at run time.

Carries: new.

### R-PKG-002: Installable as an External Skill Source

The host skills collection SHALL be able to install all five skills from this repository's git address with one source entry.

Carries: new.

### R-PKG-003: Shared Code Is Its Own Skill

The shared code SHALL be a sixth skill, `agent-fleet-lib`, with its own `SKILL.md`, and the other five skills SHALL load it from its installed location.

Rationale: the external-skills installer links only folders holding a `SKILL.md`, and the owner chose an explicit skill over path tricks or copies.

Carries: new (owner decision).

### R-PKG-004: One Copy of Shared Code in the Source

The repository SHALL keep one source copy of each shared module, and any other copy SHALL be generated from it and checked by the gate.

Carries: new.

### R-PKG-005: Tools Find Each Other From Their Own Location

A tool SHALL find the shared code and the other skills' tools from its own installed location, and SHALL NOT depend on a fixed path under a home folder.

Amends: R-FLEET-024.

Carries: new.

### R-PKG-006: Skill Names Stay the Same

The five skills SHALL keep their current names, command names, and switch names.

Rationale: agent instructions and service units already call them by these names.

Carries: new.

### R-PKG-007: A Missing Sibling Skill Is Reported

A tool that needs another skill of the suite SHALL fail with an error that names the missing skill and how to install it, when that skill is absent.

Carries: new.

### R-PKG-008: No Private Detail in the Repository

The repository SHALL NOT contain a private repository name, an agent name from a real fleet, a host name, a real fleet name, or a path that includes a user name.

Carries: new.

### R-PKG-009: Requirements and Specifications Move With the Code

The repository SHALL hold the requirements and specifications for everything it ships, and each carried requirement SHALL keep its existing id.

Carries: new.

### R-PKG-010: The Host Skills Collection Owns Sync Checks

The skills-sync check SHALL live in the host skills collection, and SHALL report how far its own checkout and each git external source clone, including this repository's, are behind; this repository SHALL NOT contain a sync check.

Amends: R-SETUP-008, R-SETUP-009, R-ROLE-026 (they move to the host skills collection).

Carries: new (owner decision).

## Implementation Requirements

These requirements cover the language and the quality gate.

### R-IMPL-001: Python Standard Library Only

Every tool and shared module SHALL run on Python with the standard library alone.

Carries: R-FLEET-023.

### R-IMPL-002: No Compiled Parts

The repository SHALL ship no compiled binary and SHALL need no build step to run a tool.

Carries: new.

### R-IMPL-003: Python 3.11 on Linux and macOS

Every tool SHALL run on Python 3.11 or newer on Linux and macOS, and the gate SHALL run the tests on Python 3.11 and on the latest Python release; Windows is not supported.

Carries: new (owner decision).

### R-IMPL-004: One Gate

`just ci` SHALL run every check the repository requires, and the hosted checks SHALL run the same gate.

Carries: R-FLEET-023.

### R-IMPL-005: Offline Tests

Every test SHALL run with no network access and without a running herdr server.

Carries: R-FLEET-023.

### R-IMPL-006: Coverage Does Not Drop

The gate SHALL fail when line or branch coverage of the suite's code falls below 100 percent.

Carries: R-FLEET-023.

### R-IMPL-007: No Lint Suppressions

The code SHALL pass the configured linters with no suppression comments.

Carries: R-FLEET-023.

### R-IMPL-008: Every Carried Requirement Has a Test

Each carried and each new requirement SHALL be cited by at least one specification section and at least one test.

Carries: new.

## State Machine Requirements

These requirements cover every item whose behavior depends on which state it is in.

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

### R-STATE-009: Task Status Is a State Machine

A task's status SHALL be one of a declared set of states, and a status change SHALL follow a declared set of allowed transitions.

Amends: R-TODOS-036 through R-TODOS-041, R-TODOS-057, R-TODOS-084.

Carries: new.

### R-STATE-010: Task Status History

Every task status change SHALL add one entry to the task's history with the new status, the time, and the actor, and no command SHALL edit or remove a history entry.

Amends: R-TODOS-110, R-TODOS-111, R-TODOS-112.

Carries: new.

### R-STATE-011: Decision Card Status Is the State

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

### R-STATE-015: Every State Has a Way Out or Is Final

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

### R-STATE-020: A Dead Message Is Not a Target Error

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

### R-STATE-026: State Is Not Rebuilt From a Log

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

### R-STATE-032: Normalised Seat States

The suite SHALL read each seat's reported status through one shared function that returns a state from a closed list.

Carries: new.

### R-STATE-033: An Unrecognised Reported Status Is Unknown

A status from herdr that is not in the list SHALL be read as `unknown`, with its cause recorded.

Rationale: this is the one exception to R-STATE-006, because the value comes from outside the suite.

Carries: R-FLEET-026.

### R-STATE-034: The Cause of Blocked Is Kept

A seat read as blocked SHALL carry its cause from a closed list: an open dialog, a screen pattern, or idle with assigned work.

Carries: new.

### R-STATE-035: The Cause of Unknown Is Kept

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

### R-STATE-041: A Claim Exists Only While a Task Is in Progress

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

### R-STATE-045: A Reserved Backend Serves Only Its Fleet

A `reserved` backend SHALL name the fleet it is reserved for, and only that fleet SHALL be allowed to use it.

Carries: new (owner decision).

### R-STATE-046: An Away Backend Has a Return Time

An `away` backend SHALL carry the time it is expected back, and SHALL return to `available` when that time passes unless it is reported away again.

Carries: new (owner decision).

### R-STATE-047: A Suspect Backend Is Re-Checked

A `suspect` backend SHALL be used by no fleet, and SHALL be health-checked again, returning to `available` only when the check passes.

Carries: new (owner decision).

### R-STATE-053: Task States

A task's status SHALL be one of `pending`, `in_progress`, `blocked`, `in_review`, `done`, `cancelled`, `superseded`, and `duplicate`, where the last four are final; `blocked` SHALL require `blocked_reason`, `cancelled` SHALL require `reason`, and `superseded` and `duplicate` SHALL name the task they point to.

Carries: new (owner decision).

### R-STATE-054: Task Transitions

A task SHALL change status only as follows: `pending` to `in_progress`, `blocked`, or a final status; `in_progress` to `in_review`, `done`, `blocked`, `pending`, or another final status; `blocked` to `pending`, `in_progress`, or a final status other than `done`; `in_review` to `done` or `in_progress`; and a final status back to `pending` only with an explicit reopen switch, recorded in the history.

Carries: new (owner decision).

### R-STATE-055: Review Is Optional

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

### R-STATE-062: A Busy Fleet Skips Its Scheduled Wake

A scheduled wake SHALL be skipped, with a recorded reason code, when the fleet already has work in progress that keeps the captain informed.

Rationale: hourly wakes on an active fleet are often unnecessary because work is already flowing.

Carries: existing behavior, no earlier id.

### R-STATE-063: The Backlog-Review Period Follows the Cadence

The default backlog-review period of R-STATE-060 SHALL match the fleet's wake cadence unless the policy sets it separately.

Carries: new.

### State Inventory

The audit found these 27 state machines.
The specification fixes each one's states and transitions; the proposed states below are the audit's.
The work log has no state machine.

| No. | State machine | Proposed states | Owning skill | Fix order |
| --- | --- | --- | --- | --- |
| 1 | Seat state | working, ready, blocked, unknown, with a cause for the last two | shared | 5 |
| 2 | Agent life cycle | absent, starting, awaiting trust, ready, running, exiting, offline, failed | agent-fleet | |
| 3 | Captain wake cycle | one result per tick and a closed list of skip codes | agent-fleet | |
| 4 | Backlog review | idle, pending, delivered | agent-fleet | |
| 5 | Uncertain wake | ambiguous, acknowledged, superseded, abandoned | agent-fleet | 4 |
| 6 | Wake file | unread, read, expired, superseded, deleted | agent-fleet | |
| 7 | Inbox message | unread, read | agent-fleet | |
| 8 | Operator alert | open, closed, damaged | agent-fleet | |
| 9 | Captain no-idle check | no check, window open, reprompt owed, admiral notified, operator card open, hung before any wake, reset | agent-fleet | 3 |
| 10 | Duty check | the same record with a duty scope | agent-fleet | |
| 11 | Hung pane and missing captain episodes | absent, missing, found and closing, closed | agent-fleet | 7 |
| 12 | Stuck input | clear, counting, card open; the input box read as empty, draft, or unverified with a cause | agent-fleet | |
| 13 | Send result | sent, queued, refused and worth retrying, refused for good, target missing, target invalid, message dead, usage error, not in herdr, herdr error, invalid input, uncertain | herdr | 1 |
| 14 | Saved message | waiting, claimed, sent, dead and never sent, dead and possibly delivered, dropped | herdr | |
| 15 | Background delivery and steering | closed lists of steer results and delivery events | herdr | |
| 16 | Daemon health | starting, running, backing off, stopped; degraded conditions from a closed list | agent-fleet | |
| 17 | Watch list membership | absent, watched, missing, dropped, released | agent-fleet | |
| 18 | Task status | pending, in_progress, blocked, in_review, done, cancelled, superseded, duplicate (R-STATE-053 to R-STATE-056) | task-management | 8 |
| 19 | Task claim | unclaimed, claimed | task-management | |
| 20 | Decision card | open, interim, deferred, answered, withdrawn, superseded, duplicate; archived and followed-up are dated fields | decision-log | 2 |
| 21 | Notification outcome | sent, failed, held for quiet hours, held for rate limit, dropped | agent-fleet | |
| 22 | Backend status | available, reserved (named fleet only), away (until a return time), suspect (re-checked), per R-STATE-044 to R-STATE-047 | agent-fleet | |
| 23 | Pool task | unstarted, assigned, started, closed; derived, not stored | agent-fleet | |
| 24 | Locks and grants | lock: free, held, stale; grant: granted, started, expired, revoked | shared, agent-fleet | |
| 25 | Trust record | trusted, untrusted, refused, unknown, unwritable | agent-fleet | |
| 26 | Budget reading and alert | reading: ok, stale, unknown; alert: pending, partly delivered, delivered, abandoned | agent-fleet | |
| 27 | Exit codes | one table of code, name, meaning, and owning tool | shared | 6 |

## Structured Output Requirements

These requirements cover what tools print and what they write to logs.
They apply the findings of the unstructured-text audit.

### R-OUT-001: Standard Output Is One YAML Document

Each command SHALL print its result on standard output as one YAML document that parses on its own.

Amends: R-FLEET-181, R-FLEET-093.

Carries: R-MAIL-009 (extended to every tool; findings F07, F13, F14).

### R-OUT-002: YAML by Default in Every Tool

Every tool SHALL print YAML unless the caller asks for another form.

Rationale: one tool prints a single JSON line by default today (finding F08).

Carries: new.

### R-OUT-003: Results Are Records

A command that changes something SHALL report a record that holds the result from a closed list, the kind of item, its id, the file path, and each changed field with its old and new value.

Carries: new (finding F13).

### R-OUT-004: Lists Hold Only Items

A printed list SHALL hold only items of one shape, and a count of items left out SHALL be a separate field.

Amends: R-FLEET-178.

Carries: new (finding F07).

### R-OUT-005: The Summary Is a Field

The summary of a command's result SHALL be a named field of the output document, with its counts as separate values.

Amends: R-FLEET-181.

Carries: new (findings F06, F07).

### R-OUT-006: Saved Output Is Announced as a Record

When a tool saves long output to a file, what it prints SHALL be a YAML document that holds the file path, the number of lines saved, and the summary.

Amends: R-FLEET-182.

Carries: new (finding F07).

### R-OUT-007: One Type per Field

A printed field SHALL always hold the same type of value, and a status that explains a missing value SHALL be a separate field.

Carries: new (finding F12).

### R-OUT-008: Errors Are Records

A failed command SHALL report an error record that holds an error code from a closed list, a message, the item or path it concerns, and any remedy.

Amends: R-FLEET-082.

Carries: new (finding F05).

### R-OUT-009: Remedies Are Separate From Reasons

A record that says why something was refused or skipped SHALL hold the reason as a code from a closed list and SHALL hold any remedy in a separate field.

Carries: new (findings F04, F05, F08).

### R-OUT-010: A Command to Run Is Given as Its Arguments

A record that tells the reader to run a command SHALL give the command as a list of arguments, with any id it needs as a separate field.

Carries: new (finding F08).

### R-OUT-011: Notes Are Records

A note about a value the tool defaulted, corrected, repaired, or created SHALL be a record that holds a code from a closed list and the switch or file it concerns.

Amends: R-FLEET-085, R-FLEET-183.

Carries: new (finding F19).

### R-OUT-012: Outcomes Are Codes

An outcome field SHALL hold a code from a closed list, and any exit status or detail SHALL be a separate field.

Carries: new (finding F21).

### R-OUT-013: No Program Reads Meaning From Prose

No tool SHALL find a value by matching the wording of a message, a log line, a file name, or an id that another part of the suite wrote.

Rationale: seven modules read the event log by matching text today, so a reworded message breaks them without an error (findings F01, F15, F16).

Carries: new.

### R-OUT-014: Parts Are Stored Apart

A value made of several parts SHALL be stored as separate fields and joined only for display.

Carries: new (finding F15).

### R-OUT-015: Exit Codes Are Published as Data

Each tool's exit codes SHALL be listed once, with a name and meaning for each, in a file that both the code and the documents read.

Carries: new (finding F08).

### R-OUT-016: Check Reports Are Documents

The shared check report SHALL print one YAML document that lists each check with its status from a closed list, and the summary as a field.

Carries: new (finding F06).

### R-OUT-017: Prose Stays Where a Person Wrote It

Message bodies, card questions and answers, quoted operator evidence, work log titles and bodies, task titles and descriptions, and instruction text for an agent MAY stay as free text.

Carries: new.

### R-OUT-018: Service Log Lines Are Records

Each line a long-running tool writes to the service log SHALL hold a component, an event from a closed list, and its values as named fields.

Carries: new (finding F17).

### R-OUT-019: No JSON Output Mode

No tool SHALL offer a JSON output mode for its results; agent-only stored records follow R-FMT-027.

Carries: new (owner decision).

### R-OUT-020: A Terminal Gets a One-Line Error

When standard error is a terminal, a failed command SHALL also print one line, `Error: <message>`, on standard error, beside the error record on standard output.

Carries: new (owner decision).

## On-Disk Format Requirements

On-disk formats stay as they are today, except for the changes in this section.
Each change below is approved by the owner.
Changes the audit proposes beyond these are listed in [Proposed Format Changes Not Yet Approved](#proposed-format-changes-not-yet-approved).

### R-FMT-001: Formats Change Only as Listed

A tool-maintained file SHALL keep its current format, except where a requirement in this section changes it.

Carries: new.

### R-FMT-002: Event Log Entries Are Records

Each event log entry SHALL be a record that holds the time, an event name from a closed list, the subject, the outcome fields for that event, and an optional detail.

Amends: R-FLEET-037, R-FLEET-090.

Carries: new (findings F01, F16).

### R-FMT-003: Event Detail Is Never Parsed

The detail of an event log entry SHALL be free text for people, and no tool SHALL read a value from it.

Carries: new.

### R-FMT-004: Event Names Are Added Only in the List

An event name SHALL be accepted by the event log writer only when it is in the closed list.

Carries: new.

### R-FMT-030: Free-Text Notes in the Event Log

An agent MAY add a `note` event whose only content is its `detail` free text, and no tool SHALL read meaning from a note.

Carries: new (owner decision).

### R-FMT-031: Wake Acknowledgements Are Typed

A captain's acknowledgement of a wake SHALL be an `ack` event that holds the `wake_id`, an `outcome` code from a closed list, and an optional `detail`.

Carries: new (owner decision).

### R-FMT-005: Wake Log Reasons Are Codes

Each wake log entry that records a skip or an error SHALL hold a reason code from a closed list.

Carries: new (finding F04).

### R-FMT-006: Wake Log Remedies Are Separate

A wake log entry that has a remedy SHALL hold it in a field separate from the reason code.

Carries: new (finding F04).

### R-FMT-007: Task History Is Stored With the Task

The task file SHALL store each task's status history as required by R-STATE-010.

Carries: new.

### R-FMT-008: The Decision Log Holds One List of Cards

The decision log file SHALL hold its cards in one list, and SHALL NOT file a card in a section that disagrees with its status.

Amends: R-FLEET-121.

Carries: new.

### R-FMT-009: Monitor State Holds Explicit States

The fleet monitor's state file SHALL hold the seat and captain states of R-STATE-012 and R-STATE-013, and SHALL NOT hold a flag that only makes sense together with another flag.

Carries: new.

### R-FMT-010: Inbox Messages Carry an Id

Each inbox message SHALL carry an id in its front matter that is unique within the fleet.

Amends: R-MAIL-005.

Carries: new.

### R-FMT-011: Inbox Messages Carry a Kind

Each inbox message SHALL carry a kind from a closed list in its front matter.

Amends: R-MAIL-005, R-MAIL-008.

Carries: new (finding F11).

### R-FMT-012: Replies Name What They Answer

An inbox message that answers another message SHALL carry that message's id in its front matter.

Carries: new.

### R-FMT-013: Read State by Folder May Stay

An inbox message's read state MAY stay recorded by the folder that holds it.

Carries: R-MAIL-006.

### R-FMT-014: One Stored Date and Time Form

Every stored date and time SHALL be written in ISO 8601 with an explicit timezone offset, and the tools SHALL write instants in the host's local offset (for example `2026-12-27T15:04:05-05:00`), to the second, not in UTC `Z`.

Amends: R-FLEET-081 (the accepted input forms stay; the stored form is this one).

Carries: new (owner decision; finding F02).

### R-FMT-015: Work Log Display Time Zone

The work log MAY store a time zone name beside an instant, for display only.

Carries: R-WORKLOG-007 (day boundaries still follow the root's zone).

### R-FMT-016: One Moment Is Stored Once

A file SHALL NOT store the same instant in two fields or two forms.

Carries: new (finding F02).

### R-FMT-017: Times Are Read From Fields

A tool SHALL read a time from a timestamp field, and SHALL NOT read a time from an id or a file name.

Carries: new (finding F02).

### R-FMT-035: Times in Ids and File Names

An id or a file name MAY hold one compact local time with its offset, in the form `YYYYMMDDTHHMMSS±HHMM`, followed by `-<n>` when two land in the same second, for sorting and for people only; the record's time SHALL always be a field, and no tool SHALL read a time from an id or a file name (R-FMT-017).

Carries: new (owner decision).

### R-FMT-018: One Stored Address Form

Every stored reference to an agent SHALL be written as `name@fleet`.

Amends: R-ROLE-009, R-ROLE-020, R-FLEET-017.

Carries: new (finding F03).

### R-FMT-032: Special Senders and Lanes Use the Same Address Form

The operator SHALL be written `operator@<fleet>`, the fleet monitor `fleet-monitor@<fleet>`, and a lane `<lane>@<fleet>`, and a pane SHALL NOT be part of an address but SHALL be stored in its own `pane` field when known.

Rationale: one form everywhere supports fleets that talk across hosts.

Carries: new (owner decision).

### R-FMT-033: Stored Identities Are Records

Where a stored item needs more than an address, it SHALL hold the identity as a record of `name`, `fleet`, and `type`, with the TUI `kind` when known, and the `name@fleet` string SHALL be used only for command input and display.

Carries: new (owner decision).

### R-FMT-034: The Agent Type List Has One Source

The closed list of agent types SHALL be read from the installed agent definitions of the host skills collection, and a tool SHALL refuse a type that is not in that list.

Carries: new (owner decision; source of the list to confirm in the specification).

### R-FMT-019: Bare Names Are Resolved on Input

A tool that accepts a bare agent name SHALL resolve it to `name@fleet` before it stores or prints it.

Carries: R-ROLE-020.

### R-FMT-020: Reserved Sender Names Stay a Closed List

The reserved sender names SHALL be a closed list defined in one module.

Carries: R-ROLE-008, R-FLEET-017.

### R-FMT-021: Counters Are Declared

A stored field that holds the highest id assigned so far SHALL be declared in the file's schema as an id counter.

Rationale: an id must never be reused after its item is deleted, so the counter cannot be worked out from the items that remain.

Carries: R-WORKLOG-002.

### R-FMT-022: Derived Fields Are Removed

A stored field whose value can be worked out from other stored fields SHALL be removed, except id counters (R-FMT-021) and each file's `meta.updated`, which SHALL stay as the time of the last change.

Rationale: `meta.updated` shows in a diff when a file last changed, which helps when reviewing git history.

Carries: new (owner decision).

### R-FMT-023: Work Log Day Files Do Not Repeat Fields

A work log day file SHALL NOT store at its top level a value that its file name or the root file already gives.

Carries: new.

### R-FMT-024: Schemas Ship With the Formats

Each tool-maintained file SHALL have one schema in the repository, and the tool SHALL check the file against it on every load and before every write.

Carries: R-FLEET-020, R-TODOS-012, R-TODOS-080, R-WORKLOG-004.

### R-FMT-025: Every File Names Its Schema and Kind

Each tool-maintained file SHALL begin with a `schema` field holding an integer format version and a `kind` field naming the file type, such as `agent-fleet-todo`.

Rationale: the tools refuse an old file by these two fields and never guess from its shape; a future format change is a schema bump.

Carries: new (owner decision).

### R-FMT-026: Kinds Are a Closed List

The `kind` values SHALL be a closed list defined in one module, one per tool-maintained file type, each prefixed `agent-fleet-`.

Carries: new (owner decision).

### R-FMT-027: Agent-Only Short Data Is NDJSON

A short data record that only agents read, such as a saved send message, SHALL be stored as NDJSON, one JSON object per line, so an agent can read one record in one line.

Rationale: YAML stays the form for anything a person reads; NDJSON is cheaper for single-line agent reads.

Carries: new (owner decision).

### R-FMT-028: Agent Type Comes From the Agent Definitions

A task assignee's `agent_type` SHALL hold an agent type from the closed list of predefined agent definitions, such as `researcher`, `reviewer`, `coder`, or `investigator`, and SHALL NOT hold an agent's name or its TUI kind.

Carries: new (owner decision; finding F03).

### R-FMT-029: Approved Further Format Changes

The proposed format changes P-01 to P-16 SHALL apply, with P-02 stored as NDJSON under R-FMT-027 and P-06 as R-FMT-028.

Carries: new (owner decision).

### Proposed Format Changes, Approved by R-FMT-029

The audit proposes these further on-disk changes.
The owner approved all of them (R-FMT-029).

- P-01: wake log `reasons`, `warnings`, and `alarm` become records with a code and a subject (F04).
- P-02: herdr saved message records move to NDJSON (R-FMT-027) and drop the second expiry field (F09, F02).
- P-03: the deliverer log becomes a list of records (F09).
- P-04: alert files become one YAML record with a state field, instead of a header line, a trailer line, and a file suffix (F10).
- P-05: wake files gain front matter with the wake id and reasons (F11).
- P-06: a task's assignee becomes one identity shape, and `agent_type` holds an agent type from the predefined agent definitions (R-FMT-028; F03).
- P-07: decision log evidence `where` becomes a kind and a reference (F03).
- P-08: decision log cards gain a kind and note fields in place of label lines and a question prefix (F15).
- P-09: the budget watch window becomes two fields, and the degraded key becomes two fields (F15).
- P-10: work log `refs` and decision log `blocks` take the typed reference shape the task file already uses (F20).
- P-11: budget watch delivery outcomes become coded records (F21).
- P-12: one compact time form for ids and file names, never parsed (F02).
- P-13: saved message records store the split dead states of R-STATE-021 (herdr send state folder).
- P-14: each grant gets its own stored status, with the event log as the audit copy.
- P-15: decision cards gain an archived field and an applied-default time (follows R-STATE-023 and R-STATE-024).
- P-16: a task claim gains the time it was taken.

The new keys in the monitor state file (wake records, no-idle checks, episodes, one miss counter) fall under approved change 5 and need no separate approval.

## Old Format Requirements

These requirements cover files written before the format changes.

### R-COMPAT-001: Only the New Formats Are Read and Written

Each tool SHALL read and write only the formats this document and its specifications define.

Carries: new.

### R-COMPAT-002: Old Formats Are Refused

A tool that meets a file in an old format SHALL fail with an error, and SHALL leave the file unchanged.

Carries: new.

### R-COMPAT-003: The Refusal Names the Fix

The error for an old-format file SHALL name the file, say that it is in an old format, and name the `agent-fleet-migrate` skill as the way to convert it.

Carries: new.

### R-COMPAT-004: Old and New Are Told Apart by Schema and Kind

A file without the `schema` and `kind` fields of R-FMT-025, or with an older `schema`, SHALL be treated as an old-format file, and a tool SHALL NOT guess from its shape.

Carries: new.

### R-COMPAT-005: Old Is Not the Same as Damaged

A tool SHALL report an old-format file with the old-format error, and SHALL NOT repair it as a hand edit.

Rationale: the hand-edit repair of R-FLEET-094 would otherwise rewrite part of an old file and hide the need to migrate.

Amends: R-FLEET-094, R-FLEET-096.

Carries: new.

### R-COMPAT-006: A Long-Running Tool Reports and Keeps Running

The fleet monitor SHALL report an old-format file as a degraded state that names the file and the migration skill, and SHALL NOT exit because of it, unless the file is its own policy or state file.

Carries: R-FLEET-007, R-FLEET-041 (applied to old formats).

### R-COMPAT-007: A Refusal in One File Does Not Hide the Others

A command that reads many files SHALL report each old-format file it refused, SHALL still report what it read from the others, and SHALL exit with an error status.

Carries: R-FLEET-246 (applied to old formats).

## Migration Boundary Requirements

These requirements keep migration out of this repository.

### R-MIG-001: No Migration Code

The repository SHALL contain no code that converts an old-format file or an old location to a new one.

Carries: new.

### R-MIG-002: No Second Reader

The repository SHALL contain no code path that reads an old format, an old file name form, or an old key name, other than the check that refuses it.

Carries: new.

### R-MIG-003: Formats Are Published for the Migration Skill

The repository SHALL publish each new format's schema, so that a separate tool can write files the suite accepts.

Carries: new.

## Safe-Send Requirements

Safe-send has no earlier requirement ids.
These requirements record the behavior that works today and must not change.
The remaining safe-send behavior is carried from the herdr skill's safe-send reference.

### R-SEND-001: Never Type Over Unsubmitted Text

The send tool SHALL send to a pane only after it has read the input box as empty, except through the last-resort tier that the caller asks for by name.

Carries: R-FLEET-005.

### R-SEND-002: Chrome Is Matched by Shape

The send tool SHALL recognise frame rules, footers, and status bars by their shape and not by their wording.

Carries: existing behavior, no earlier id.

### R-SEND-003: Frame Rule Shape

A frame rule SHALL be a line that starts at the first column with `─` or `━`, ends with one of them, and holds an unbroken run of at least 20 of them.

Carries: existing behavior, no earlier id.

### R-SEND-004: Top Rule Width

The input box SHALL be read as the lines between the last two frame rules only when the top rule is no wider than the bottom rule and at most 5 columns narrower.

Carries: existing behavior, no earlier id.

### R-SEND-005: An Empty Box Is Exactly One Line

A framed input box SHALL read as empty only when it holds exactly one line, the prompt row.

Carries: existing behavior, no earlier id.

### R-SEND-006: The Pasted-Rule Gap Is Documented

The documentation SHALL state that a rule pasted at the first column, within 5 columns of the pane width, still passes as the top rule.

Rationale: the gap is known and accepted, and a reader must not take the check for a complete guard.

Carries: existing behavior, no earlier id.

### R-SEND-007: Placeholders Are Matched Exactly

An idle prompt or a placeholder SHALL be recognised only by its exact text.

Carries: existing behavior, no earlier id.

### R-SEND-008: Unknown Chrome Is Refused, Not Guessed

An unknown line below an empty prompt row SHALL be refused, as typed text when it directly follows the prompt row and as unrecognised chrome when it follows a blank line or known chrome.

Carries: existing behavior, no earlier id.

### R-SEND-009: A Failed Send Is Never Resent

A message whose send failed after typing may have begun SHALL NOT be sent again by the tool.

Carries: R-FLEET-043.

## Kept Behavior Requirements

The owner named these behaviors as fixed and working.
Each SHALL behave after the rebuild as it does today, apart from the output and format changes above.

### R-KEEP-001: Session Naming for the Pi Kind

The kind data SHALL keep the session naming and terminal title form confirmed live on pi 1.12.

Carries: existing behavior, no earlier id (R-FLEET-013 covers kind data).

### R-KEEP-002: An Unnamed Caller Is Told How to Name Itself

When the calling pane has no agent name, the tool SHALL say so and SHALL give the command that names it.

Carries: existing behavior, no earlier id (R-FLEET-135 covers who may act).

### R-KEEP-003: Fleet Search

Fleet search and the shared matcher SHALL keep their rg-style switches, their sources, their ranking, and whole cards in every hit.

Carries: R-FLEET-244 through R-FLEET-249.

### R-KEEP-004: Long Output in a Private Folder

Output over the line limit SHALL be saved in a private per-user temporary folder, and saved files older than 30 days SHALL be deleted on each save.

Carries: R-FLEET-182.

### R-KEEP-005: Lane Limits

Lane limits SHALL inform captains, and a fleet's allocation SHALL be enforced only when a seat starts.

Carries: R-FLEET-054, R-FLEET-194, R-FLEET-195.

### R-KEEP-006: Relaunch

Relaunch SHALL keep its session continuity, its checks before the exit, and its move to the configured home.

Carries: R-FLEET-124, R-FLEET-184 through R-FLEET-187, R-FLEET-214, R-FLEET-215, R-FLEET-224, R-FLEET-226 through R-FLEET-229.

### R-KEEP-007: Who May Run an Agent

The rules for who may launch, relaunch, or stop an agent, and the trust switch, SHALL stay as they are.

Carries: R-FLEET-135, R-FLEET-241, R-FLEET-242, R-FLEET-243.

### R-KEEP-008: Kickoff

Kickoff SHALL keep printing one YAML document with the same sections.

Carries: R-FLEET-015.

## Carry-Forward Register

Every existing requirement keeps its id.
"Carry" means the text moves unchanged.
"Amend" means the text must change to agree with the requirement named.
"Review" means an owner question decides it.

| Existing document | Ids | What happens |
| --- | --- | --- |
| Agent fleet coordination | R-FLEET-001 to R-FLEET-243 | Carry, except the rows below |
| Same | R-FLEET-017 | Amend for R-FMT-018 |
| Same | R-FLEET-023 | Amend: its rules move to R-IMPL-001 through R-IMPL-007 |
| Same | R-FLEET-024 | Amend for R-PKG-005 |
| Same | R-FLEET-037, R-FLEET-090 | Amend for R-FMT-002 and R-FMT-003 |
| Same | R-FLEET-071 | Review: it refuses a legacy file (Q3) |
| Same | R-FLEET-081 | Amend for R-FMT-014 |
| Same | R-FLEET-082, R-FLEET-085 | Amend for R-OUT-008 and R-OUT-011 |
| Same | R-FLEET-093 | Amend for R-OUT-001 |
| Same | R-FLEET-094, R-FLEET-096 | Amend for R-COMPAT-005 |
| Same | R-FLEET-121 | Amend for R-FMT-008 |
| Agent-friendly output | R-FLEET-178 to R-FLEET-183 | Carry; amend 178, 181, 182, 183 for R-OUT-004 through R-OUT-006 and R-OUT-011 |
| Fleet search | R-FLEET-244 to R-FLEET-249 | Carry (R-KEEP-003) |
| Command input | R-FLEET-151 to R-FLEET-156 | Carry |
| Configuration folder | R-FLEET-157, R-FLEET-160 | Carry |
| Same | R-FLEET-158, R-FLEET-159, R-FLEET-161 | Review: they move old paths (Q3) |
| Agent notes | R-FLEET-162 to R-FLEET-171 | Carry |
| Policy key removal | R-FLEET-177 | Carry |
| Relaunch into the configured home | R-FLEET-184 to R-FLEET-187, 214, 215, 226 to 229 | Carry (R-KEEP-006) |
| Fleet budget | R-FLEET-101 to R-FLEET-117, 188 to 206, 216, 217, 219 | Carry; records that live in the event log follow R-FMT-002 |
| Agent rename, fleet rename | R-FLEET-210 to R-FLEET-212, R-FLEET-232 to R-FLEET-236 | Carry |
| Agent mail | R-MAIL-001 to R-MAIL-010 | Carry; amend 005 and 008 for R-FMT-010 through R-FMT-012 |
| Fleet roles | R-ROLE-001 to R-ROLE-028 | Carry; amend 009 and 020 for R-FMT-018; R-ROLE-010 and R-ROLE-026 are Review (Q3, Q4) |
| Armada | R-ARMADA-001 to R-ARMADA-013 | Carry; R-ARMADA-011 is Review (Q3) |
| Envoy agents | R-ENVOY-001 to R-ENVOY-006 | Carry |
| Fleet setup check | R-SETUP-001 to R-SETUP-012 | Carry, except R-SETUP-008 and R-SETUP-009, which move to the host skills collection (R-PKG-010) |
| Meta repositories | R-META-001 to R-META-017 | Carry |
| Peer agents in lanes | R-PEER-001 to R-PEER-018 | Carry |
| Task management | R-TODOS-001 to R-TODOS-112 | Carry; amend 014, 036 to 041, 057, 084, 110 to 112 for R-STATE-009, R-STATE-010, and R-FMT-022 |
| Work log | R-WORKLOG-001 to R-WORKLOG-008 | Carry; the stored time form follows R-FMT-014 and R-FMT-015 |
| Decision log | no ids of its own | Its specification moves; new ids are needed for what it requires |
| Safe-send | no ids of its own | R-SEND-001 to R-SEND-009, with the rest still to be given ids from the reference |
| YAML subset, schema subset, file repair, tolerant command line | R-FLEET-023, R-FLEET-077 to R-FLEET-097 | Carry with their specifications |
| External skills, private forks, shared agent templates | R-EXTSKILL, R-PFORK | Not moved; they stay with the host skills collection |

## Open Questions for the Owner

1. Answered: existing ids are kept.
2. Answered: `schema` and `kind` fields (R-FMT-025, R-FMT-026, R-COMPAT-004).
3. Answered: all compatibility code moves to agent-fleet-migrate (R-MIG-001, R-MIG-002).
4. Answered: the host skills collection handles both checks (R-PKG-010).
5. Answered: shared code is the `agent-fleet-lib` skill (R-PKG-003).
6. Answered: one coordinated switch. One host skills collection change removes the old copies and adds the git source; each host migrates, installs, and restarts its fleet monitor, accepting a few minutes down.
7. Answered: R-STATE-023, R-STATE-024, R-STATE-048 to R-STATE-052.
8. Answered: R-STATE-053 to R-STATE-056.
9. Answered: keep `meta.updated` and the id counters; remove the work log day file's `meta.id` and `meta.timezone` (R-FMT-022, R-FMT-023).
10. Answered: compact local time with offset in ids and file names, never parsed (R-FMT-035); stored times use local offsets (R-FMT-014).
11. Answered: operator@fleet, fleet-monitor@fleet, lane@fleet; panes in their own field (R-FMT-032).
12. Answered: no JSON mode; a one-line Error on stderr when it is a terminal (R-OUT-019, R-OUT-020).
13. Answered: all approved with changes (R-FMT-027 to R-FMT-029).
14. Answered: `note` events allowed, and wake acknowledgements are typed `ack` events (R-FMT-030, R-FMT-031).
15. Answered: Python 3.11 or newer, Linux and macOS only (R-IMPL-003).
16. Answered: yes, it is a public name.
17. Answered: 100 percent line and branch coverage holds (R-IMPL-006).
18. Answered: the same split as the host skills collection: MIT for code and tooling, CC BY 4.0 for skill and documentation content.
19. Answered: nothing is deferred; everything moves.
20. Answered: report each old file, show the rest, exit with an error status (R-COMPAT-007).
21. Answered: backend statuses each behave differently (R-STATE-044 to R-STATE-047). Still open: how a suspect backend is health-checked, and who may set each status.
    The code treats all three as "not available" today.
22. Answered: renumber, with one shared table and a block per tool (R-STATE-036).
23. Answered: no overdue or defaults; archived is a dated field (R-STATE-050, R-STATE-051).
    This extends question 7.
24. Answered: reopen needs an explicit switch and goes to pending (R-STATE-054).
    This extends question 8.
25. Answered: in the monitor state's seat record; clean relaunch starts and records a fresh session (R-STATE-057 to R-STATE-059).
26. Answered: at most once per period, 4 hours by default (R-STATE-060).
