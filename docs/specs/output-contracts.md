# Output Contracts

## Overview

This specification fixes what every tool prints and what it logs, so that no program has to read meaning from a sentence.
It meets the [Structured Output Requirements](../requirements/structured-output-requirements.md) and the exit-code requirement R-STATE-036 of the [State Machine Requirements](../requirements/state-machine-requirements.md).
The shared writer is the module `records` of `agent-fleet-lib`, and every tool prints through it.

## The Output Document

Traces To: R-OUT-001, R-OUT-002, R-OUT-005, R-OUT-007, R-OUT-019, R-OUT-017

A command prints exactly one YAML document on standard output, and the document parses on its own, with no text before or after it.
YAML is the default of every tool, so no tool has a JSON mode and no flag asks for one.
A tool with a second view for people offers it under the switch `--text`, and the text view is generated from the same data as the document.

The document is a mapping with these top-level keys, each present only when it applies.

- `result`: a record of what a changing command did (see [Result Records](#result-records)).
- `items`: a list that holds only items of one shape.
- `truncated`: the record of what a capped list left out.
- `summary`: the summary of the result, as the next section says.
- `notes`: the list of [Note Records](#note-records).
- `warnings`: a list of records of `code`, `subject`, and `message`, for a condition the caller should see that does not fail the command, such as a configuration that could not be read; it is never an `Error:` line on standard error.
- `error`: the [Error Record](#error-records), present on a failed command.
- Other keys that the command's own contract names, such as `file` and `log` for the decision log.

A field always holds the same type of value.
A status that explains a missing value is its own field beside it, such as `behind: {status: unknown, commits: null}`, and a field is never a number in one case and a sentence in another.
Free text stays free text in the places the requirements allow: message bodies, card questions and answers, quoted operator evidence, work log titles and bodies, task titles and descriptions, and instruction text for an agent (R-OUT-017).

## Lists, Summaries, and Saved Output

Traces To: R-OUT-004, R-OUT-005, R-OUT-006, R-KEEP-004

A printed list holds only items of one shape.
A count of items left out is the separate field `truncated: {shown, total, rerun}`, where `rerun` is the argument list that prints all of them, and it is never a string at the end of the list.
The summary is the field `summary`, a mapping of its counts as separate values and one `text` line for people, for example `summary: {errors: 0, open_tasks: 3, unread: 1, hidden: 0, text: "3 open tasks, 1 unread"}`.

When output is longer than the line limit, the tool saves the whole document to a file and prints a short document in its place.
That document holds `output: {saved_to, lines}` and `summary`.
The saved file is in a private per-user temporary folder, with owner-only permission, and each save deletes saved files older than 30 days (R-KEEP-004).
The line limit is the existing limit of the tolerant command line, and it is unchanged.

## Result Records

Traces To: R-OUT-003, R-OUT-012, R-OUT-014

A command that changes something reports `result`, a record with these fields.

- `outcome`: one of `created`, `updated`, `removed`, `unchanged`, `refused`, `would_create`, `would_update`, `would_remove`, and `would_repair`, the last four being the outcomes of a dry run.
- `type`: the type of item, such as `policy`, `grant`, `backend`, or `task`.
- `id`: the item's id.
- `path`: the file path.
- `changes`: a list of `field`, `old`, and `new`, one entry for each changed field.

An outcome field always holds a code from its closed list, and any exit status or detail is its own field.
A value made of several parts is stored as separate fields and joined only when it is displayed, so a record has `window: {start, resets}` and never a string with a separator.
A command that removes several items reports `removed: [{id, title}]`, `pruned_dependencies: [{task, removed}]`, and `remaining`.

## Error Records

Traces To: R-OUT-008, R-OUT-009, R-OUT-010, R-OUT-020

A failed command prints the document with an `error` record and exits with a nonzero code.
The record holds these fields.

- `code`: from the closed list of error codes, one table in `agent-fleet-lib` with the default message and exit code of each, which the tools extend.
- `message`: one sentence for a person.
- `subject`: the item, file path, or address it concerns.
- `candidates`: a list of choices, when the failure was an ambiguity, such as matching ids.
- `remedies`: a list of records of `label` and `command`.

A reason that something was refused or skipped is a code from a closed list, and a remedy is a separate field, never part of the reason.
A record that tells the reader to run a command gives it as `command`, a list of arguments, with any id it needs as its own field, for example `command: [herdr_send.py, pending, drop]` with `message_id: 20261227T150405-0500`.
When standard error is a terminal, the failed command also prints the one line `Error: <message>` there, beside the document on standard output.
When standard error is not a terminal, nothing is printed there.

## Note Records

Traces To: R-OUT-011

A value the tool defaulted, normalized, folded, repaired, or created is a record in `notes`, with `code`, the `switch` or `file` it concerns, and `from` and `to` when a value changed.
The codes are a closed list: `defaulted`, `normalized`, `folded_breaks`, `repaired`, `would_repair`, `saved_original`, `created`, `would_create`, `dropped`, `ignored`, `skipped_locked`, `no_captains`, `claim_skipped_no_fleet`, `clean_fallback`, `unknown_key_stripped`, `source_ignored`, `field_conflict`, and `returned_existing`, the note of a command that found the thing it was asked to record already recorded and returned it unchanged.
Notes are part of the one document, and a tool prints nothing for them on standard error.
A batch's check pass collects its notes and prints none, as it does today.

## Check Reports

Traces To: R-OUT-016

The shared check report prints one document: `checks`, a list of `name`, `status`, `exit_code`, `duration_seconds`, and `output_tail`, with `status` from the closed list `ok`, `failed`, `timeout`, and `error`; `warnings`, a list of `message`; and `summary`, with `errors`, `checks`, and `error_lines`.
A usage error of the report runner is an error record.
The `--text` view keeps the tail-friendly form, generated from the document.

## Service Log Lines

Traces To: R-OUT-018

Each line that a long-running tool writes to the service log is one YAML flow mapping on one line, with `component`, `event` from the closed list of the tool, and its values as named fields, plus an optional `message`.
An example is `{component: seat-watch, event: seat_gone, seat: worker1, reason: pane_vanished}`.
The log is for people and for the journal, and no tool reads a value back from it.

## No Meaning From Wording

Traces To: R-OUT-013, R-OUT-014

No tool finds a value by matching the wording of a message, a log line, a file name, or an id that another part of the suite wrote.
A caller reads the field that holds the value, and the codes and fields of these documents are the interface.
The gate's test suite includes a guard that fails when a reader module applies a pattern match to the text of a message or log line, found by a registry of allowed readers.

## Exit Codes

Traces To: R-STATE-036, R-OUT-015, R-OUT-021, R-OUT-022, R-OUT-020, R-STATE-017, R-STATE-020, R-STATE-007

One small table serves all six tools, and it is coded by reason, not by tool (R-STATE-036).
The table is the data file `skills/agent-fleet-lib/assets/exit-codes.yaml`, with a `code`, a `name`, a `meaning`, and a `remedy` for each row, and the code reads that file.
This section publishes the same table, and the gate's table test fails when the two differ.

The rows are:

- `0`, `success`: the command did what was asked, or found nothing to do.
- `1`, `general_error`: an error that has no row of its own; the error record's `code` says which.
- `2`, `usage_error`: the command line is wrong; the error record shows a corrected example.
- `10`, `refused_retryable`: a check refused for a reason that a corrected or a later call can clear, such as a busy input box.
- `11`, `old_format`: a file is in an old format; the remedy names the `agent-fleet-migrate` skill (see [Old-Format Refusal](old-format-refusal.md)).
- `12`, `lock_held`: another process holds the lock, or a second instance of a single-instance tool was refused.
- `13`, `missing_skill`: a required sibling skill is absent; the remedy names the install source.
- `14`, `target_not_ready`: the target agent or backend is not ready, such as a blocked dialog, a trust dialog, or no room.
- `15`, `budget_refused`: the budget gate refused the start.
- `16`, `integrity_failure`: a file, a state, or a policy is unusable in a way that only the operator can clear, which a service manager must not restart.
- `17`, `approval_required`: the change needs the user's explicit approval.
- `130`, `interrupted`: the caller interrupted the command.
- `143`, `terminated`: the command was terminated.

The finer codes stay in the error record's `code`, and the exit status says only the reason.
The old herdr, agent fleet, decision log, and shared numbers, `3`, `4`, `20`, `21`, `30` to `35`, `50` to `52`, `78`, `80`, `81`, and `124`, are retired, and a tool never exits with them; the numbers `10` to `16` now have the meanings above.
The sections below name the reason a refusal maps to; a code the sections do not name exits with `1`.

The shared command `help exit-codes` prints the table, and `help exit-codes <code>` or `help exit-codes <name>` prints the one row that matches (R-OUT-021).
When standard error is a terminal, the one-line error ends with `exit <code> (<reason>)`, such as `Error: the input box holds typed text; exit 10 (refused_retryable)`.

The classification of every error code follows R-OUT-022.
An error code caused by bad input is retryable and carries its remedy, as `unknown_switch` does for a switch that a command which changes something does not declare (BR-02).
The error code `template_unconfirmed` is retryable and exits `refused_retryable` (10), because a live check of the TUI clears it.
The error code `identity_invalid`, raised for a fleet name or an agent name that is not valid, exits `usage_error` (2) in every tool, because the command line is wrong; it is not a refusal that a later call clears.
The error code `tool_failed` covers a write that fails with an operating system error, such as the rename map write, and a delegated tool that fails; it exits `general_error` (1), its record names the tool or the file and the cause, and it is not retryable by itself.
The code `target_error` is not used: a pane that cannot be moved into the agent's home is the error code `target_not_ready`, which exits `target_not_ready` (14) and is retryable, because a later state of the pane or the home clears it.
The error code `field_conflict` is retryable and exits `refused_retryable` (10), because the operator or an agent can hand-edit the file to clear it.
The permanent codes are those of an integrity failure, `old_format`, `unsupported_file`, `file_invalid` (a file with a valid header that fails its schema, exit `integrity_failure` (16)), `registry_unreadable`, and `config_fatal`, and those of a condition only the operator can clear, such as `lock_held` by a dead process and `force_required`, which waits for the operator's explicit approval and so exits with `approval_required` (BR-01).

The fleet monitor's service unit prevents a restart on the exit statuses `11` and `16`, in place of the old `78`, `80`, and `35`.

## Kickoff Document

Traces To: R-KEEP-008, R-OUT-001, R-OUT-007

Kickoff prints one YAML document with the same sections as today, in this order: `kickoff`, `liveness`, `todos`, `inbox`, `rules`, `repos`, then `relays` for a captain, `evergreen` for a captain of a non-standalone fleet, `decision_log` when its log is missing, and `done`.
Each section keeps one type for each field.
`liveness` is `{status, reason, agents}`, with `agents` always a list and `status` one of `ok`, `skipped`, and `error`.
`collisions` is a list of `task` and `assignee`, and an empty list means none.
Errors are in the top-level `errors` list of `section`, `code`, and `message`, and the instruction blocks stay lists of text, one step to an item.
