# On-Disk Format Requirements

## Overview

On-disk formats stay as they are today, except for the changes in this section and in the list at the end.
Each change below is approved by the owner.
Further changes the audit proposed are listed in [Proposed Format Changes, Approved by R-FMT-029](#proposed-format-changes-approved-by-r-fmt-029), and the owner approved all of them.

## Requirements

Each requirement ends with a `Carries:` line, and with an `Amends:` line where it changes an existing requirement.

### R-FMT-001: Formats Change Only as Listed

A tool-maintained file SHALL keep its current format, except where a requirement in this section changes it.

Carries: new.

### R-FMT-002: Event Log Entries Are Records

Each event log entry SHALL be a record that holds the time, an event name from a closed list, the subject, the outcome fields for that event, and an optional detail.

Amends: R-FLEET-037, R-FLEET-090.

Carries: new (findings F01, F16).

### R-FMT-003: Event Detail is Never Parsed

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

### R-FMT-007: Task History is Stored With the Task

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

### R-FMT-011: Inbox Files Carry a Message Kind

Each inbox file SHALL carry a `message_kind` from the closed list `message`, `wake`, and `alert` in its front matter, and its `kind` SHALL be the one file kind `agent-fleet-message` of R-FMT-025.

Amends: R-MAIL-005, R-MAIL-008.

Carries: new (finding F11; owner decision, OQ-11).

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

### R-FMT-016: One Moment is Stored Once

A file SHALL NOT store the same instant in two fields or two forms.

Carries: new (finding F02).

### R-FMT-017: Times Are Read From Fields

A tool SHALL read a time from a timestamp field, and SHALL NOT read a time from an id or a file name.

Carries: new (finding F02).

### R-FMT-035: Times in Ids and File Names

An id or a file name MAY hold one compact local time with its offset, in the form `YYYYMMDDTHHMMSS±HHMM`, followed by `-<n>` when two land in the same second, for sorting and for people only; the record's time SHALL always be a field, and no tool SHALL read a time from an id or a file name (R-FMT-017).

Carries: new (owner decision).

### R-FMT-018: One Stored Address Form

A stored reference to an agent for plain attribution, which says who sent or who wrote, SHALL be written as `name@fleet`.
A stored reference for assignment or acting, which says who is assigned or who acted, SHALL be an identity record as R-FMT-033 states.

Amends: R-ROLE-009, R-ROLE-020, R-FLEET-017.

Carries: new (finding F03; owner decision, OQ-12).

### R-FMT-032: Special Senders and Lanes Use the Same Address Form

The operator SHALL be written `operator@<fleet>`, the fleet monitor `fleet-monitor@<fleet>`, and a lane `<lane>@<fleet>`, and a pane SHALL NOT be part of an address but SHALL be stored in its own `pane` field when known.

Rationale: one form everywhere supports fleets that talk across hosts.

Carries: new (owner decision).

### R-FMT-033: Stored Identities Are Records

Where a stored item needs more than an address, it SHALL hold the identity as a record of `name`, `fleet`, and `type`, with the TUI as `tui` when known, and the `name@fleet` string SHALL be used for command input, for display, and for the plain attribution of R-FMT-018.

Carries: new (owner decision, OQ-12).

### R-FMT-034: The Agent Type List Has One Source

The closed list of agent types SHALL be read from the installed agent definitions of the host skills collection, with the built-in types `captain`, `admiral`, `watcher`, `human`, and `lane` added, which have no definition files, and a tool SHALL refuse a type that is in neither.

Carries: new (owner decision, OQ-TYPES; source of the list to confirm in the specification).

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

### R-FMT-025: Every File Names its Schema and Kind

Each tool-maintained file SHALL begin with a `schema` field holding an integer format version and a `kind` field naming the file type, such as `agent-fleet-todo`.

Rationale: the tools refuse an old file by these two fields and never guess from its shape; a future format change is a schema bump.

Carries: new (owner decision).

### R-FMT-026: Kinds Are a Closed List

The `kind` values SHALL be a closed list defined in one module, one per tool-maintained file type, each prefixed `agent-fleet-`.

Carries: new (owner decision).

### R-FMT-027: Agent-Only Short Data is NDJSON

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
- P-08: decision log cards gain a `note` type, a `blocking` field, and note fields in place of label lines and a question prefix (F15; owner decision, OQ-14).
- P-09: the budget watch window becomes two fields, and the degraded key becomes two fields (F15).
- P-10: work log `refs` and decision log `blocks` take the typed reference shape the task file already uses (F20).
- P-11: budget watch delivery outcomes become coded records (F21).
- P-12: one compact time form for ids and file names, never parsed (F02).
- P-13: saved message records store the split dead states of R-STATE-021 (herdr send state folder).
- P-14: each grant gets its own stored status, with the event log as the audit copy.
- P-15: decision cards gain an archived field and an applied-default time (follows R-STATE-023 and R-STATE-024).
- P-16: a task claim gains the time it was taken.

The new keys in the monitor state file (wake records, no-idle checks, episodes, one miss counter) fall under approved change 5 and need no separate approval.
