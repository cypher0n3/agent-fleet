# File Formats

## Overview

This specification fixes the rules that every tool-maintained file follows: the header, the closed lists, the time form, the address form, counters, and schemas.
It meets the [On-Disk Format Requirements](../requirements/on-disk-format-requirements.md).
The files themselves are specified per skill.

- [Agent Fleet Files](file-formats-agent-fleet.md): the monitor state, the event log, the wake log, alert files, inbox files, the backend registry, the budget watch file, the policy, and the fleet configuration.
- [Herdr Files](file-formats-herdr.md): the saved message and the deliverer log.
- [Decision Log File](file-formats-decision-log.md).
- [Task File](file-formats-task-management.md).
- [Work Log Files](file-formats-work-log.md).

The approved proposed changes P-01 to P-16 are each placed in the document named in [Approved Changes by Place](#approved-changes-by-place).

## Formats Change Only as Listed

Traces To: R-FMT-001

A tool-maintained file keeps its current format, except where a requirement of the on-disk format requirements changes it.
Each change is placed in the document of the file it changes, and the [list of approved changes](#approved-changes-by-place) shows where each of P-01 to P-16 went.
A field that no specification here mentions keeps its name, type, order, and meaning.

## Header

Traces To: R-FMT-025, R-FMT-026, R-FMT-024, R-MIG-003

Every tool-maintained file begins with two fields, in this order.

- `schema`: an integer format version, `1` for the formats in these documents.
- `kind`: the name of the file type, one of the closed list below.

A front-matter file (an inbox message or a wake file) holds the two fields first in its front matter.
An NDJSON file holds them in every record, because each record can be read alone.
A format change later is a bump of `schema`, and a tool reads exactly the schema versions it implements.
The tools refuse an old file by these two fields and never guess from the file's shape (see [Old-Format Refusal](old-format-refusal.md)).

### File Kinds

Traces To: R-FMT-026

The kinds are one closed list in the module `file_kinds` of `agent-fleet-lib`, one kind for each file type, each starting `agent-fleet-`.

- `agent-fleet-config`: the fleet configuration file.
- `agent-fleet-policy`: the fleet monitor's policy.
- `agent-fleet-monitor-state`: the monitor state file.
- `agent-fleet-wake-log`: the wake log.
- `agent-fleet-event-log`: the event log.
- `agent-fleet-message`: an inbox file, whatever its message kind.
- `agent-fleet-backend-registry`: the host-wide backend registry.
- `agent-fleet-budget-watch`: the budget watch file.
- `agent-fleet-todo`: a task file.
- `agent-fleet-todo-settings`: the task tool's per-user settings file.
- `agent-fleet-decision-log`: a decision log.
- `agent-fleet-work-log-root`: the work log root file.
- `agent-fleet-work-log-day`: a work log day file.
- `agent-fleet-saved-message`: a saved send message.
- `agent-fleet-deliverer-log`: the background deliverer's log.
- `agent-fleet-budget-records`: the budget record store.
- `agent-fleet-backend-seats`: the record of the backend each live agent runs on.
- `agent-fleet-pace`: the budget check-in result file.
- `agent-fleet-hygiene`: the hygiene count result file.
- `agent-fleet-temp-agents`: the record of temporary agents.
- `agent-fleet-hang-watch`: the hang watch list.
- `agent-fleet-fleet-rename`: the record of a fleet rename in progress.

Every inbox file has the one kind `agent-fleet-message` and one schema, and a separate field `message_kind` holds its message kind from the closed list `message`, `wake`, and `alert` (R-FMT-011, OQ-11).
The field `kind` names only the file format, in every file.

## Closed Lists

Traces To: R-OUT-012, R-FMT-004, R-STATE-001, R-STATE-007

A closed list is defined in one place and read from there.
The lists that belong to a state machine are defined in its owning module and published in its section.
The other lists are in the data file `skills/agent-fleet-lib/assets/closed-lists.yaml`, one key for each list, and the gate's table test compares it with this documentation and with the code.
The lists are: the file kinds, the event names, the skip codes, the remedy codes, the notes codes, the error codes, the reset outcomes, the meter error codes, the card reference kinds, the send outcomes and reasons, the dead reasons, the reserved sender names, the address types, and the agent types.
The meter error codes are `command_failed`, the meter command exited non-zero, `command_timeout`, the command did not finish within `meter.timeout_seconds`, and `invalid_output`, the command printed output that is not a YAML mapping, omits a key, or holds a value out of range (maintainer addition).
A value is lowercase snake_case, with no exception: the wake cadence is stored as a number of seconds, and its presets are setup choices only.
A tool refuses a value that is not in its list, and a tool never adds a value to a list at run time.

## Time Forms

Traces To: R-FMT-014, R-FMT-015, R-FMT-016, R-FMT-017, R-FMT-035, R-MIG-003

Every stored date and time is an ISO 8601 instant with an explicit offset and whole seconds, in the host's local offset, such as `2026-12-27T15:04:05-05:00`.
A stored time is never written with the letter `Z`, and it has no fraction of a second.
The one helper `time_forms.now()` makes it, and `time_forms.parse()` reads the accepted input forms of the tolerant command line, which are unchanged: the stored form is this one.
Two instants are compared as instants, so a file may hold times of different offsets, as when the host's offset changes with daylight saving time.
A task's `due` stays a date, `YYYY-MM-DD`, with no time of day.

A file holds an instant once.
A record never holds the same instant in two fields or two forms, so the herdr saved message drops its second expiry field.

A required time field is never null, and no record is exempt from the schema because it was migrated (R-MIG-004).
A field that is null in the formats above is optional by design, such as `closed_at` while an alert is open.
A tool reads a time from a timestamp field, and from nothing else.
It never reads a time from an id or a file name, and it never reads a time from the name of a backup file.

An id or a file name may hold one compact local time, `YYYYMMDDTHHMMSS` followed by the offset as `+HHMM` or `-HHMM`, such as `20261227T150405-0500`.
When two land in the same second, `-<n>` follows, starting at `-2`.
The compact time is for sorting and for people, and the record's time is a field.

A work log keeps the zone rules of the work log (see [Work Log Files](file-formats-work-log.md)), and its day boundaries follow the root's zone.
A work log entry's instants carry the root's offset at that moment.

## Addresses and Identities

Traces To: R-FMT-018, R-FMT-019, R-FMT-020, R-FMT-032, R-FMT-033, R-FMT-034, R-FMT-028

A stored reference to an agent for plain attribution, which says who sent or who wrote, is the string `name@fleet`.
A stored reference for assignment or acting, which says who is assigned or who acted, is an identity record (R-FMT-018, R-FMT-033, OQ-12).
The operator is `operator@<fleet>`, the fleet monitor is `fleet-monitor@<fleet>`, and a lane is `<lane>@<fleet>`.
A pane is never part of an address, and it is stored in its own `pane` field when it is known.

A tool that accepts a bare name resolves it to `name@fleet` with the one resolver `identity.resolve()` before it stores or prints it, and a name with no resolvable fleet is a usage error.
The reserved sender names, `operator` and every name beginning `operator`, and `fleet-monitor`, are one closed list in the module `identity`, and they are compared without regard to case.
Names are matched without regard to case on input, and a stored address is lowercase (OQ-12).
The lookup of an agent's folder still uses the spelling of the agents-map key.

An identity record has `name`, `fleet`, and `type`, and `tui` when the TUI is known, named as herdr's `--tui` names it (Q-KIND).
The `name@fleet` string is also the form of command input and display.

These fields hold the string, as plain attribution: a message's `from` and `to`, the event log's `actor`, a decision card's `requester`, `owner`, `answer.by`, and `recorded_by`, a work log entry's `agent` and each append's `by`, a saved message's `from`, and the `recipient` of a budget alert.
These fields hold the record, as assignment or acting: a task's `assignee`, a task's `claim.by`, the `actor` of every entry in a task's `status_history` and in a decision card's `history`, and the `applied_by` of a card's `interim` mapping.
A field of any other file holds the form of its own section.

The `type` of an identity is a built-in type, an agent type, or `lane`.
The built-in types are `captain`, `admiral`, `watcher`, `human`, and `lane`, and they have no definition files (OQ-TYPES).
The agent types are the closed list read from the agent definitions of dotagents, whose file stems are the type names (Q-TYPESRC).
The built-in types have no definition file.
The tool finds the definitions in the folder named by the configuration key `agent_types.source`, which defaults to the folder `agent_sources` beside the skills root.
A definition is a `*.md` file whose YAML front matter, between `---` lines at the top, has a `name` equal to the file stem; the real files carry `schema`, `name`, `description`, `model`, and `color`.
A file with no front matter, such as `README.md`, is not a type, and a file whose `name` differs from its stem is skipped with a `source_ignored` note that names the file in `file` and the reason in `what`.
The set today is `architect`, `coder`, `docs-writer`, `feature-author`, `investigator`, `planner`, `researcher`, `reviewer`, `reviewer-go`, `spec-author`, and `test-runner`, plus the five built-in types.
A tool refuses a type that is in neither the built-in types nor that list, and it never stores an agent's name or its `tui` as a type.

## Counters and Derived Fields

Traces To: R-FMT-021, R-FMT-022, R-FMT-023

A field that holds the highest id assigned so far is declared in the schema as an id counter, with the annotation `x-id-counter`, because an id must not be reused after its item is deleted.
The id counters are `meta.last_ruling` of the decision log and `meta.last_entry` of a work log day file.
The decision log has no letter counter, because cards are never deleted and the next letter follows the highest letter held.
Every other field that can be worked out from other stored fields is removed.
Each file's `meta.updated` stays as the time of the last change, and its value is rewritten on every write.

The derived fields removed are these.

- A task's `completed` time (see [Task File](file-formats-task-management.md)).
- A work log day file's `meta.id`, which is its file name, and `meta.timezone`, which is its folder's code.
- A decision card's filing in an `open` or an `answered` list, which the `status` field already says, so the two lists become one.
- The stored `violation` flag of a no-idle check, the `unresolved_wakes` list, the `pending_reasons` copy, and the `clock.backlog` stamp, and the separate backlog-review period of the monitor state.

A day file stores at its top level only what neither its name nor the root file gives, which is its `meta.created`, `meta.updated`, and `meta.last_entry`.

## Schemas

Traces To: R-FMT-024, R-MIG-003, R-STATE-039

Each tool-maintained file has one schema file in the repository, in the `assets/` folder of its owning skill, written in the schema subset that `schema_lite` checks.
The tool checks the file against the schema on every load and before every write.
A write that fails the check changes nothing and reports the error record `validation_failed` with the schema path of the first failure.
The monitor state file's schema lists every key (R-STATE-039), and the specification names the owning module of each key (R-STATE-040, [Monitor State File](file-formats-agent-fleet.md#monitor-state-file)).
These per-kind schema files, listed in the index below, are the one source of the formats.
A separate migration tool reads them to write files that the suite accepts, and it loads them once they are published.
Until then the migration tool keeps its own `assets/formats.yaml`, written from these specifications; that file is a stopgap and not a second source, and it is replaced by the schema files, never kept beside them.
An index file, `skills/agent-fleet-lib/assets/schemas.yaml`, lists each kind and its current schema version under `schemas`, and the schema file's path, relative to the repository root, under `schema_files`; `file_kinds.schema_file(kind)` returns it.

## Agent-Only Short Records

Traces To: R-FMT-027

A short record that only agents read is NDJSON, one JSON object per line, in the herdr saved message file and nowhere else.
A file a person may read is YAML or Markdown with YAML front matter.
The one NDJSON writer and reader are in `agent-fleet-lib`, and the tools never write the output of a command as JSON.

## Approved Changes by Place

Traces To: R-FMT-029

- P-01: [Wake Log](file-formats-agent-fleet.md#wake-log).
- P-02: [Saved Message File](file-formats-herdr.md#saved-message-file).
- P-03: [Deliverer Log](file-formats-herdr.md#deliverer-log).
- P-04: [Alert File](file-formats-agent-fleet.md#alert-file).
- P-05: [Inbox Files](file-formats-agent-fleet.md#inbox-files).
- P-06: [Task File](file-formats-task-management.md#assignee).
- P-07: [Decision Log File](file-formats-decision-log.md#evidence).
- P-08: [Decision Log File](file-formats-decision-log.md#types-and-blocking).
- P-09: [Budget Watch File](file-formats-agent-fleet.md#budget-watch-file).
- P-10: [Typed References](#typed-references).
- P-11: [Budget Watch File](file-formats-agent-fleet.md#budget-watch-file).
- P-12: [Time Forms](#time-forms).
- P-13: [Saved Message File](file-formats-herdr.md#saved-message-file).
- P-14: [Grants](state-machines.md#grants).
- P-15: [Decision Log File](file-formats-decision-log.md#card-fields), changed as the owner's later answers require.
- P-16: [Task File](file-formats-task-management.md#claim).

## Typed References

Traces To: R-FMT-029, R-TODOS-089, R-TODOS-090, R-TODOS-091

A reference to another item is a record of `type`, `id`, and optionally `tracker` and `url`, the shape the task file already uses for `refs`.
The work log's `refs` and the decision log's `blocks` take this shape (P-10), and the decision log's `blocks` takes its types from the separate closed list `card_ref_types` of [Card References](file-formats-decision-log.md#card-references).
The built-in types are these, `other` covering anything not listed.
This list and the `ref_types` setting below are the only definition of a reference type, and the task file and the work log use it; the decision log does not.

- Agile and tracker units: `initiative`, `epic`, `feature`, `story`, `task`, `subtask`, `bug`, `spike`, `issue`, `pr` for a pull or merge request, `milestone`, `release`, `sprint`, `requirement`, and `spec`.
- Generic structure: `project`, `component`, `module`, `area`, `system`, `document`, and `section`.
- Writing: `book`, `part`, `chapter`, `scene`, `character`, `plot-thread`, and `location`.
- Games: `level`, `quest`, `mechanic`, `asset`, `encounter`, and `build`, with `character` shared with writing.
- `other`.

The settings key `ref_types`, a list of unique type names in the board's `config` mapping and in the user's settings file, adds types to the built-in list, as [Settings](task-management.md#settings) describes.
A type that is in neither the built-in list nor `ref_types` is refused with the error code `unknown_ref_type`, as [Ref Types](task-management.md#ref-types) describes, and the work log's `--ref` switch resolves a type the same way.
