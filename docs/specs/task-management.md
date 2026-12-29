# Task Management

## Overview

The `task-management` skill is `todos.py` over the package `todos_lib` (commands `init`, `list`, `show`, `add`, `update`, `done`, `start`, `remove`, `move`, `clean`, `meta`, `refs`, `config`), the schema `assets/todos-schema.yaml` generated from its model in `contracts/`, and an example file a unit test keeps valid.
The fleet uses it as its task board and owns the meaning of `tags`, `repos`, and `lands_together`; this tool only stores them.
Shared rules are in the [shared library](agent-fleet-lib.md).
Each section starts with `Traces To:`, which cites ids from the [requirements](../requirements/requirements.md).

## Command Flow

Traces To: R-TASK-001, R-TASK-002

1. `cli_tolerance.parse` rewrites and parses the arguments; a parser rejection is exit 2.
2. `check_arguments` reports what the parser cannot express, as usage errors (exit 2): `move` without exactly one of `--parent` and `--root`; `--blocked-reason` with a `--status` other than `blocked` (contradictory values in one call stay refused); a `--due` that is not a calendar date; a `--created` outside the accepted forms (a good one is stored in the stored time form with a note; an empty one clears the field); and the `--at` errors below.
3. The path is `--file`, else `$TODOS_FILE`, else `todos.yaml` in the current directory.
   A missing file is `file_not_found` (no command but `init` creates one).
