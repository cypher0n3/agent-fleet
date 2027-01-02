# Shared Library

## Overview

This is the one home of every rule that more than one skill shares: packaging, the file envelope, output, tolerant input, repair, YAML, locks, and state machines.
Other specifications cite it and never restate it.
The skills are `agent-fleet`, `herdr`, `decision-log`, `work-log`, `task-management`, and the shared skill `agent-fleet-lib`.
Migration of old files and folders is the business of the separate `agent-fleet-migrate` skill, and skills sync is the business of dotagents; this repository holds neither (Q-MOVE, Q-SYNC).
Each section starts with `Traces To:`, which cites requirement ids from the [requirements](../requirements/requirements.md).

## Repository and Loading

Traces To: R-LIB-001, R-LIB-002, R-LIB-003, R-LIB-004, R-LIB-068

- The repository holds six skill folders at its top level, each with a `SKILL.md`, `scripts/`, `references/`, and `assets/`, plus `plugins/`, `docs/`, and `tests/`; the pi plugin under `plugins/` is specified in [Pi Plugin](pi-plugin.md).
- `tests/` is a git submodule holding the whole test suite in its own repository: `just ci` requires it and refuses to run without it, CI checks it out, and a plain clone, a pull, or the host skills collection's install neither fetches nor installs it.
  Skill, script, command, and switch names are fixed, because instructions and service units call them.
  There is no compiled part and no build step.
- This repository owns the skill text of every skill it holds (Q-DELTA-FORM); the text started from dotagents' main and differs from it wherever the rebuilt tools behave differently, such as the one fleet-monitor service, and dotagents keeps describing its own tools.
- One git source entry in the host skills collection installs all six skills side by side.
  The repository holds no installer and no host-specific configuration.
- Installing all skills together is the supported setup; a split install works through the two-root lookup below (Q-LOAD, Q-LOAD-2).
- Every tool is a Python 3.11 or newer script on Linux and macOS, standard library only; no Windows branch exists.
  Tests run offline and without a herdr server, using a fake herdr command line.

The entry bootstrap is the first block of every tool, generated from `assets/entry_bootstrap.py` between marker comments by `scripts/sync_bootstrap.py`.
It does these steps in order.

1. Derive the skills root from the tool's own path without resolving symbolic links, and look for `agent-fleet-lib/SKILL.md` there.
2. If absent, derive the skills root from the path with links resolved and look again.
3. If found, put `agent-fleet-lib/scripts` first on the module path.
4. If still absent, print a YAML error the bootstrap writes itself and exit 13: `code: lib_missing`, a `message` that names `agent-fleet-lib` and says to install the agent-fleet skills with dotagents, `subject`, `retryable: false`; the record has no terminal `Error:` line.

`skill_loader.require_skill(name)` applies the same two-root lookup to a sibling skill, puts its `scripts` on the module path, and returns it.
The loader reports a missing sibling as the error `skill_missing` with exit 13, `subject` the skill, `remedy` to install the whole suite from the repository's git address, and `candidates` the roots searched.
The gate regenerates the bootstrap blocks and fails when one differs.
The duplicate-code check skips only the marked block, through the plugin `tools/pylint_skip_bootstrap.py` named in `.pylintrc` (OQ-LINT-2); no inline suppression exists anywhere (OQ-LINT).

## The Gate

Traces To: R-LIB-005, R-LIB-006, R-LIB-070, R-LIB-071

`just ci` is the one gate, and hosted checks run the same recipe.
It stops at the first failure of these checks, in order.

1. flake8, pylint, and a scan that fails on any suppression comment.
2. Markdown lint of every document and link validation.
3. The bootstrap block check.
4. The private-detail scan over every tracked file.
   Committed patterns catch a home path with a user name (`/home/<name>/`, `/Users/<name>/`; `me`, `user`, and `example` are placeholders).
   Private repository, agent, host, and fleet names are never committed.
   Locally they come from `${XDG_CONFIG_HOME:-~/.config}/agent-fleet/private-patterns.txt` (one regex per line); when the file is missing the gate prints `skipped: no pattern file` and goes on.
   Hosted checks read the same patterns from an Actions secret and run the full scan.
   A pattern is never printed (OQ-08).
5. The published-table test: each state machine, the exit table, and each closed list in this documentation equal the code's table.
6. The contract checks: each schema matches its model, stays in the schema subset, and accepts its example; and CrossHair finds no input that breaks a function contract in a Python module under a skill's `scripts` folder that the change touches.
   The touched modules are those that differ from the merge base with the target branch: the pull request's base in hosted checks, otherwise the branch's upstream or `origin/main`, counting uncommitted and untracked files.
   When none differ, the check says so and passes.
   When no merge base can be found, or the merge base is the checked-out commit and nothing differs in the working tree (a push to the target branch itself), it checks the whole library.
   A failing git command or selector fails the check.
   `check-crosshair-all` checks the whole library, and a scheduled nightly workflow (`crosshair-nightly.yml`) runs it without blocking any pull request.
   A public function of the library or a tool states its preconditions and postconditions as PEP 316 docstring contracts or leading `assert` statements, so the shipped code needs no extra package (Q-PROGRAM-CONTRACTS).
7. The traceability check: every requirement id appears in a `Traces To:` line and is cited by a test.
8. Unit and acceptance tests on Python 3.11 and the latest release, line and branch coverage over all skill code, failing below 100 percent.

The licence is MIT for code and tooling and CC BY 4.0 for skill and documentation content (R-LIB-006).

## File Envelope

Traces To: R-LIB-010, R-LIB-011, R-LIB-012, R-LIB-013, R-LIB-014, R-LIB-015

