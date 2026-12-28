# Tool-Maintained File Repair

## Overview

This specification defines how a tool repairs a file it maintains after an agent edited that file by hand, the one shared helper that does it, and the few per-file tables that configure it.
The tools write these files themselves and tell agents never to edit them, yet agents do, and a stray indent, a capitalised enum value, or a timestamp in another form then fails every later command.
The requirements are in [Tool-Maintained File Repair Requirements](../requirements/agent-fleet-requirements.md#tool-maintained-file-repair-requirements).

Traces To: R-FLEET-094 through R-FLEET-096

Each rule below is a contract that the tests in `.ci_scripts/` check, once for the helper and once per file for its table.

## Files in Scope

A file is in scope when one tool is its only writer and its content is YAML read through [YAML Lite and Schema Lite](yaml-lite.md).
Each entry names the owning tool, the commands whose run repairs the file, and the kind of the file, which is the data the tool passes to the helper.

- The decision log, owned by `decision_log.py`: mutating commands except `init`.
  Its kind is `skills/decision-log/assets/decision-log-schema.yaml`, and its key order is that of the [Card Schema](decision-log.md#card-schema).
- The todos file, owned by `todos.py`: mutating commands except `init`.
  Its kind is `skills/task-management/assets/todos-schema.yaml`.
- The fleet-monitor policy, `policy.yaml`, owned by `fleet_monitor_policy.py`: `set`.
  Its kind is the policy schema, `skills/agent-fleet/references/policy-schema.yaml`.
- The hang watch list, owned by `fleet_monitor_policy.py watch`: `watch add` and `watch remove`.
  Its kind is a mapping of captain name to a list of unique agent names, and it has no schema.
- The event log, owned by `event_log.py`: `append`, `exception`, and `ack`.
  Its kind is `agent-fleet-event-log`, with the schema of [Agent Fleet Files](file-formats-agent-fleet.md#event-log).

The herdr pending queue is not in scope: each saved message is one NDJSON record, with its header, that only `herdr_send.py` writes and that an agent has no reason to open, and the tool already skips a record it cannot read.
The daemon's `state.yaml` and the operator's own configuration files, the fleet configuration and the backend registry, are not in scope either, because no tool run repairs a file its tool does not own.
Read commands never rewrite their input files, acquire writer locks, or create repair copies.
The fleet-monitor daemon and every other non-owning reader keep refusing a file that is invalid as it stands, as [R-FLEET-020](../requirements/agent-fleet-requirements.md#r-fleet-020-one-validating-writer-per-structured-file) already requires.

## Shared Helper

The helper is the package `skills/agent-fleet-lib/scripts/file_repair/`, standard library only, imported by each tool after its entry bootstrap, like the other shared packages.
It provides `load_repaired(path, kind, tool, stream, dry_run)`, which a tool calls in place of its own load, and which returns the repaired data and leaves the file as the tool's own writer then writes it.
`load_held` runs it for a caller that already holds the kind's lock, so that the lock is not taken twice, and `editing(path, kind, tool, stream, dry_run)` holds the lock while a command edits the file and yields the repaired data, so a mutating command locks and reads the file once.
`save_copy(path, tool, original)` makes the [repair copy](#repair-copy) for a tool that repairs a file outside `load_repaired`, such as the work log's root file.
It builds on `yaml_lite` for reading and writing and on `schema_lite` for validating, and it holds no logic that is specific to a tool.
A kind is data: a schema or a validation function, a canonical timestamp form, and the derivable fields the file lists below.

## Repair Procedure

The helper repairs in this order.

1. Read and parse the file without taking its lock.
   `yaml_lite` rejects a duplicate key with its line number, so the helper finds the earlier occurrence of that key in the same mapping, the nearest line above at the same indentation within the same parent block or list item, and treats the failure as drift only when both occurrences hold equal values.
   A single-line scalar compares by its text, and a block scalar or a nested value compares by the value each occurrence parses to on its own, so two bodies are never merged.
   The helper then drops the later occurrence with any lines indented under it and parses again.
   An identical line in a sibling mapping, such as another task or card, never counts as the earlier occurrence.
   Any other parse failure is an [ambiguity](#ambiguous-content) and ends the procedure with an error.
2. Normalise the parsed data in memory as [Repairable Drift](#repairable-drift) lists.
   When nothing changed, return the data and write nothing, make no copy, and print nothing.
3. Otherwise take the lock the owning tool already uses for writing the file, read and normalise again, and continue only with what that second read finds, so two runs never repair the same file twice.
4. Validate the normalised data with the kind's schema and the tool's own checks.
   A failure is an [ambiguity](#ambiguous-content), and nothing is written, even when other drift was repairable.
5. An explicit mutating command with `--dry-run` reports each repair as a note record of code `would_repair`, with `file` and `what`, and writes nothing.
   Dry-run loading instead validates and returns the first in-memory result before step 3, so it takes no writer lock and creates no file or repair copy.
6. Otherwise make the [repair copy](#repair-copy), then write the normalised data through the tool's existing writer, then report each repair as a note record of code `repaired`, with `file` and `what`.
   A copy that cannot be made is an error, and the file is left unchanged.

The command then runs on the repaired data.
A read-only command such as `list` or `show` never persists repairs.
An owning reader may use dry-run loading to normalise its returned view in memory; repeated reads see the same original drift until an explicit mutation writes it.
Policy reads use a normalized in-memory view, and policy path lookup resolves the existing old or new fleet folder without moving it.
An explicit fleet-folder move preserves each policy file's bytes, comments, key order, encoding, and line endings exactly.

## Repairable Drift

Drift is repairable only when exactly one meaning is plausible, and the helper repairs these and nothing else.

- Formatting: what the `yaml_lite` loader already repairs, which is a flow collection written inline and an empty collection written with spaces inside, and a leading byte order mark or CRLF line ends.
  Indentation and quoting that `yaml_lite` reads and writes back unchanged are not drift, except where a kind names a quoting: the event log's `detail` text is double-quoted, so a plain or single-quoted `detail` is re-quoted.
- Key order: the keys of a mapping that the kind's schema lists with `properties` move to the schema's order, and a key it does not list keeps its relative order after them.
  The hang watch list and the event log have no key order.
  Each tool that writes a kind with a schema writes its keys in this same order, so a file the current tools wrote is never reported as drift.
  Key-order drift is repaired on every load that finds it, and each is one `repaired` note whose `step` is `key_order` and whose `what` is `put the keys in the schema's order`.
  The [repair copy](#repair-copy) is taken by the write that follows the repair, so a load that does not write takes none.
- Case of an enumerated value: a string equal, ignoring case, to exactly one `enum` value or `const` of its schema becomes that value.
  A string that equals two is an ambiguity.
- Close match of an enumerated value: a string of at least five characters that is one edit away (Damerau distance 1, an adjacent swap counting as one) from exactly one `enum` value or `const` of its schema becomes that value, with a `repaired` note whose `step` is `close_match`, by the rules of [Close Match](cli-tolerance.md#close-match).
  A field that holds an id, an agent name, or a fleet name never takes it, and a string one edit away from two values is an ambiguity.
- Timestamp form: a timestamp that [`parse_timestamp`](cli-tolerance.md#timestamps) accepts and that is not in the [stored time form](file-formats.md#time-forms) becomes that form, the same instant in the local offset, with a `normalized` note.
  A value outside the accepted forms is an ambiguity.
- A renamed key: an old `kind` key that did not name a file format becomes the key that names its content, with a `repaired` note whose `step` is `key_synonym`, whose `from` is the old key and whose `to` is the new one:
  `tui` in an agent entry, a seat record, an identity record, and a notional seat, `type` in a work log entry or append, a budget record or alert, an evidence record, a backend load record, a mapping of an item, and a typed reference (a task `refs` entry, a work log `refs` entry, and a card's `blocks` entry), and `state` in an input box reading.
  The policy key `work.assignee_kinds` is read as `work.assignee_types` with the same note.
  The settings keys `ref_kinds`, `card_ref_kinds`, and `evidence_kinds` are read as `ref_types`, `card_ref_types`, and `evidence_types` with the same note, and the switches `--ref-kind` and `--remove-ref-kind` resolve to `--ref-type` and `--remove-ref-type` (see [CLI Tolerance](cli-tolerance.md)).
  The old `tuis` map was the `kinds` map, and a configuration file that holds `kinds` is read as `tuis` with the same note.
  The header `kind` of a file is never renamed, and a file whose header lacks `schema` and `kind` is an old-format file instead.
- Duplicate keys: a key given twice in a mapping with equal values becomes one key, at the first position.
- A derivable missing field, the `derived` step: a field that is absent and that another field of the same record gives is filled from it, with a `repaired` note whose `step` is `derived`.
  The decision log's `meta.last_ruling`, when it is absent or lower than the highest ruling number any card holds, becomes that number.
  A herdr saved message of state `sent` with no `ended_at` takes its `sent_at` as `ended_at`.
  The other kinds list none.
- A hang watch list entry given twice in one captain's list becomes one entry.

## Ambiguous Content

The helper never guesses and never drops content.
It fails with exit code `1` and writes nothing, in the same all-or-nothing way as a refused state change.
The error is an error record with the `file` and `line` as its `subject`, what is wrong as its `message`, and the remedy as its `remedies`.
The line is that of the offending key or item, found with `yaml_lite`'s own line numbers, or, when the kind's check fails without naming a key, the line its `locate` function finds in the text, else line 1, and the remedy names the one edit that makes the file valid, such as `keep one of the two values of status and delete the other`.
These are ambiguities:

- duplicate keys in one mapping whose values differ, reported at the later line with both line numbers.
- a key that the schema rejects, an unknown field.
- a reference to something that does not exist, such as a card that `blocks`, `parent`, or `follows` names, a captain that the policy does not list, or a recommendation that names no option.
  The todos file's dependency on a missing task is the one exception: the kind's check accepts it, and the tool drops it as [R-TODOS-081](../requirements/task-management-requirements.md#r-todos-081-dependencies-checked-on-load) requires.
- a file that does not parse, or a value that fails the kind's schema after normalisation.
- a string that equals two enumerated values once case is ignored.

The one exception to the all-or-nothing failure is a todos task whose `status_history` does not end on its `status`.
It is never repaired, since either one could be the wrong one, and the helper does not fail the file: it reports the note `field_conflict` naming the task, a change to that task is refused with the retryable error `field_conflict`, and every other task stays editable.
The remedy is to hand-edit the `status` back to the last history status or to add the missing entry ([Repair](task-management.md#repair)).

## Repair Copy

The helper copies the original bytes, unchanged, to `${TMPDIR:-/tmp}/agent-tool-repair/<tool>/<compact local time>-<file name>` before it writes anything.
`<tool>` is the tool's script name without `.py`, `<compact local time>` is `YYYYMMDDTHHMMSS` with the offset, such as `20261227T150405-0500`, and a name that already exists gets `-1`, `-2`, and so on after the file name.
The directories are created readable by the user only, and so is the copy.
The helper never writes a copy, a backup, or any other file beside the repaired file, because these files often live in a git repository.
The report names the copy:

a note record of code `saved_original`, with the copy path in `file` and the remedy, to move the copy to a permanent location because the temporary directory may be cleared, in `remedies`

## Reports

Each repair is one note record, in the style of [the golden rule](cli-tolerance.md#golden-rule), and the record names what changed and where: `code: repaired`, the `file`, and `what`, with `<what>` such as `moved key letter first in card B`, `read status Open as open in card C`, or `read created 2026-12-11 10:00 as 2026-12-11T10:00:00-05:00 in card D`.
The repairs of one run are reported before the copy line, and a run that repairs nothing prints nothing.

## Other Mechanisms

- The last good copy of [Board and State Writes](agent-fleet.md#board-and-state-writes) is a different concern and stays: it is the newest copy known to parse, kept so the daemon can fall back to it, and it is not an original that a repair replaced.
  It no longer sits beside the file as `<name>.good`; it lives in the user's state directory, so no tool writes a copy beside a file it maintains.
- The `yaml_repairs` report of [Flow Collection Repair](yaml-lite.md#flow-collection-repair) is subsumed: the helper reads it and reports each such repair as a note record, so the tool's own `repaired N inline list(s)` line is removed.
- The `.bak` copies of the hang watch list and the event log's rotation files are edit and rotation history of a deliberate command and are unchanged.

## Traceability

- [R-FLEET-094: Hand-Edited Tool Files Are Repaired](../requirements/agent-fleet-requirements.md#r-fleet-094-hand-edited-tool-files-are-repaired)
- [R-FLEET-095: A Copy Precedes Every Repair](../requirements/agent-fleet-requirements.md#r-fleet-095-a-copy-precedes-every-repair)
- [R-FLEET-096: Ambiguous File Content Is Never Guessed](../requirements/agent-fleet-requirements.md#r-fleet-096-ambiguous-file-content-is-never-guessed)