4. Every command but `init` loads through the repair helper (a repair error is `repair_failed`, exit 1, and the command does not run), then validates and prunes (below); `list`, `show`, and `refs` take no lock and read the in-memory view, and every other command except `meta --show` runs under the file lock, including the existence check in `init` (a lock not taken in time is `lock_held`, exit 12).
5. `done` and `start` run `update` with only a status, `done` or `in_progress`; fleet starts also claim (below).
6. A handler changes the data in memory and calls `commit` once: `check_data` (the schema, then structure), and under `--dry-run` it prints the would-be result and stops; otherwise `write_data` orders keys by the schema, writes through `yaml_lite.dump_checked` (temporary file, parse back, last good copy kept in the user's state folder, rename), and sets `meta.updated` first.
   A write error is `write_failed` (exit 1); a failed check is `validation_failed` and says nothing was written.

Every failure is a `ToolError` reported once; exit 1 for anything not named here, 2 usage, 11 old format, 12 lock, 10 `field_conflict`.
Errors name the id as `subject`; an unknown id is `task_not_found` with the closest ids as `candidates`.

## File and Validation

Traces To: R-TASK-003, R-TASK-004

- Kind `agent-fleet-todo`: `schema`, `kind`, `meta` (`title?`, `created`, `updated`), `config` (settings below), `todos` (tasks, each possibly with `subtasks` at any depth).
  Keys are written in the schema's order; comments and layout survive.
- Loading: a non-mapping file, a missing `todos`, a non-list `todos` or `subtasks`, a non-mapping entry, and a duplicate id at any depth are `invalid_file` errors naming the file (the list as `todos` or `ID.subtasks`, and the offending entry) (parse and read errors are `parse_error` and `read_error`).
  A dependency that names no task, at any depth, is dropped with a `dropped` note per task (`file` the task, `from` the missing ids); a `tags: null` is deleted; a task with no id is valid (a dependency error names it `?`) and only `list`, `clean`, and a command that reads the whole file reach it; a task with no `status` becomes `pending` with a note and a task with no `priority` reads as `medium`; these are written only by a mutating command.
- Dependencies: `depends_on` ids must exist and not be the task itself (`Dependency 'ID' not found`, `Task 'ID' cannot depend on itself`); a loop is refused as `Dependency loop: A -> B -> A` before anything is written.
- A task keeps `id`, `title`, `description`, `priority` (`low`, `medium`, `high`, `critical`), `depends_on`, `files`, `acceptance_criteria`, `tags`, `repos`, `lands_together`, `refs`, `due` (a date), `created`, `historical`, `recorded_at`, `subtasks`, plus `gate_evidence` (a list appended by `fleet_meta.py evidence`: gate entries `child`, `commit`, `command`, `exit_status`, `at`, or request entries `child`, `commit`, `request`, `passed`, `at`), `status`.
  `status_history`, `blocked_reason`, `reason`, `superseded_by`, `duplicate_of`, `claim`, `assignee`; a task has no `completed` time (the last `done` history entry holds it).
- Times use the stored time form.
  A `repos` entry is a unique non-empty string; `--lands-together` sets `lands_together: true` when it is not already true, `--no-lands-together` deletes the key and changes nothing when it is absent, and an absent key means false.

## IDs and Structure

Traces To: R-TASK-005, R-TASK-006

- A generated id: lowercase the title, runs outside `a-z0-9` become `-`, strip edge hyphens, cut to 30, empty becomes `task`, and append `-1`, `-2`... until unique across the file.
  `add --id` skips generation and the retried-add match; an existing id is `task_exists`.
  `add` without `--id` returns a task at the same parent (or the root) whose trimmed title is equal and whose status is neither `done` nor `cancelled` (a retried add: `id`, `created: false`, a `dropped` note, nothing written); `--at` matches only a historical task with the same `created`.
- `update --new-id` runs first, refuses an empty value (`--new-id must not be empty`) and an existing id, treats the task's own id as a rename, and rewrites `depends_on` everywhere.
- `add --parent ID` appends to the parent's `subtasks` (a missing one is `parent_not_found`, reported after field errors).
- `move` checks in order: the task exists; `--root` on a top-level task is `unchanged`; `--parent` exists; the new parent is not the task or in its subtree (`move_into_subtree`, exit 1); already under that parent is `unchanged`; `--dry-run` prints `would_update`; then it moves the task under the new parent (or to the top level) at the end of the new list and deletes every emptied `subtasks`; the result's `parent` is the new parent's id and is absent at the top level.
- `remove` of a task with subtasks needs `--recursive` (else `has_subtasks`, remedy the same command with `--recursive`), then prunes the removed ids from every `depends_on` (a `depends_on` left empty is deleted) and reports `removed_subtasks` as the count; the parent's emptied `subtasks` list stays in place.
- `clean` walks bottom-up: a `done` task with remaining subtasks is kept with only those; a `done` task with none is removed; any other task is kept; it reports `removed` (`id`, `title`, in tree order, `id` absent for a task with none), `pruned_dependencies` (`task`, `removed`), and `remaining` (the top-level count), or `unchanged` when nothing was removed (exit 0, nothing written).
  It deletes a `subtasks` or `depends_on` list it leaves empty.
- `meta --show` prints `meta` (an empty record when there is no `meta` section) and ignores every other flag; `meta --title/--created` set or clear (an empty value clears; a `--created` is stored in the stored time form) and print `updated`, or `unchanged` with a note naming the three switches; `init [--title TEXT]` stores the title in `meta.title` and sets `meta.created` and `meta.updated` to the same time.
  Every write sets `meta.updated` to the current local-offset time and creates `meta` when it is missing.

## Updating Fields

Traces To: R-TASK-007, R-TASK-008, R-TASK-017

`add` builds `id`, `title`, `created` and applies the field flags through the same `apply_field_updates` as `update`, in order: rename; check added dependencies; title, status, priority, clearable text; assignee; lands-together; list fields; file entries; the graph check.
A `ValueError` is `invalid_value`, exit 1, discarding every change.
Each step returns its changes, which `update` reports (the ref step as `refs cleared`, `refs removed N item(s)`, and `refs added N item(s)`); an empty change is `unchanged`, exit 0.

- Text: `--description`, `--blocked-reason`, `--due`, `--created` set when non-empty and delete when empty; `--title` has no clear; `--due` is checked as a date; `--priority` wins over `--clear-priority`.
- Description joins (Q-DESC): `update --append-description TEXT` and `--prepend-description TEXT` (aliases `--description-append` and `--description-prepend`) join the new text to the existing description with a blank line, and set the description when there is none; either with `--description` is a usage error.
- List fields `depends_on`, `tags`, `repos`, `acceptance_criteria`: `add` takes `--depends-on`, `--tags`, `--repos`, `--acceptance-criteria` (`--tag` and `--repo` singular); `update` takes `--add-X`, `--remove-X`, `--clear-X`, applied clear, remove, add (an add skips items already present); an emptied list is deleted.
- Files: entries `{path, op, renamed_to?, reason?}` with `op` one of `create`, `read`, `update`, `delete`; `add --files PATH:OP` (split at the last colon; a value with no colon is refused and changes nothing).
  `update --add-file`, `--remove-file`, `--clear-files`, and `--file-op PATH=OP`, `--file-reason PATH=TEXT`, `--file-renamed-to PATH=NEW` (split at the first `=`; an empty `reason` or `renamed_to` deletes the field and an empty `OP` is an invalid operation; an emptied `files` list is deleted); order clear, remove, add, modify; a duplicate add or a modifier for an unlisted path is an error.
- Assignee: an identity record `{name, fleet, type, harness?, requires_human_review?}` (`fleet` required for every identity; `type` never an agent name or `harness`; `harness`, when set, is a name herdr accepts for `--harness`); the command line takes a bare name and resolves it.
  Flags: `--assignee-kind` (human or agent; the current assignee's when omitted, else an error; the same kind edits a copy of the current assignee and a different kind starts a new one; `requires_human_review` is valid for an agent assignee only), `--assignee-name` (human only; empty deletes), `--agent-type` (agent only, required for an agent), `--requires-human-review` and its `--no-` form, `--clear-assignee` (wins).
  A lane and an agent cannot share a name.

## Status

Traces To: R-TASK-009, R-TASK-010, R-TASK-011, R-TASK-018

Machine: `models.TASK`; `status` is required and matched ignoring case.

- `pending`: not started.
- `in_progress`: started, holding a claim in a fleet.
- `blocked`: needs `blocked_reason`.
  Waits: an operator or the captain changes its status.
- `in_review`: awaits review.
  Waits: the verdict moves it to `done` or back to `in_progress`.
- `done`: final.
- `cancelled`: final; needs `reason`.
- `superseded`: final; needs `superseded_by`.
- `duplicate`: final; needs `duplicate_of`.

Transitions on `status_set`: `pending` to `in_progress`, `blocked`, `done`, `cancelled`, `superseded`, `duplicate`; `in_progress` to `in_review`, `done`, `blocked`, `pending`, `cancelled`, `superseded`, `duplicate`; `blocked` to `pending`, `in_progress`, `cancelled`, `superseded`, `duplicate`; `in_review` to `done`, `in_progress`.
`done`, `cancelled`, `superseded`, `duplicate` to `pending` on `reopen` only, with `--reopen` and a history entry marked `reopen: true`; a reopen clears `reason`, `superseded_by`, `duplicate_of`.
`blocked` to `done` is refused; review is optional.
A disallowed change is `transition_not_allowed`, nothing written.
`--blocked-reason` alone sets `blocked`.

Field effects of a transition (Q-AUTOSTATE; each is applied in the same write and reported as a `normalized` note with `step: derived`, the task as `file`, and the field in `switch`):

- To `blocked`: sets `blocked_reason` from `--blocked-reason` (refused when absent); out of `blocked`: clears `blocked_reason`, so `update --status in_progress` on a blocked task needs no earlier call.
- Into `in_progress` in a fleet: sets `claim`; out of `in_progress` (to `in_review`, `done`, `pending`, `blocked`, or any final status): clears `claim`, which releases it.
- To `done`: releases the claim and appends the history entry that holds the completion time.
- To `cancelled`: sets `reason` from `--reason` (refused when absent); to `superseded`: needs `superseded_by`; to `duplicate`: needs `duplicate_of`.
- Reopen to `pending`: clears `reason`, `superseded_by`, and `duplicate_of`, and appends a history entry marked `reopen: true`.
- Any other change leaves the fields alone, and a request that sets contradictory values (a status that forbids the field it also sets) is refused with nothing written.

One validator, `models.check_task`, runs on load and before every write: `blocked_reason` exactly when `blocked`, `reason` exactly when `cancelled`, `superseded_by` or `duplicate_of` exactly when that status and naming an existing task, `claim` only while `in_progress`, a status equal to the last history entry; each status change applies the field effects listed above and refuses a change missing a required value.
Every status change, `add` included, appends one `status_history` entry `{status, at, actor (identity record), reopen?, historical?, recorded_at?}`; none is ever edited or removed.
`is_open(task)` is true for `pending`, `in_progress`, `blocked`, `in_review`; every task command and fleet tool uses it.
A task whose history does not end on its status is a field conflict (see the shared repair rule): reads show a `field_conflict` note naming it, and a command that would change it or its subtasks is refused `field_conflict` (exit 10, retryable) with the remedy to hand-edit `status` to the last history status or add the missing entry.

`--at TIMESTAMP` on `add`, `update`, `done`, `start` backfills only (the help says so).
`add --at` sets `created` and the first history entry's time, and writes `historical: true` and `recorded_at` (the current time) on the task and its first history entry; `add` has no `--created`, and `created` is the clock or `--at`.
`update`, `done`, and `start` with `--at` add a history entry with the time given and both fields; a time before the latest of `created` and the last history `at`, or an `--at` for the status the task already has, is an error.
A status change without `--at` appends a history entry at the current time with neither `historical` nor `recorded_at`.
`update --at` needs `--status` or `--blocked-reason` and conflicts with `--created`; a task with only one of `historical` and `recorded_at` fails the check.

## Claims

Traces To: R-TASK-012

Machine: `claims.CLAIM`; `claim` is `{by (identity record), at}`, present only while `in_progress`.
Fleet todos share one board (default `agents/_data/todos.yaml`).
Every peer sees lane-assigned tasks at kickoff; an individually assigned task is visible only to its agent; standalone task listing and human assignment keep their existing behavior.
A fleet `start` (and `update --status in_progress`), under the lock: loads the task; confirms the caller (from the shared resolver, [Derived Values](agent-fleet-lib.md#derived-values)) is the named agent or a peer of the lane; refuses an `in_progress` task claimed by another peer, naming the claimant and writing nothing; sets `in_progress` and `claim` in one write; allows the same claimant to start again (including after compaction), keeping `at`.

- `unclaimed` to `claimed` on `start`; `claimed` to `claimed` on `same_claimant_starts_again`; `claimed` to `unclaimed` on `status_leaves_in_progress` (every change out of `in_progress` clears it in the same write).
- Only the claimant itself or the claimant's captain moves a claimed task out of `in_progress` (any status, which releases the claim); a claimant with no captain, such as a fleet's top captain, releases its own claim; anyone else is refused, naming who may release it, and nothing is written.
- The captain releases a dead peer's claim by setting the task `pending`; peers never take claims by pane state.
- Outside a fleet, `start` records no claim and adds the note `claim_skipped_no_fleet`.
Dry runs perform the same checks without writing.

## Refs

Traces To: R-TASK-013, R-TASK-014

- A ref is `{type, tracker?, id, url?}` (name form: a lowercase letter then up to 31 lowercase letters, digits, hyphens, underscores; `id` and `url` non-empty); the schema checks form only.
  `add --ref` and `update --add-ref`, `--remove-ref`, `--clear-refs` (plural spellings are aliases) take `TYPE:ID`, `TYPE@TRACKER:ID`, or a mapping (command input, or JSON text starting `{`; only a mapping carries `url`; a key other than `type`, `tracker`, `id`, `url` is refused).
  The short forms split at the first colon, then the part before it at the first `@`, so the id is the remainder.
  Anything else is a usage error.
  Order: clear, remove (a ref that matches nothing is `No ref 'REF' on task 'ID'`, or says it is inherited from the parent), add (equal type, tracker, and id are skipped); an emptied list is deleted.
- Types: the built-in list of the shared library plus `ref_types` of the user's settings and the board; the type of every `list --ref` and `refs` query is resolved the same way; unknown is `unknown_ref_type` with the known types as candidates and remedies `todos.py config --ref-type TYPE`, `todos.py config --user --ref-type TYPE`, or `other`.
- Trackers `{type: github|gitlab|jira|other, url?}`: built in are `github` (`https://github.com/{repo}/issues/{number}`), `gitlab` (`https://gitlab.com/{repo}/-/issues/{number}`), `jira` (no URL); resolved with `correct_choice`; unknown is `unknown_tracker` (remedy `todos.py config --tracker NAME --type TYPE`).
  A ref without a tracker infers one among the trackers the board and user settings define (built-ins are not candidates): `OWNER/REPO#N` (one or more slash-separated names, `#`, a number) takes `github` or `gitlab` types, `KEY-N` (an uppercase letter, more uppercase letters or digits, a hyphen, digits) takes `jira`; one candidate is stored with a `defaulted` note, none stores no tracker, two or more is an error naming them and the `TYPE@TRACKER:ID` form.
  A link is the ref's `url`, else the tracker template with `{id}`, `{repo}`, `{number}` replaced (an id of another form that leaves `{repo}` or `{number}` unreplaced, and a tracker with no template, give no link); links are computed when printed and never stored.
  A ref kind or tracker is repaired only by the deterministic steps; a close name is applied only under the shared close-match rule ([agent-fleet-lib](agent-fleet-lib.md)), else it appears only as a candidate (R-TASK-014).
  Only the commands that resolve a ref, query refs, print refs, or run `config` read the user's settings file.
- Settings layers, most specific first: the board's `config` (`ref_types`, `trackers`), the user's `${XDG_CONFIG_HOME:-~/.config}/agent-fleet/todos-config.yaml` (kind `agent-fleet-todo-settings`, its generated schema; a missing file is no settings, an unreadable or invalid one is ignored with a `source_ignored` note), then the built-ins; a tracker takes the first layer that names it.
- `config` prints the effective settings (`board`, `user_file`, `ref_types` as `board`, `user`, `built_in`, `trackers` with `from`) with a `summary`, or changes the board (or the user file with `--user`) in order: `--remove-ref-type`, `--ref-type`, `--remove-tracker`, `--tracker NAME --type TYPE [--url TEMPLATE]` (`--type` or `--url` without `--tracker`, or `--tracker` without `--type`, is a usage error).
  Names fold to lowercase and must fit the ref name form, else `Invalid name 'NAME'`; `--remove-ref-type` of a type, or `--remove-tracker` of a tracker, the target does not hold is an error that changes nothing, and a built-in type cannot be removed; `--ref-type` does not append a type already held.
  The board `config` holds only `ref_types` (unique names) and `trackers`, and any other key is refused; `--user` writes the user file under the lock after the result passes the schema, creating its folder; empty sections are deleted.
  An unreadable user file refuses a change; the result is `updated` or `unchanged`.
- Inheritance: a task's effective refs are its own then each ancestor's (nearest first), skipping equal ones, each inherited ref carrying the ancestor's id (`?` when the ancestor has none); nothing inherited is written.
- `show` prints `refs` (`ref` as `TYPE[@TRACKER]:ID`, `link`, `from` for inherited); subtasks show their own only.
- `list --ref SPEC` (repeatable; `TYPE`, `TYPE:ID`, `TYPE:PREFIX*` (only a trailing `*` is a wildcard), optional `@TRACKER`; all must match, or `--any`; `--any` without `--ref` changes nothing) filters on effective refs.
- `refs` reads unlocked over every task at any depth: without a spec it lists each distinct ref (`ref`, `open` = pending, in progress, or blocked, `done`) sorted by the short form and capped with the board path as the pointer, with a `summary` of the refs in use; with a spec it prints `ref`, `link`, `tasks`, `done`, `open`, and `items` (`id`, `status`, `title`, `from`) in tree order, with a `summary` of the spec, the task count, and the done count, no match giving zeros and an empty list.

## Listing

Traces To: R-TASK-015, R-TASK-019

`list [KIND]` (kind `all` by default, `unassigned` for tasks with no assignee, or the assignee kind) walks the tree; in scope are tasks whose status equals `--status` or, with none, `pending`, `in_progress`, `blocked`, `in_review`; subtasks are visited when a status filter is given or the parent is in scope.
Filters: `--priority`, `--tag`, `--repo`, `--ref`/`--any`, `--search` (shared matcher over title, description, and effective ref ids joined by line breaks; the list heading shows `search=` and the patterns joined by ` | `), and `--ready`: status `pending` and every `depends_on` id names a `done` task (a `cancelled` or `superseded` dependency leaves it not ready); the fleet's dispatch and no-idle checks use `list --ready` and never read dependency lists.
Order: priority critical to low (unknown counts as medium), then `created` oldest first (a missing or unreadable time last), then id; a time with no offset reads as UTC.
A match prints flat, with no nesting.
Output: `filters` (every filter given), `tasks` (`priority`, `status`, `id`, `title`, `assignee` (absent when none), `depends_on`, `blocked_reason`), `summary`; capped by the shared rules.
`show ID` prints the task first-line then each set field indented (`Description`, `BLOCKED`, `Depends on`, `Acceptance criteria`, `Tags`, `Repos`, `Refs`, `Lands together`, `Due`, `Requires human review`, `Created`, `Historical`, `Completed`, `Status history`, `Files`), subtasks after a blank line one level deeper at every depth; a status-history line is the status, the time, and, when backdated, the historical mark and the recorded time.
A task with no title, or non-string-list `tags` or `repos`, fails the schema (`validation_failed`).

## Dry Run and Output

Traces To: R-TASK-016

`--dry-run` exists on `add`, `update`, `done`, `start`, `remove`, `move`, `clean`.
It loads the repaired data, runs every real check and `check_data`, changes memory only, and prints the result with `would_create`, `would_update`, or `would_remove` and the `changes`; it fails as the real command does and reports repairs as `would_repair`; the lock is still taken; a retried `add` prints the match with `created: false`; a `clean` dry run reports the same record with `dry_run: true` and writes nothing.
Results: `init` (with an optional `--title`, stored as `meta.title`) creates the header, `meta` with `created` and `updated` set to the same time, and an empty `todos` (an existing path is `already_exists`, checked under the lock).
Results: `add` prints `id` and `created`; `update`, `done`, `start` list `changes` with old and new values (the added history entry included); `remove` and `move` report `removed_subtasks` and `parent`; no-op commands (a no-op `move`, an `update` with no change, a `clean` with nothing, a `meta` with no action, a retried `add`, an empty `list`) exit 0.
A `list` that matches no task prints a message naming the filters.
Synonyms (beyond the shared list): `--reason TEXT` sets the reason field the target status needs (Q-ONECALL): `blocked_reason` for `blocked`, `reason` for `cancelled`, and is refused for any other target; for `config`, `--ref-kind` and `--remove-ref-kind` are `--ref-type` and `--remove-ref-type`; singular list aliases such as `--add-tag` stay argparse aliases.
Free-text switches: the title, `--title`, `--description`, `--blocked-reason`, `--reason`.