Every tool-maintained file starts with `schema` (integer, `1`) then `kind` (a file type from the closed list below).
A front-matter file holds them first in its front matter; an NDJSON file holds them in every record.
`kind` names only a file format, in every file (OQ-11), with one outside exception: herdr's own `kind`, the name herdr gives an agent program (`--kind` of `herdr agent start` and of `herdr_send.py`), which the `agent-fleet` skill maps from a harness through the harness definition's `herdr_kind` ([Harness Definitions](fleet-config.md#harness-definitions)); `harness` appears only in `agent-fleet` text.
Every other category field, switch, code, and word in prose is `type` (a card type, an alert type, a message type, an assignee type, a session type); a field that holds a harness is `harness` (Q-KIND-TYPE).
A format change bumps `schema`, and a tool reads exactly the versions it implements.
Each format is defined once, as a Pydantic model in `contracts/` used only at development time (Q-CONTRACT-TOOL, R-LIB-070).
`just gen-schemas` generates from the models one schema per file kind, `assets/<name>-schema.yaml` of the owning skill, inside the schema subset below, and the index `assets/schemas.yaml` (kind, version, path); no schema is written by hand, and the gate fails when a committed schema differs from its model.
The shipped tools and `agent-fleet-migrate` read the generated schemas with the standard library, and `file_kinds.schema_file(kind)` returns a path.
Each load and each write is checked against the schema; a failing write changes nothing and returns `validation_failed` with the schema path.
An update rewrites only the fields it sets: comments, line ends, and the order of the other fields stay, and a message also keeps its marker lines, a byte order mark, and its body.
A YAML file loses a byte order mark on update, because the YAML reader repairs it ([Tool-Maintained File Repair](#tool-maintained-file-repair)).
A message held as bare YAML, with no `---` markers, is written back as front matter with an empty body, its markers ending lines as the YAML does.
A YAML kind is written with its tool and a message with none, and a call that mixes them is refused before any write.

The file kinds, all prefixed `agent-fleet-`: `config`, `policy`, `monitor-state`, `message` (every inbox file), `backend-registry`, `budget-watch`, `budget-records`, `seats`, `pace`, `fleets`, `harnesses`, `fleet-rename`, `todo`, `todo-settings`, `decision-log`, `work-log-root`, `work-log-day`, `saved-message`.
An inbox file is a wake when its `from` is `fleet-monitor@<fleet>`; every other inbox file is a plain message (OQ-11).

Closed lists live in `assets/closed-lists.yaml`, one key per list, or in the owning machine's module.
A value is lowercase snake_case; a tool refuses a value outside its list and never extends a list at run time.
The lists are the file kinds, event names, skip codes, remedy codes, note codes, error codes, reset outcomes, meter error codes (`command_failed`, `command_timeout`, `invalid_output`), reference types, send outcomes and reasons, dead reasons, reserved sender names, address types, and agent types.

Times.
Instants compare as instants, so one file may hold times with different offsets.
Every stored instant is ISO 8601 with the host's local offset (the work log uses its root's zone offset, Q-WLTZ) and whole seconds, such as `2026-12-27T15:04:05-05:00`; never `Z`, never a fraction.
`time_forms.now()` makes it and `time_forms.parse()` reads input forms.
A file holds an instant once; a required time is never null, and no record is exempt because it was migrated (OQ-16: a migrated record has every required field, with no gaps or placeholders).
A tool reads a time only from a timestamp field, never from an id, file name, or backup name.
An id or file name may hold one compact local time, `YYYYMMDDTHHMMSS` plus `+HHMM` or `-HHMM`; a same-second clash appends `-2`, `-3`.
A task `due` is a date.

Addresses and identities.
`name@fleet` is plain attribution (who sent or wrote); an identity record `{name, fleet, type, harness?}` is assignment or acting (OQ-12).
Strings: message `from`, event `actor`, a card's `requester`, `owner`, `answer.by`, and `recorded_by.agent`, a work log `agent` and `by`, a saved message `from`, a budget alert `recipient`.
Records: a task `assignee` and each `status_history.actor` (the last entry's actor is the claim), each card `history.actor`, and `interim.applied_by`.
The operator is `operator@<fleet>`, the monitor `fleet-monitor@<fleet>`, a lane `<lane>@<fleet>`; a pane is never part of an address and has its own `pane` field.
`identity.resolve()` resolves a bare name to `name@fleet`, and an unresolvable fleet is a usage error.
Reserved sender names (`operator*`, `fleet-monitor`) are a closed list, matched ignoring case; input is case-insensitive and stored addresses are lowercase.
Agent types are the built-ins `captain`, `admiral`, `watcher`, `human`, `lane` (no definition files; OQ-TYPES) plus the file stems of the `*.md` agent definitions in the dotagents `agent_sources` folder (default beside the skills root, override `agent_types.source`; Q-TYPESRC).
A definition counts when its front matter `name` equals its stem; `README.md` and a mismatch are skipped with a `source_ignored` note.
An unknown type is refused, and a name or `harness` is never stored as a type.

Field lists.
A specification states a format as a field list: `key` (type, required or optional, allowed values, unit, default).
The types are `string`, `integer`, `number`, `boolean`, `instant`, `date` (a local `YYYY-MM-DD`), `list of X`, `map of X to Y`, and a named record; a `name` is a string that matches `[a-z][a-z0-9_-]{0,31}` and is compared ignoring case, a `clock` is a local 24-hour `HH:MM`, and a `path` is an absolute path string unless the field says otherwise.
A field is required unless the list marks it optional or gives it a default; a default applies when a reader finds the field absent, and a tool never writes a default back.
A field that holds no value is absent from the file and is never stored as `null`; absent means unset.
A record is closed, so a key its list does not name is refused, and `schema` and `kind` come first in every file.

Counters.
Ids are a prefix letter, a hyphen, and a lowercase hex counter in digit pairs, starting at `01` and widening a pair at a time (after `ff` comes `0100`), each counter's values never reused (Q-ID-PREFIXES).
The prefixes are `T-` for a generated task id (`T-0f`), `D-` for a decision-log card (`D-0f`), `U-` for a decision-log ruling (`U-07`), `W-` for a work-log entry (`W-03`, restarting at `W-01` each day), and `M-` for a saved message (`M-0a`); requirement ids keep their own form, `R-<AREA>-<NNN>`.
An id counter field holds the bare hex digits, stored quoted, and the highest counter assigned, `00` before its first id, and is never reduced: `meta.last_id` (task board), `meta.last_card` and `meta.last_ruling` (decision log), and `meta.last_entry` (work log day); the model marks it, and the schema carries the mark as the annotation `x-id-counter` ([Schema subset](#yaml-lite-and-schema-lite)).
A citation joins its scope and an id with a colon: `<log-id>:D-0f` and `<log-id>:U-07` for the decision log, `<date>:W-03` (or `<date>@<code>:W-03`) for the work log; a tool splits a citation at its last colon.
A field derivable from others is not stored; `meta.updated` is rewritten on each write.

Agent-only short records are NDJSON (the saved message only); a file a person may read is YAML or Markdown with YAML front matter.
No command prints JSON unless asked with `--json`, except `herdr_send.py`, which follows herdr and prints JSON by default ([Herdr Safe-Send](herdr.md#send-outcomes), Q-HERDR-DRIFT).

Typed references `{type, id, tracker?, url?}` are used by the task file, the work log (`refs`), and the decision log (`blocks`, with its own list `card_ref_types`).
Built-in types: `initiative`, `epic`, `feature`, `story`, `task`, `subtask`, `bug`, `spike`, `issue`, `pr`, `milestone`, `release`, `sprint`, `requirement`, `spec`, `project`, `component`, `module`, `area`, `system`, `document`, `section`, `book`, `part`, `chapter`, `scene`, `character`, `plot-thread`, `location`, `level`, `quest`, `mechanic`, `asset`, `encounter`, `build`, `other`.
The settings key `ref_types` adds types; an unknown type is `unknown_ref_type` (task management).

## Output

Traces To: R-LIB-020, R-LIB-021, R-LIB-022, R-LIB-023

A command prints exactly one YAML document on standard output, with no text outside it (`herdr_send.py` prints one JSON line and takes `--yaml` for YAML instead); `--json` (synonyms `--format json`, `--output json`, on every tool) prints the same document as JSON, with the same keys and codes, and `--text` is an optional human view; both are generated from the same data.
Keys, each present only when it applies:

- `result`: for a command that changes something: `outcome` (`created`, `updated`, `removed`, `unchanged`, `refused`, `would_create`, `would_update`, `would_remove`, `would_repair`), `type`, `id`, `path`, `changes` (`field`, `old`, `new`).
  A multi-item removal reports `removed: [{id, title}]`, `pruned_dependencies`, `remaining`.
- `items`: one shape only.
- `truncated: {shown, total, rerun}`: what a capped list left out, with `rerun` an argument list.
- `summary`: counts as separate values plus one `text` line.
  A listing's text is `N <things> listed` or `no <things> match` (tasks, cards, entries, backends, items, records); `agent check` gives the number of rows that need a fix; `hidden` is added when fine rows are not listed.
- `notes`, `warnings` (`code`, `subject`, `message`: a condition that does not fail the command), `error`, and keys the command's own contract names.

A field always has one type; a status that explains a missing value is its own field (`behind: {status: unknown}` with no `commits` key); multi-part values are separate fields (`window: {start, resets}`).
Free text stays free text only in message bodies, card questions and answers, quoted operator evidence, work log and task titles and bodies, and instruction text.
A reason a thing was refused or skipped is a closed code, and the remedy is a separate field.
A record that tells the reader to run something gives `command` as an argument list and any id as its own field.

Error record: `code` (closed list in `assets/error-codes.yaml`, with default message and exit code; its members include `session_pending`, `needs_trust`, `agent_not_ready`, `exit_not_confirmed`, and `no_input_frame`), `message` (one sentence), `subject`, `candidates`, `remedies` (`label`, `command`), and `retryable`.
When standard error is a terminal, a failed command also prints `Error: <message>; exit <code> (<reason>)` there; otherwise nothing is written to standard error.
A tool writes no banner, colour, or progress.

Notes record every value the tool defaulted, normalized, folded, repaired, or created: `code`, `switch` or `file`, `from`, `to`, and for repairs `step`.
Note codes: `defaulted`, `normalized`, `folded_breaks`, `repaired`, `would_repair`, `saved_original`, `created`, `would_create`, `dropped`, `ignored`, `skipped_locked`, `no_captains`, `claim_skipped_no_fleet`, `split_message`, `clean_fallback`, `unknown_key_stripped`, `source_ignored` (an invalid setting fell back to its default), `output_not_saved` (long output could not be saved and was printed whole), `field_conflict`, `returned_existing`, `zone_differs`, `workspace_not_found`.
`workspace_not_found` marks a listed herdr workspace label that no workspace carries.
`zone_differs` marks a write from a host whose time zone differs from the work log's.
Notes ride in the document; nothing goes to standard error.

Service logs: each line is one YAML flow mapping on one line with `component`, `event` (closed list of the tool), named fields, and optional `message`.
No tool reads a value back from a log or finds a value by matching the wording of a message, file name, or id; a test guard fails when a reader applies a pattern match to message text.

Long output.
`emit(document, out, tool, env)` writes the document, or when it is over 200 lines saves it to `<tool>-<random>.txt` in `agent-tool-output-<uid>` under `$TMPDIR` (else the system temporary folder), mode 0700 (a folder the user owns with looser permissions is reset; a symlink, non-folder, or foreign-owned folder is refused, never followed, and the whole document is printed with an `output_not_saved` note), and prints `output: {saved_to, lines}` and `summary`.
Each save deletes saved files older than 30 days; `AGENT_TOOL_OUTPUT_DAYS` (integer at least 1) replaces the 30, and any other value gives a `source_ignored` note.
A listing helper set provides `--all` (alias `--full`), `cap(items, show_all)` (the first 20 items in their original order, reporting `left_out`, a `remedies` record to rerun with `--all`, and an optional pointer in `source`), `triage` (problems first in their original order, fine items counted in first-appearance order whether or not `--all` is set, shown only with `--all`, never capped), and `summary(text, counts, hidden)` (`hidden` only when above zero).
The adopting commands are these.

- kickoff (caps todo `items` and inbox `unread` with their paths as pointers).
- setup check (`missing` and `wrong` are problems; `fine` counts follow `items`).
- `agent check` (`unlisted`, `wrong_harness`, and `wrong_home` are problems; `fine` counts follow `differences`).
- every `list` (task listing caps whole task blocks with the board path as pointer; decision listing caps cards with the log path as pointer; work-log listing caps after `--limit` with no pointer; agent-mail listing wraps capped entries in `items` with the inbox path, and `--all` includes `read/`; budget listing wraps them in `records` with the records file, and `--all` includes ended, expired, and superseded records).
- `refs`.
- fleet search.
- `pending list` (caps each pane's `waiting`, `dead`, and `sent` lists separately, summarizing counts first).
A cleanup of saved output deletes only matching regular files by modification time, and a listing or deletion failure gives a note without failing the command or losing the output.

## Exit Codes

Traces To: R-LIB-024

One table serves all tools, coded by reason in `assets/exit-codes.yaml` (`code`, `name`, `meaning`, `remedy`); the same rows are published here.
`help exit-codes [code|name]` prints the table or one row.
Finer detail stays in the error record's `code`.

- 0 `success`: done, or nothing to do.
- 1 `general_error`: no row of its own; includes `tool_failed` (an operating-system write failure or a failed delegated tool; not retryable by itself), and a check whose findings need attention.
- 2 `usage_error`: the command line is wrong, including `identity_invalid`; the error shows a corrected example.
- 10 `refused_retryable`: a corrected or later call can clear it (a busy input box, `field_conflict`, `template_unconfirmed`).
- 11 `old_format` (OQ-06, Q-EXIT: one small table coded by reason, shared by all tools): the remedy names `agent-fleet-migrate`.
- 12 `lock_held` or `lock_timeout`: another process holds the lock (refused at once, or still held after the wait), or a second single-instance tool was refused (Q-LOCK-TIMEOUT).
- 13 `missing_skill`: a required skill is absent; the error code is `lib_missing` for the shared library, found by the bootstrap, and `skill_missing` for a sibling skill, found by the loader (Q-EXIT13-NAME).
- 14 `target_not_ready`: a blocked or trust dialog, no room, a pane that cannot move into its home.
- 15 `budget_refused`.
- 16 `integrity_failure`: a file, state, or policy only the operator can clear (`file_invalid`, `registry_unreadable`, `config_fatal`); a service manager must not restart it.
- 17 `approval_required`: the change needs the user's explicit approval; the error code is `force_required` (BR-01).
- 130 `interrupted`, 143 `terminated`.

No other number is used: 3, 4, 20, 21, 30 to 35, 50 to 52, 78, 80, 81, and 124 are retired, and no tool exits with them.
A daemon's synthetic exit code 124 is never shown to a caller outside the suite.

Error classification (OQ-05): an error from bad input is retryable and names the input and the remedy; permanent errors are integrity failures and conditions only the operator can clear (`old_format`, `unsupported_file`, `file_invalid`, `registry_unreadable`, `config_fatal`, `force_required`).
A command that reads many files collects each refusal, reports what it read, and exits 11 when any file was old.
A check command whose findings need attention exits 1 with the findings in the document and no error record.

## One Call per Action

Traces To: R-LIB-066

One intended action is one call.
A tool resolves what it can and refuses only a real contradiction or an integrity risk.
What it resolves, each reported as a note: switch aliases and case, implied state changes, values the environment provides, defaults, and oversized input (a message over the inline limit is delivered in the same call, as an inbox file with a pointer or as ordered parts to the same target).
A refusal that a corrected call from the same caller always clears is a defect in the tool, except where the check protects stored data or authority.
The remaining refusals are listed in each tool's spec with the contradiction or risk they guard.

## Derived Values

Traces To: R-LIB-067

A tool takes no switch for a value the environment provides.
A timer, unit, or plain shell supplies the environment instead, such as `export HERDR_PANE_ID=...` or the fleet name; model-facing text never mentions these values.
Each value comes from the first source below that has it, and a fallback is a `defaulted` note.

- Caller pane: `HERDR_PANE_ID`; none means the caller is outside a pane (a service), shown as `@ext`.
- Caller name: every tool asks the one resolver `identity.caller`, which reads, strongest first, `AGENT_FLEET_AGENT`; the caller's herdr pane (its herdr agent name matched ignoring case to an `agents` key, else the entry whose known seat session is the pane's session); and last the agent home the working directory is in.
  When two sources name different agents the tool refuses, naming each source and agent, and writes nothing; a source that cannot answer (no pane, herdr unreachable, no home) is skipped with a note.
- Fleet: `FLEET_MONITOR_FLEET`, else the `fleet` key of the loaded configuration, else the lowercased herdr workspace `label` of the caller's pane.
- Work root: `AGENT_WORK_ROOT`, else found by walking up from the working directory.
- Configuration file: `AGENT_FLEET_CONFIG`, else the discovered file (the `--config` switch stays, since it names a file and not the caller).
- Caller session: the session id herdr reports for the caller's pane.
- Work log root: `WORK_LOG_ROOT`, else `paths.work_log` in the configuration, else the default under the work root.
A unit sets `FLEET_MONITOR_FLEET` and `AGENT_FLEET_AGENT` in its environment; a systemd template unit uses its instance name for the fleet.
When no source gives a value, the tool exits 2 with an error whose `subject` names the environment variable to set.
A switch stays only where it names a different target the environment cannot know, such as the agent being launched, another agent's inbox, or a filter on other senders.

## Tolerant Input

Traces To: R-LIB-030, R-LIB-031, R-LIB-032, R-LIB-033, R-LIB-034, R-LIB-036

The golden rule: when intent is clear, fix the input and report each fix as a note; refuse only real ambiguity, and then with an error that names the candidates and a corrected example (OQ-05).
Repair is deterministic and each step resolves to exactly one target.
The steps (OQ-05a; a canonical key wins over a synonym), each a note `step`: `case_fold`, `separator_fold` (underscore equals hyphen), `alias` (the versioned alias dictionary `assets/aliases.yaml`), `strip_wrapper`, `key_synonym` (canonical key wins), `default` (a default the specification declares; a task with no status becomes `pending`), `derived`, `key_order`, `strip_null`, `strip_unknown`, `close_match`.
The shared text search adds the pattern repairs `escape_open_paren`, `escape_close_paren`, `escape_open_bracket`, `escape_backslash`, and `escape_quantifier` ([fleet search](agent-fleet.md)).
Forbidden: fuzzy matching other than `close_match`, invented values, guessed defaults for required fields, meaning-changing coercion, and splitting an ambiguous call.
A refusal is retryable and carries `reason`, `steps_tried`, and `candidates`.

Close match (Q-DYM, Q-DYM-2).
Candidates are `difflib.get_close_matches(value, choices, n=5)` (for an unknown switch, over the command's declared switches); a closed list of 12 or fewer entries lists whole.
Case is folded first.
A value is applied only when it is at least 5 characters and exactly one candidate is one edit away (insert, delete, substitute, or adjacent swap), on any command, as a `repaired` note with `step: close_match`.
Two candidates one edit away refuse.
Destructive fields never take it: ids, delete and remove targets, agent and fleet names, and `--force`.

Argument rewrite.
`TolerantParser` (an `argparse` subclass, `allow_abbrev=False`) rewrites the vector in order: (1) fold command names ignoring case and descend; (2) replace an alias or synonym switch (see Switch aliases below) by its canonical switch, leaving a canonical switch alone; (3) relocate a switch that exactly one level of the command path declares, with no value or one value, to that level's position (the start of the vector at root level, else right after that level's command token).
A switch declared at more than one level, taking a variable number of values, or declared with differing arity stays where it was given.
(4) when a switch moved and its occurrences differ, refuse naming both values (the corrected example keeps that switch once, at its level, as `<NAME>`), and when they are equal collapse them with a `dropped` note (collapse notes come before relocation notes).
Every changed token gets its own `normalized` note, and a relocated switch's note names its new position.
Scanning for the command path stops at a bare `--` and at the first non-command positional; `-` is a positional, and a negative number is never taken as a switch value during rewriting.
A prefix of a switch is never expanded.
Choice values and option letters fold ignoring case (`fold_choice`, `fold_letter`: a value of only ASCII letters is upper-cased and every other value is unchanged, so `b` becomes `B`); an id's prefix folds to uppercase and its hex digits to lowercase (`d-0F` becomes `D-0f`; in `<log-id>:D-0f` and `<log-id>:U-07` only the part after the last colon); two choices equal ignoring case are an error naming every candidate.
`correct_choice` resolves an open-ended value by exact, case, separator, alias, then `close_match`; two choices from one step raise a `ValueError` `ambiguous <what>` naming them.

Switch aliases (Q-ALIAS).
The shared parser accepts, for every switch of every tool, a word-order swap (`--description-append` for `--append-description`), a singular or plural form (`--add-tag` for `--add-tags`), and a name from the shared synonym list (such as `--desc`, `--msg`, `--rm`, `--del`); the list is one shared asset, `assets/aliases.yaml`, and holds tool-wide and per-command tables, and a command table wins over the tool-wide one.
Help and usage name only the canonical switch.
An alias that matches two switches is refused as ambiguous, with both as candidates, and anything else unmatched gets the did-you-mean candidates of the close-match rule.
Each accepted alias is a `normalized` note.
The shared list holds these tool-wide synonyms, each for its canonical switch:

- `--desc` for `--description`, `--desc-append` for `--append-description`, `--desc-prepend` for `--prepend-description`.
- `--add-dependency` and `--add-dep` for `--add-depends-on`, `--remove-dependency` and `--remove-dep` for `--remove-depends-on`.
- `--grep` and `--query` for `--search`.
- `--yes` for `--force`, the confirm switch of a destructive command.
- `--timestamp` for `--at`, the backdating switch; `--date` together with `--time` on a command that takes `--at` is read as one `--at` timestamp.
- `--wait-input-empty` and `--wait-until-input-empty` for `--wait`, the wait-for-empty-input switch of `herdr_send.py`.
- `--path` for `--file`, `--state` for `--status`, `--message` and `--msg` for `--text`, `--day` for `--date`.
- `--format json` and `--output json` for `--json`.
A per-command table holds only a synonym that means something else elsewhere, such as `--title` for `--subject` on `agent_mail.py send`, or `--fleet-config` for `--config` on `kickoff.py`; each tool's spec lists only its own.

An unknown switch on a command that changes anything is refused before anything else, however close the name: error `unknown_switch`, exit 2, retryable, `subject` the unknown token, with close names as candidates only (BR-02) and a corrected remedy when exactly one synonym or alias resolves it; stripping a mistyped `--dry-run` would run the change.
A command that changes nothing strips an unknown switch together with its value and emits exactly one `unknown_key_stripped` note before the read.

Usage errors go through the parser's `error` (including a missing derived default and a conflict) and print a record with `usage`, `message`, and a `remedies` command: the rewritten vector with each unrecognised switch removed, a rejected choice shown as `<a|b|c>`, a rejected value as `<NAME>`, each missing required switch appended as `--switch <NAME>`, shell-quoted for display.
Invalid values and missing required arguments keep the parser's wording.
In the corrected example an unrecognised switch's following value is dropped, `stray_switch` joins unrecognised positional words into one value at the first occurrence, a missing positional is `<NAME>` like a missing required switch, and a derivable switch counts as present unless its derivation produced no value; with no command path found the remedy is `<prog> <a|b|c>`, and an example holding placeholders is a template, not a runnable command.
Every argument error is exit 2.

Free text and times.
In a free-text switch each `\n` (not preceded by a backslash) becomes a line feed, before any other rule of the tool, with one `normalized` note per changed switch, except values read from a file or standard input; history stores the converted value.
Text that must stay on one line (event `detail`, raw-path `--text`) folds each run of line breaks together with the spaces and tabs beside it to ` / ` with a `folded_breaks` note, drops a run at either end, and refuses a value left empty or holding another non-printable character; `one_line()` makes text from herdr, panes, or boards one inert line by replacing every control character and every maximal run of line breaks, spaces, and tabs with one space and trimming both ends.
`parse_timestamp` strips surrounding whitespace and accepts `YYYY-MM-DD` then `T`, `t`, or a space, `HH:MM[:SS[.fraction]]` (one to nine fraction digits, dropped; a missing second is `00`), and an optional zone (`Z` or `z`, `+HH:MM`, `-HH:MM`, `+HHMM`, `+HH`), anything `datetime.fromisoformat` accepts with a time part, and reads a missing zone as UTC.
A value whose UTC conversion falls outside years 1 through 9999 is a usage error; a date alone or an impossible value is a usage error naming the accepted form.
It returns the host's local offset, written to the second; a non-canonical input gives a `defaulted` note.
`--at` (backdating; metavar `TIMESTAMP`; on task `add`, `update`, `done`, and `start`) takes a timestamp or a date (start of the UTC day) and must not be in the future; a backdated value gets no clock-skew allowance.
A derivable switch is declared not required and filled from the source its tool names, with a `defaulted` note, and never replaces a value the caller gave; with no source, the usage error follows.

Retried commands.
A repeat that is exactly the first command changes nothing and reports a `dropped` note naming the item, decided under the lock after option cleaning, only when the caller gave no id or key:
decision-log `add` with the same open card (type, question, options in order) returns `created: false`, the existing card id, and exit 0; task `add` with the same parent (the root when none) and trimmed title and a status that is not `done` or `cancelled` returns the existing `id` with `created: false`, and with `--at` matches only a task whose first history entry has that time.
Herdr `prompt` (not from `fleet-monitor`) with the same `from_name` and `text` waiting or delivered in the last 60 seconds and at least 20 characters after the header (`--again` skips the match) reports the existing `message_id`, waits for that message's delivery when it is waiting, and sends nothing, reports `sent`, and exits 0 when it was delivered (the delivered record stays until the one-hour delivered-record sweep).

## Command Input

Traces To: R-LIB-035

`run_with_input(run, argv)` gives every tool document input once.

- `--input FILE`, `--input -` (waits for the whole stream), a document path as the first positional (only for a tool with subcommands, or with no positionals, and only when it names an existing file), or a document piped on standard input; a document is YAML or JSON.
  Standard input holding one line that names an existing file reads that file; one line naming no file is still parsed as a document.
  For a message on standard input, that file is read only for the document test, and the line itself is the message when the file is not such a document.
  `--input` is a root switch of every tool, listed in its help and usage, removed before any bare `--`, and never a document key; a `--file`-style switch names the tool's own file and is never document input.
  A tool with no subcommands accepts a document holding its options alone.
- Standard input is read without `--input` only when the command line names no operation and no document, and input is a pipe or a redirected file, never a terminal; a switch and its value are not an operation, so `todos.py --file t.yaml` still reads a piped document.
  Piped input that is not a valid document is a usage error for every tool.
  The wait watches the stream with `select`, so data already waiting is read even with a wait of 0 and no reader stays blocked on it.
  With no data within the wait, or only whitespace before the stream ends, (default wait 2 seconds; `stdin_wait_seconds` in `${XDG_CONFIG_HOME:-~/.config}/agent-fleet/cli.yaml`; env `AGENT_FLEET_CLI_STDIN_WAIT_SECONDS`; a negative, non-numeric, or unparsable value, or a `cli.yaml` that does not parse, gives a `source_ignored` note with the source and the rejected value in `from`, and the next source is used) the tool goes on silently.
  A pipe that ends with nothing written is no input at once, without waiting for the wait to run out.
  Once data arrives within the wait, the stream is read to its end.
  Whether the command line names an operation is decided from the command line before standard input is touched.
- The document is a mapping of subcommand to options, nested for nested subcommands, or a list of one-key mappings for repeats; a subcommand given on the command line takes the options alone.
  An option key is a long name without dashes (underscore equals hyphen), any accepted spelling or synonym, or a positional's name (resolved through the operation's command and its parents, command synonyms before tool-wide ones, then positional metavar or destination names ignoring case).
  Subcommand keys match ignoring case, and two keys naming the same option, a synonym and its canonical name included, are a batch problem; a list repeats the option (or fills `nargs`); `true`/`false` set a flag or its `--no-` form (`false` on a flag with no `--no-` form leaves the switch out); `null`, a mapping, or a list holding a mapping is a wrong type except for `takes_mapping` options, which receive each mapping as JSON text.
  Command-line switches override document keys, which follow flag, then document, then environment, then configuration file, then default.
- Every operation is parsed by the tool's own parser before any runs; any problem fails the whole batch with exit 2, listing every problem by operation position, subcommand, key, and cause (error `subject` the position and command, none for a whole-document error; no notes recorded in the check pass).
  The named tools preflight their after-parse checks (kickoff is exempt, because its identity check needs configuration and the working directory), and a file-dependent check fails only its own operation.
  Operations run in order and the first failure skips the rest.
  A tool with after-parse checks sets `checks_after_parse=True` and calls `arguments_checked()`.
- The result is `operations: [{op: "<n> <command>", status: done|failed|skipped, reason?, exit_code?, output?}]`; exit 0 when all are done, else the failing operation's code.
  A failed operation's `reason` is its error record's `code`, or `<type>: <text>` with exit 1 for an unhandled built-in error family; `ToolError` is the base class of tool errors, the handled families run from `ArithmeticError` through `ValueError`, a reason that cannot be determined is `reason: unknown` with the exit code, and no catch-all handler exists; the batch helper captures both output streams and carries each operation's notes and error record into the result.
- A tool that takes a message on standard input declares its message switches (`herdr_send.py`: `--text`, `-`, `--file`; `fleet_notify.py note`: `--body`, `-`).
  A message switch or its synonym leaves standard input unread, and `-` reads it fully with no wait and no note.
  Without a message switch, a message-taking command reads piped input under the normal wait even when the command line names an operation, and it is a document only when it is a mapping whose keys are all known options and one names the message; anything else is the message itself with a `normalized` note naming standard input as the source.
  A terminal is read only by `-`.
- Not covered: undoing finished operations, and continuing after a failure.

## Tool-Maintained File Repair

Traces To: R-LIB-040, R-LIB-041

A tool that is the only writer of a YAML file repairs hand edits through `file_repair.load_repaired(path, kind, tool, stream, dry_run)`, `load_held`, `editing`, and `save_copy`.
Files in scope: the decision log, the task file, and the policy.
Each in-scope file names the commands whose run repairs it: the mutating commands of the decision log and `todos.py` except `init`, and the policy `set`.
`editing(path, kind, tool, stream, dry_run)` holds the lock while a command edits the file and yields the repaired data, so a mutating command locks and reads the file once.
`save_copy(path, tool, original)` makes the repair copy for a tool that repairs a file outside `load_repaired`, such as the work log's root file.
A kind is data the tool passes to the helper: a schema or validation function, a canonical timestamp form, and the derivable fields.
The monitor state, the fleet configuration, the backend registry, and the saved-message queue are not repaired; readers other than the owner refuse an invalid file.
The procedure:

1. Parse without the lock; a duplicate key whose two values are equal (a single-line value by its text, a block scalar or nested value by the value each occurrence parses to on its own, so two bodies are never merged; compared against the nearest earlier line at the same indent in the same parent, so an identical line in a sibling mapping never counts) drops the later occurrence with any lines indented under it and the file is parsed again; any other parse failure is ambiguous.
2. Normalize in memory; when nothing changed, write and print nothing.
3. Take the owner's lock, read and normalize again, and use only what the second read finds.
4. Validate with the schema and the tool's checks; a failure is ambiguous and nothing is written.
5. With `--dry-run`, report each repair as a `would_repair` note and write nothing, taking no lock.
6. Otherwise save the repair copy, write through the tool's writer, and report each repair as a `repaired` note (`file`, `what`), the repairs of one run before the copy line.
   A repair copy that cannot be made is an error (exit 1) and the file is left unchanged.

Read commands never write, lock, or copy; they may normalize their view in memory, so an owning reader sees the same original drift on repeated reads until an explicit mutation writes it.
Repairable drift, only where exactly one meaning is plausible:

- What `yaml_lite` repairs (flow collections, a BOM, CRLF).
- Key order moved to the schema's order (`step: key_order`, one `repaired` note per file on every load that finds it, including one that writes nothing, `what` `put the keys in the schema order`; a key the schema does not list keeps its relative order after the listed keys; each tool writes a schema'd kind's keys in the schema's order, so a file the current tools wrote is never drift), enum case, and `close_match` of an enum (never for ids and names).
- A timestamp moved to the stored form (a `normalized` note), and duplicate keys with equal values.
- Derivable fields (`step: derived`): the decision log `meta.last_card` below the highest card id and `meta.last_ruling` below the highest ruling id, the task board `meta.last_id` below the highest `T-` task id, and the work-log day `meta.last_entry` below the highest entry id; each is raised to that value.

Ambiguity never guesses and never drops content: it fails with exit 1 and an error whose `subject` is the file and line and whose remedy names the one edit that fixes it.
Ambiguous: differing duplicate values, an unknown key, a reference to a missing item (a task dependency on a missing task is dropped by the task tool), a parse or schema failure, a string equal to two enum values ignoring case, and a timestamp outside the accepted forms.
The error's line is the offending key's line from `yaml_lite`, else the line the kind's `locate` function finds, else line 1; differing duplicate keys are reported at the later line with both line numbers.
The one exception is a task whose `status_history` does not end on its `status`: the file is not failed; a `field_conflict` note names the task, changes to that task are refused retryable, and every other task stays editable; the remedy is to hand-edit `status` back to the last history status or add the missing entry.

The repair copy is the original bytes at `${TMPDIR:-/tmp}/agent-tool-repair/<tool>/<compact local time>-<file name>` (`<tool>` is the script name without `.py`, `<compact local time>` is `YYYYMMDDTHHMMSS` with the offset, and a clash adds `-1`, `-2`), private to the user, written before any change, and announced by a `saved_original` note whose remedy says to move it somewhere permanent.
No copy, backup, lock, or other file is ever written beside a maintained file.

Old-format refusal.
`file_check.read_header(path, expected_kind)` is the only code that decides a file is old.
It reads the first lines (or the first front matter block, or first NDJSON record) for `schema` and `kind`: either missing, or `schema` lower than supported, is old; `schema` higher, or a different `kind`, is `unsupported_file` (exit 1, permanent, with the supported `schema` and the file's `kind`); otherwise the file is parsed and schema-checked.
It never guesses from shape, key names, or file names; a file that fails to parse and has no valid header is old.
One exception (Q-COMPAT4, Q-ROLES): a fleet config whose `agents` map has entries and no `role` key in any of them is old despite its header.
An old file fails with `old_format`, exit 11, `subject` the path, and a remedy naming `agent-fleet-migrate`; the file is unchanged, never repaired, locked, or copied.
The monitor reports an old file as the degraded condition `old_format_file` and keeps running, exiting 11 only for its own policy or state file.
The repository holds no code that converts or reads an old format and has no second reader; it publishes the schemas (above), which have no exemption for migrated records, so a migrated file with a gap is damage, not an old format, and fails like any file (R-LIB-041).

## YAML Lite and Schema Lite

Traces To: R-LIB-050, R-LIB-051, R-LIB-052

`yaml_lite` is a round-trip YAML subset; `schema_lite` validates a JSON Schema subset.
Both are standard library only.
Anything outside the subset is rejected with the line, never read differently from YAML 1.2.

YAML subset.

- One block mapping or sequence at column zero; an empty or comment-only document loads `None`; a root `{}` or `[]` loads empty.
  UTF-8 (a file that is not UTF-8 text makes `load` raise `YamlLiteError`); a BOM is dropped; CRLF is read as LF, remembered in `yaml_newline`, and written back as CRLF (a file mixing CRLF and LF is written with CRLF throughout, any other with LF); `dump` translates nothing.
- Spaces only; keys plain or quoted, unique, never resolving to a non-string (spaces between a plain key and its colon are not part of the key and are kept on write, and a quoted key is followed directly by its colon); a key with no value is `null`; a sequence under a key may sit at the key's column or deeper; a sequence item is a scalar or a mapping starting on the `-` line; a sequence directly in a sequence is rejected; an optional `---` opens.
  A comment may follow the opening `---`; a `---` or `...` anywhere else, or with text after it, is rejected as a second document.
- Scalars follow the YAML 1.2 core schema (dates stay strings).
  A plain scalar may hold `:` not followed by a space; quoted scalars use the standard escapes; block scalars `|` and `>` take `-` or `+` chomping and no indentation indicator; a whitespace-only line in a block scalar holds at most the block indent, and one holding a tab, or any one before the first content line (the indentation is not yet known), is rejected; a whitespace-only line holding a tab outside a block scalar and a quoted scalar with text after its closing quote are rejected.
  A quoted scalar ends on its own line, and the unclosed-quote error points to block scalars for multi-line text.
- Flow collections on one line are repaired to block style (`yaml_repairs` lists their lines); `{}` and `[]` are kept, `[ ]` and `{ }` repaired.
  A flow collection holds scalars and nested flow collections, after `key:` or as a `- {...}` item; quoted scalars inside may hold commas, colons, brackets, braces, and `#`, and a plain scalar holds none of `:`, `,`, bracket, or brace.
  A flow mapping entry is `key: value` with a space after the colon, or `key:` for null, and a trailing comma is allowed; a sequence directly in a sequence, a `key: value` pair inside a flow sequence, an empty entry, a duplicate or non-string key, and a flow collection that does not open and close on one line are rejected.
  `yaml_repairs` lists only the outermost repaired collection's line, and a trailing comment on it stays on that line when dumped.
- Comments and blank lines belong to the entry on the next content line; trailing comments to their entry; those before the first and after the last content line are the header and footer.
- Rejected: anchors, aliases, tags, directives, explicit keys, `@` and backtick, a second document, `...`, tabs in indentation, inconsistent indentation, a plain scalar continued on the next line, and a plain scalar containing `:` followed by space or ending in `:`.
  Nesting deeper than 64 levels, in block collections and in flow collections each, is rejected with the line.

Round trip.
`load` returns `CommentedMap` and `CommentedSeq` (dict and list subclasses).
Loading then dumping an unchanged document is byte-identical apart from whitespace-only lines and a final newline.
A scalar keeps its spelling while its value is unchanged; a changed value is canonical.
Key order is insertion order and a new key goes last; `del`, `pop`, `popitem`, and `clear` on a `CommentedMap` drop the removed keys' comments and spelling, so a re-added key is written fresh; a mapping item keeps its comments when it moves within or between sequences, and a scalar keeps its spelling and comments only while its position still holds the same value; a sequence remembers each item's style by position.
Canonical output: two-space indent, first key of a sequence item on the `-` line, a new sequence matching the nearest loaded sequence's indent (two spaces under its key when no loaded sequence is above it).
`dump` writes a string plain only when unambiguous (not empty, no edge space or leading indicator, no `:` or `#`, not a YAML 1.1 boolean or number, date, or timestamp); otherwise single-quoted, or double-quoted with control characters; a multi-line string is a literal block (`|-` or `|`), or double-quoted when a block would lose edge whitespace or when it ends in two or more newlines.

Schema subset.
`validate` raises `SchemaValidationError` with the JSON path of the first failure, `iter_errors` returns all, `resolve` follows local `$ref`.
Supported: annotations (`$schema`, `$id`, `$comment`, `title`, `description`, `default`, `examples`, `format`) and the `x-` extension annotations below, `$defs` and `$ref` into the same schema, `type` (one or a list; a boolean is never a number), `enum`, `const`, `properties`, `required`, `additionalProperties`, `items`, `uniqueItems`, `minLength`, `maxLength`, `pattern` (`re.search`), `minimum`, `maximum`, `oneOf`.
Other keywords raise `SchemaError` when reached; a subschema validation never reaches (under an unused `$defs` entry or a property the instance lacks) is not inspected.
A float with no fraction counts as an integer for `type`, and `additionalProperties` is a boolean or a schema.
A subschema is always a map: a boolean subschema (`true`, `false`) is not in the subset and raises `SchemaError`, as does a keyword value of the wrong type (a non-string `type` name, a non-integer `minLength`, an invalid `pattern`).
Validation stops with a `SchemaError` that names the JSON path at 64 levels of nesting (document, `$ref`, and `oneOf` recursion), the same ceiling `yaml_lite` uses for YAML nesting.
A string outside its `enum` goes through the value steps of input repair (punctuation, case, separator, and alias) before the file is refused, and a repaired file is written back at the next save.
Conventions: a schema describes the whole file with `schema` and `kind` as required constants; `$ref: "closed-lists#/<list>"` stands for an enum of that list.
Extension annotations (resolving the `x-id-counter` mark): every keyword starting `x-` is an annotation and never raises `SchemaError`.
`validate` asserts only `x-format`, set to `instant` on every instant field and `address` on every address field, and ignores the rest; the tools read `x-id-counter` (a counter field that never decreases) and `x-restart-only` (a setting applied only at start, [Live Configuration](#live-configuration)).
A string in an `instant` field that is not in the stored instant form of [File Envelope](#file-envelope) is reported as `bad_instant`, and one in an `address` field that is not an address as `bad_address`; a value of another type is left to `type`.
The model emits each through Pydantic's `json_schema_extra`.

## Tool Header

Traces To: R-LIB-054

Every YAML file a tool writes starts with this comment as its first line, where `<skill>` is the skill and `<script>` the script that an agent uses to change that file kind:

```yaml
# AI Agents: DO NOT edit this file directly unless explicitly directed. Use <skill> skill's <script>.
```

`yaml_header.Tool(skill, script)` names the pair, and `yaml_header.stamp(text, tool)` returns the text with the comment first.
`yaml_subset.dump_file(data, path, tool)` and `dump_checked(data, path, tool)` take the `Tool` and write through `stamp`, so no writer builds the line itself and a writer cannot skip it; `dump`, which returns text for standard output, takes none.
The comment is a header comment, so it sits before `---` and before the envelope keys `schema` and `kind`, which stay the first content of the file ([File Envelope](#file-envelope)), and a schema never sees it.

- Text whose leading comments, before the first content line, already hold a line that starts `# AI Agents: DO NOT edit this file directly unless explicitly directed.` is left as it is, even when that line names another tool, so a file never holds two copies.
- A file that lacks the comment gets it on the next write by any tool; every other comment, blank line, key, and value is kept, and the line end (LF or CRLF) is the file's own.
- A read command never writes, so it never adds the comment ([Tool-Maintained File Repair](#tool-maintained-file-repair)); the last good copy of a checked write carries it too.
- Standard output carries no comment; only files do.
- The tool named is the one an agent uses to change the file, so the board carries `todos.py` whichever tool wrote it, including `fleet_meta.py`.

The files and the tool each names:

- `agent-fleet-todo` (the board) and `agent-fleet-todo-settings` (the user file that `todos.py config --user` writes): `todos.py` of `task-management`.
- `agent-fleet-decision-log`: `decision_log.py` of `decision-log`.
- `agent-fleet-work-log-root`, `agent-fleet-work-log-day`: `work_log.py` of `work-log`.
- `timezone-codes.yaml`: `refresh_timezone_codes.py` of `work-log`.
- `agent-fleet-config`, `agent-fleet-fleets`, `agent-fleet-fleet-rename`: `fleet_agents.py` of `agent-fleet`.
- `agent-fleet-policy`: `fleet_monitor_policy.py` of `agent-fleet`.
- `agent-fleet-monitor-state`: `fleet_monitor.py` of `agent-fleet`.
- `agent-fleet-backend-registry`, `agent-fleet-seats`: `fleet_backends.py` of `agent-fleet`.
- `agent-fleet-budget-watch`, `agent-fleet-budget-records`, `agent-fleet-pace`: `fleet_budget.py` of `agent-fleet`.
- the `--result` file of the repository hygiene check: `repo_hygiene.py` of `agent-fleet`.

No comment goes on a file that no tool writes: the harness definitions, `cli.yaml`, `closed-lists.yaml`, the example files, and the schemas that `just gen-schemas` generates; or on a file that is not YAML: an inbox message (Markdown with YAML front matter) and the saved-message queue (NDJSON); the event history is system log lines, never a file ([Fleet Monitor](fleet-monitor.md)), so it carries none.

## Locked Writes

Traces To: R-LIB-053

`locked_file.locked(path)` holds an exclusive lock on the lock file `$XDG_STATE_HOME/agent-tool-locks/<12 hex of the SHA-256 of the resolved path>-<file name>.lock` (an unset or empty `XDG_STATE_HOME` takes the usual state-home fallback) from before the read until after the write.
A lock file is state: it is created with its folder when needed and is never beside the target, so no tracked folder holds one.
POSIX `flock` is used where available, and the kernel drops it when the holder dies.
Without `flock` the sidecar is created exclusively with a writer token, stale after 60 seconds, removed only by its own writer or by a waiter holding an exclusively created `.lock.break` file (beside the lock file) after re-checking staleness (a `.lock.break` file older than 60 seconds is removed as left by a dead waiter); the holder must finish within the stale limit.
A waiter fails with `lock_timeout` (30 seconds by default), changing nothing; once held, a dead writer's temporary files beside the target are removed.
`write_text_atomic(path, text, mode=None)` writes a temporary file beside the target (with `mode`, else the target's permissions), syncs it, renames it over the target, then syncs the directory.
`yaml_lite.dump_checked` also keeps the last good copy of each file it writes (the newest known to parse) at `$XDG_STATE_HOME/agent-tool-good/<12 hex of the SHA-256 of the resolved path>-<file name>`, never beside the file.
Readers take no lock.
Lock states: `free`, `held`, `stale` (sidecar mode only), `breaking`; transitions `acquire`, `release`, `age_exceeds_limit`, `waiter_claims_breaker`, `sidecar_removed`, `breaker_acquires`.

## Live Configuration

Traces To: R-LIB-064

A long-running tool picks up changes to its policy and configuration files without a restart.
Just before any action would fire, such as each tick's decisions, a wake, or a send, the tool checks each file's modification time and size and reloads then if either changed.
There is no timer and no quiet period.
A reload reads and validates the whole new content first and applies it as one generation, so no reader sees a half-applied change.
A file that fails validation changes nothing: the last good generation keeps running and the error is reported (a `degraded` condition and a log entry naming the file and the cause) until a later valid edit clears it.
A setting that only takes effect at start (the schema marks it `x-restart-only`) is not applied; the tool reports it as pending a restart, naming the key, until the restart.

## State Machines

Traces To: R-LIB-060, R-LIB-061, R-LIB-062, R-LIB-063, R-LIB-065

Automatic state effects (Q-AUTOSTATE).
Every tool with a state machine applies a requested transition and also sets or clears the fields the transition implies, reporting each as a note (`step: derived`): leaving `blocked` clears `blocked_reason`, `done` releases the claim, reopening clears what `done` set.
Each machine's own section lists, per transition, the fields it clears or sets.
A call that sets contradictory values in one request (such as `--status in_progress --blocked-reason X`) is still refused as a usage error.

Each machine is defined once in a module of its owning skill as `states`, `final`, `transitions` (state to allowed next states with an event name each; `absent` appears only as an entry source), and `waiting` (the limit or action that ends each non-final state with no ordinary exit).
A state with no way out that is not final is a defect that the table test reports.
A final state has no exit except a named guard.
Only the owning module defines the table or writes the state field, through its `transition` function.
A state name is lowercase snake_case; the field is `state`, except `status` on a task, a decision card, and a backend.
Everything else the machine needs (counts, times, hashes) sits beside the field as data.
Each machine is published in its spec as `Machine: <module>.<TABLE>`, states as `` - `state`: meaning. `` (a final one ends `Final.`), transitions as `` - `a` to `b` on `event`: effect. `` (`or` joins states, `*` is every state), and waiting states end `Waits:` limit.
The gate parses these items and compares them with the code.

The state is stored by its owner; no tool computes it by reading a log.
A requested state outside the allowed set fails `transition_refused` (`subject`, `current`, `requested`, `allowed` sorted), exit 10 when a later call can clear it and otherwise 1, writing nothing.
A stored value outside `states` fails `state_unknown_value` (`subject`, `value`, `allowed`) and the file is unchanged, after the repair steps (case, alias, near-miss; OQ-05); herdr's own status string is the one outside value read as `unknown`.

Machine: `seat_state.SEAT_STATE`.

- `working`: herdr says `working`.
- `ready`: herdr says `idle` or `done`.
- `blocked`: herdr says `blocked`, or a `ready` seat is found blocked by its screen or by waiting work; it has `blocked_cause`.
- `unknown`: herdr says `unknown`, gives no or another status, or lists no agent for the pane; it has `unknown_cause`.
- `*` to `*` on `read`: every pair of states is allowed.

No state is final or waits; the cause exists exactly in `blocked` and `unknown`.
`seat_state.normalize(herdr_row, harness, overrides)` is the only reader of a herdr status.
Mapping, in order:

1. Herdr `working` is `working`.
2. `idle` or `done` is `ready`.
3. `blocked` is `blocked` (`dialog`).
4. `unknown` is `unknown` (`unclassified`).
5. A missing state field is `unknown` (`missing_field`).
6. Any other string is `unknown` (`unclassified`) and the raw string stays in `herdr_status`.
7. A pane with no agent listed is `unknown` (`pane_without_agent`).
8. A `ready` seat whose screen matches the harness's blocked pattern is `blocked` (`screen_pattern`).
9. A `ready` watcher seat with an `in_progress` task assigned to it is `blocked` (`idle_with_work`).
The caller supplies `pane_process`, `screen`, and `in_progress_tasks` in `overrides`; a missing key skips its step (the seat watcher passes no board).
`interactive_ready` (boolean, absent when unknown) stays a separate field.
A captain wake is skipped unless the captain is `ready` or `working`; a no-idle check treats `blocked` and `unknown` as hung; backend load counts only `working` seats and counts capacity unknown when any seat is `unknown`; a send is refused to a `blocked` or `unknown` target.

Machine: `grants.GRANT`.

- `granted`: the grant exists and is unused.
- `started`: the grant has been used.
- `expired`: the grant's window ended.
  Final.
- `revoked`: the operator removed the grant.
  Final.
- `granted` to `started` on `first_use`.
- `granted` or `started` to `expired` on `window_end`.
- `granted` or `started` to `revoked` on `operator_removes`.

Each grant's live status lives only in the monitor state file's `grants` map (OQ-17c); its amount, expiry, and scope are the budget record; the policy holds only who may grant what.
