# Structured Output Requirements

## Overview

These requirements cover what tools print and what they write to logs.
They apply the findings of the unstructured-text audit.

## Requirements

Each requirement ends with a `Carries:` line, and with an `Amends:` line where it changes an existing requirement.

### R-OUT-001: Standard Output is One YAML Document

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

### R-OUT-005: The Summary is a Field

The summary of a command's result SHALL be a named field of the output document, with its counts as separate values.

Amends: R-FLEET-181.

Carries: new (findings F06, F07).

### R-OUT-006: Saved Output is Announced as a Record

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

### R-OUT-010: A Command to Run is Given as its Arguments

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

The shared exit codes SHALL be listed once, with a reason name, a meaning, and a remedy for each, in a file that both the code and the documents read.

Carries: new (finding F08).

Amended by: R-STATE-036.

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

When standard error is a terminal, a failed command SHALL also print one line, `Error: <message>`, on standard error, beside the error record on standard output, and the line SHALL end with `exit <code> (<reason>)`.

Carries: new (owner decision).

### R-OUT-021: Exit Codes Have a Shared Lookup

Every tool SHALL offer the command `help exit-codes [code|name]`, which prints the shared exit-code table or the one row that matches a code or a reason name.

Carries: new (owner decision, OQ-06).

### R-OUT-022: Refusals Caused by Bad Input Are Retryable

A refusal caused by bad input SHALL be reported as retryable, with the input and the remedy named, so that a corrected call succeeds.
A refusal SHALL be permanent only for an integrity failure or a condition that only the operator can clear.
Every error code in the closed list SHALL be classified retryable or permanent by this rule.

Amended by: R-OUT-024.

Carries: new (owner decision, OQ-05).

### R-OUT-023: Unknown States and Missing Fields Are Repaired First

An unknown state SHALL be mapped to the closed state when a deterministic step of R-FLEET-250 resolves it to exactly one state, such as a case or separator difference or a known alias, and the repair SHALL be reported as a note.
A missing field SHALL be filled when it can be derived, and the fill SHALL be reported as a note and not applied silently.
When neither repair applies, the refusal SHALL be retryable.

Amends: R-TODOS-057.

Carries: new (owner decision, OQ-05).

### R-OUT-024: A Refusal That Needs the User's Approval is Not Retryable

A refusal that needs the user's explicit approval, such as a missing `--force` on a destructive change, SHALL be reported as a permanent refusal with the exit reason `approval_required` and the error code `force_required`.
The tool SHALL NOT add the switch itself, and the error SHALL name the command that adds it, to run only once the user has approved.

Amends: R-OUT-022.

Carries: new (maintainer direction, OQ-05).
