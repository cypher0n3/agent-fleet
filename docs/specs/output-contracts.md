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

- `outcome`: one of `created`, `updated`, `removed`, `unchanged`, and `refused`.
- `kind`: the kind of item, such as `policy`, `grant`, `backend`, or `task`.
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
The codes are a closed list: `defaulted`, `normalized`, `folded_breaks`, `repaired`, `created`, `would_create`, `dropped`, `claim_skipped_no_fleet`, `source_ignored` (a setting that was invalid and was ignored), and `output_not_saved` (a long output that could not be saved was printed whole; the note holds the `reason`).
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

Traces To: R-STATE-036, R-OUT-015, R-STATE-017, R-STATE-020, R-STATE-007

One small table lists every exit code of the suite, coded by reason and not by tool (owner ruling OQ-06).
It is in the data file `skills/agent-fleet-lib/assets/exit-codes.yaml`, with a `code`, a `reason`, a `meaning`, and a `remedy` for each row, and the code reads that file.
This section publishes the same table, and the gate's table test fails when the two differ.
The codes `0`, `1`, `2`, `130`, and `143` are fixed, and every other code has one meaning across the suite.

- `0`: `success`, the command succeeded, or there was nothing to do; remedy: none needed.
- `1`: `general_error`, the command failed for a reason with no code of its own; remedy: read the error record's code and message.
- `2`: `usage_error`, the command line was wrong; remedy: fix the arguments, and run the command with --help.
- `10`: `refused_retryable`, the command refused its input or the item's state, and a corrected call can succeed; remedy: read the error record's remedies and candidates, correct the input, and run the command again.
- `11`: `old_format`, a file is in an old format, and the file was not changed; remedy: convert the file with the agent-fleet-migrate skill.
- `12`: `lock_held`, another process holds the file's lock; remedy: wait, and run the command again.
- `13`: `missing_skill`, a skill of the suite is not installed; remedy: install the whole suite through the host skills collection.
- `14`: `target_not_ready`, the target agent cannot take input now; remedy: wait until the target is ready, or read its pane, and try again.
- `15`: `budget_refused`, a budget rule refused the action; remedy: wait for the budget window, or ask the quartermaster or admiral for a grant.
- `16`: `integrity_failure`, a file or a stored state failed an integrity check; remedy: do not retry; an operator must inspect the file the error record names.
- `17`: `approval_required`, the change needs the user's explicit approval; remedy: get the user's approval, then rerun with --force.
- `130`: `interrupted`, the command was interrupted; remedy: run the command again.
- `143`: `terminated`, the command was terminated; remedy: run the command again once the cause is cleared.

The fine-grained code of a failure stays in the `code` field of the error record, and each error code names the exit reason it maps to and says whether a corrected call can succeed.
The shared function `exit_help.help_document(query)` answers `help exit-codes [code|name]` for every tool that exposes it.
When standard error is a terminal, the one line there ends with `exit <code> (<reason>)`.
The old per-tool blocks, and the old codes `3`, `4`, `78`, and `124`, are retired and are not reused.
The service unit of the fleet monitor changes its restart-prevention code from `78` to `16`, `integrity_failure`, and uses `11`, `old_format`, when its own policy or state file is in an old format, in the same change.

## Kickoff Document

Traces To: R-KEEP-008, R-OUT-001, R-OUT-007

Kickoff prints one YAML document with the same sections as today, in this order: `kickoff`, `liveness`, `todos`, `inbox`, `rules`, `repos`, then `relays` for a captain, `evergreen` for a captain of a non-standalone fleet, `decision_log` when its log is missing, and `done`.
Each section keeps one type for each field.
`liveness` is `{status, reason, agents}`, with `agents` always a list and `status` one of `ok`, `skipped`, and `error`.
`collisions` is a list of `task` and `assignee`, and an empty list means none.
Errors are in the top-level `errors` list of `section`, `code`, and `message`, and the instruction blocks stay lists of text, one step to an item.
