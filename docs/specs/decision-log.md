# Decision Log

## Overview

The `decision-log` skill is a command-line tool, `decision_log.py` over the package `decision_log_lib/`, for one YAML file that holds numbered cards: decisions an operator owes, open questions, and unfixed review findings, and standing operator rulings recorded directly.
The log is the formal record of what the operator must rule on; a grill-me session is an informal way to work through questions and is not itself a record.
Any project or agent can use it; the fleet is one user.
Shared rules (envelope, output, exit table, tolerant input, repair, locking, state-machine form) are in the [shared library](agent-fleet-lib.md).
Each section starts with `Traces To:`, which cites ids from the [requirements](../requirements/requirements.md).

## Storage

Traces To: R-DL-001, R-DL-002

- The file is `--file PATH`, else `DECISION_LOG_FILE`, else inside a fleet work root `{root}/_data/decisions.yaml` (`{root}` is `paths.agents` of the fleet configuration, default `agents`; `paths.decision_log` of the fleet configuration repoints the file), else outside a fleet the per-user log `decision-log/decisions.yaml` under `$XDG_DATA_HOME` (default `~/.local/share`).
  The quartermaster keeps its own cards in the per-user log, never in a fleet work root.
  The tool never uses an ad-hoc dot directory and keeps no cache; its lock file lives in the state folder ([Locked Writes](agent-fleet-lib.md#locked-writes)), never beside the log.
- The work root is `AGENT_WORK_ROOT` when set (it must hold the configured root directory, or a command that needs it fails; a command whose file `--file` or the variable names reads it unchecked), else the first directory at or above the current one that fleet discovery selects, else none.
- Strict mode (`--strict` or a non-empty `DECISION_LOG_STRICT`) refuses the per-user fallback with `no_work_root` (exit 1); `--file` and the variable still work.
  The monitor and fleet agents run strict.
- Every command accepts `--file`, `--config`, and `--strict` before or after the command name, and prints `file` (the resolved path) and `log` (the identifier) first.
  `init` creates missing parent directories and fails if the file exists (checked under the lock).
- The log identifier is set at `init` (`--log-id`): lowercase letters, digits, `.`, `_`, `-`, starting with a letter or digit.
  The default is `quartermaster` for the per-user log; otherwise the fleet name (`FLEET_MONITOR_FLEET`), else the work root's folder name, else the file's folder name, lowercased with runs of other characters turned into `-` and edge `-._` stripped; an empty result asks for `--log-id`.
  A card is cited `<log-id>:D-0f` and a ruling `<log-id>:U-07` (Q-ID-PREFIXES); a bare `U-07` is a ruling of this log; a command taking a card id or ruling id accepts a citation, and another log's citation is a `general_error` (exit 1), not a usage error.
- File: kind `agent-fleet-decision-log`; `meta` (`id`, optional `title`, `created`, `updated`, `last_card` and `last_ruling`, both bare hex counters starting at `00`); `cards`, one list, oldest first.
  A card `key`, when present, is a non-empty string.
  A card stays in the list for the life of the file; archiving sets `archived_at`.
- Every write goes through locked writes and validates first; `list`, `show`, `check`, and `export` use the repair helper's in-memory view and leave the file unchanged; readers take no lock; a second writer waiting too long exits 12.
  Comments and layout survive writes.
- The schema `assets/decision-log-schema.yaml` checks shape; the tool also checks: unique card ids none above `last_card`; unique ruling ids none above `last_ruling`; at most one unresolved card per key; `answer` only when answered (or answered then superseded) and `closed` only when withdrawn, superseded, or duplicate; a decision holds options, a recommendation, and a ruling on every answer, and a question an owner and context.
  A `ruling` card has the shape given under [Card](#card).
  `status` equals the last `history` status; `supersedes` and `closed.replaced_by` name each other for a superseded card; `follows` names a card; `blocks`, when present, is never empty, and its `task` and `card` refs name existing items when the card is added; `archived_at` only on a resolved card; 1 to 26 options, each key one uppercase letter; the recommendation and each answer name existing option letters.

## Card

Traces To: R-DL-003, R-DL-004, R-DL-010, R-DL-011

Keys in order: `id` (tool-assigned: `D-` and `meta.last_card` plus one, stored in the same write; lowercase hex in digit pairs, starting at `01` and widening a pair at a time, so after `ff` comes `0100`; never reused), `type` (`decision`, `question`, `ruling`), `key`, `follows` (a card id: this card came out of that card), `question`, `statement`, `scope`, `tags`, `ruling` (a ruling id).
Then `context`, `owner` (`operator`, `name@fleet`, or `research`), `options` (a map from option letter to text), `recommendation` (`option`, `reason`), `status`, `history`, `interim`, `revisit_at`, and `archived_at`.
Then come `supersedes`, `requester`, `blocks`, `answer`, and `closed`.
A card has no `created` field: its first `history` entry is its creation.
A `ruling` card holds `evidence` right after `statement`.
A key with no value is absent, never `null`.

- A `decision` needs at least two options and a recommendation, and every answer is an operator ruling.
  A `question` needs `owner` and `context`, may carry options and a recommendation, and its answer is a ruling only when `answer --operator` states the evidence quotes the operator; `promote ID` turns an open question into a decision once.
  A `ruling` is a standing operator ruling recorded directly: `statement` (required text), `scope` (optional text), `tags` (optional list of strings), `evidence` (the shape of an answer's, below), and `ruling` (its id); it has no `question`, `options`, `recommendation`, or `answer`.
  It is created `answered`, takes the next id from the ruling counter, is cited `<log-id>:U-07`, and has one state change, `answered` to `superseded` through `add --supersedes`.
  `type` is the only type field: no card-level `kind` (OQ-14, Q-KIND-TYPE); a card blocks work exactly when it holds `blocks`.
- Option letters are uppercase and assigned in order (`A` for the first `--option`, `B` for the second); they are option keys inside a card, never card ids.
- `--follows ID` records that the new card came out of an existing card; `show ID` lists the cards that follow it.
- A ruling id is `U-` and `meta.last_ruling` plus one (lowercase hex in digit pairs, the same form as a card id with another prefix), stored in the same write, assigned only to operator rulings (an operator-quoted answer or a `ruling` card), never reused or changed; a superseded card keeps its answer and ruling id.
  An optional `answer.record` cites an external record.
- `history` entries are `status`, `at`, `actor` (identity record), `note?`; no command edits one.
- `blocks` is a list of typed references whose `type` is from `card_ref_types`; a card is blocking exactly when the list is non-empty, and every block traces to an item or a scope.
  Item refs: `task`, `card`, `issue`, `pull_request`; a `task` or `card` ref must exist when the card is added.
  A `task` ref sets that task `blocked` with a `blocked_reason` citing the card, and the next wake lists the task as ready to unblock once the card is answered.
  Scope refs, a closed list: `fleet:<fleet>` blocks all of that fleet's work (the monitor stops work-pending and low-work wakes for the fleet while the card is open, and the no-idle ladder counts the card as its outcome), and `system:<component>` blocks a part of the system, such as `budget:<pool>`, `monitor`, `herdr`, or `send:<captain>` (the component shows in the degraded conditions until the card is answered).
  Any other type is `unknown_ref_type` with the type as `subject` and these six as `candidates`.
  `card_ref_types` is separate from the shared `ref_types` list and is neither extended by the `ref_types` setting nor extends it.
- A `key` lets a requester open once and close later: `add --key` with an unresolved card holding the key changes nothing and reports it; a key on a resolved card does not block; `close --key` closes every unresolved holder (closing none succeeds).
  The monitor's stuck-input card key is `stuck-input:<captain>:<first 12 hex of the SHA-256 of the visible screen lines>`.
- `answer` is `{option?, note?, by?, ruling?, record?, evidence, recorded_by, at, interim_result?}` (`at` is when the answer was recorded, never `--evidence-when`); it needs `option` or `note`, and `option` must be one of the card's options.
  `evidence` is a non-empty list with one entry per operator message, oldest first, and a plain `answer` writes one entry.
  Each entry is `{quote, where: {type, ref}, when}`: the quote is verbatim and the operator's (a ruling card without one is refused, and an answer without one is not an operator ruling), `--evidence-where TYPE:REF` with type from the closed list `evidence_types` (`session`, `pane`, `channel`, `file`, `url`; a bare text is a usage error listing them), `--evidence-when` a timestamp (more than 5 minutes ahead is refused).
  `--evidence-where` defaults to `pane:$HERDR_PANE_ID` (when unset, the missing switch is a usage error) and `--evidence-when` to now, each with a note; the quote is never derived, and the pane is derived before the time, so a missing pane is reported before any note.
  `recorded_by` is audit only: `agent` (`name@fleet`, the resolved caller, [Derived Values](agent-fleet-lib.md#derived-values)) when one resolves; a name that starts with an underscore is never recorded.
- `closed` is `{note, replaced_by, at}`; `replaced_by` is present for a `superseded` or `duplicate` card and names an existing, different card.
- `archived_at` is a dated field, absent until done (R-DL-004).
  There is no silent default, default deadline, or applied-default time (Q-P15); an agent that acts on its own ruling uses `interim`.

Option references (every `answer --option`, and `--recommend`) resolve in order: trim; strip one prefix (`(b)`, `b)`, `b.`, `b:`, `b-` followed by whitespace or the end, or `option b`; `B-tree` has none); a single ASCII letter, or a prefix that was all of it, is that letter upper-cased, otherwise the text; a letter the card holds names its option; a text equal to one option's text ignoring case and edge whitespace names it (several equal is an error naming them).
A letter the card lacks is a usage error listing the options and never adds one; an unresolved text is refused on `add` and `promote` and on `answer` adds an option.
`answer` adds an option only when `--option-text` comes without `--option`, or `--option` is a text naming no option: it takes the next unused letter (a card with 26 options refuses), its text is `--option-text` or the reference text.
The new option takes the letter after the card's last option letter (`A` when it has none) and never fills a gap, and a `created` note is recorded with the new letter in `to` and the option text in `detail`.
`--option` that resolves with a different `--option-text` is a usage error showing both corrections (an equal text is accepted silently).
`add` and `promote` strip a letter prefix from each `--option` text (`normalized`), then collapse option texts equal ignoring case and whitespace (`dropped`), before counting and resolving `--recommend`.
Free-text switches are the question, `--context`, `--reason`, `--note`, `--evidence`, and `--option-text`; `--option` text is never folded.

## Card Status

Traces To: R-DL-006, R-DL-007, R-DL-012

Machine: `states.CARD`; `status` is the only thing that says open or resolved.

- `open`: needs the owner's answer.
- `interim`: an agent acted on its own ruling and the owner has not answered.
  Waits: the owner answers, or the card is withdrawn, superseded, or duplicate.
- `deferred`: put off until `revisit_at`.
  Waits: `revisit_at` passes, after which it is reported due.
- `answered`: the owner answered.
  Final.
- `withdrawn`: the card was withdrawn.
  Final.
- `superseded`: a newer card replaced it.
  Final.
- `duplicate`: it repeats another card.
  Final.
- `open` to `interim`, `deferred`, `answered`, `withdrawn`, `superseded`, or `duplicate` on `status_set`.
- `interim` to `answered`, `withdrawn`, `superseded`, or `duplicate` on `status_set`.
- `deferred` to `open`, `answered`, `withdrawn`, or `superseded` on `status_set`.
- `answered` to `superseded` on `superseded`.

The `answered` to `superseded` transition is the only one out of `answered` (below); a `ruling` card is created `answered` and has this one transition and no other.
`answered` is final with no exit: no command reopens or clears it, and the `--owner-reopens` switch does not exist (OQ-13).
`answer ID --revise` fixes a mistake in the record of the same decision (a wrong quote, time, or option letter) and nothing else (Q-REVISE): in one locked write it appends the replaced `answer` values, with `at` and `recorded_by`, to the card's `revisions` list, sets the corrected `answer`, and keeps the status and ruling id; `show` prints the revisions.
`answer ID --append TEXT` adds the operator's follow-on message to a recorded answer and is a revision that implies `--revise` (which it accepts): TEXT is the message, verbatim, and is both the text added to the end of the answer's `note` on a new line (the `note` is set when there was none) and the `quote` of one new `evidence` entry.
In one locked write it appends the replaced `answer` values to `revisions`, sets the extended answer, and keeps the status, the ruling id, and, unless `--option`, `--by`, or `--record` gives a new value, the `option`, `by`, and `record`; `--option` must name one of the card's options and never adds one.
The new entry's `where` and `when` default, with their notes, as for any answer, and `--append` with `--evidence`, `--note`, `--option-text`, or `--operator`, or with an empty TEXT, is a usage error that writes nothing.
A recorded answer whose `evidence` is one mapping, the form before the list, is read as a one-entry list and written back as a list.
`show` prints every `evidence` entry in order, and `list --search` and `export` cover every entry.
To change the decision, `add --supersedes ID ...` (one or more card ids) opens a new card: in one locked write the new card records `supersedes` (a list of card ids), each old card moves to `superseded` with `closed.replaced_by` naming the new card and a history entry, and each keeps its answer, evidence, and ruling id.
It refuses the whole command (Q-DL-1), writing nothing, if any named card is not `answered`; an unanswered card is replaced by `close ID --status superseded --replaced-by ID`.
`show` shows both links.
A refused change is `transition_refused`: exit 10 (retryable) when a later state can clear it, otherwise 1, as for a final card (Q-FINAL-REFUSAL).

Field effects of a transition (Q-AUTOSTATE; each is applied in the same write and reported as a `normalized` note with `step: derived`): `deferred` sets `revisit_at`, and a move out of `deferred` clears it, so `revisit_at` is present exactly while `deferred`.
`interim` sets `interim` (`option`, `reason`, `applied_by`, `at`), and an `answer` that closes it keeps it as audit with its `interim_result`; `answered` sets the answer, evidence, and ruling id; `withdrawn` sets `closed.note` and `closed.at`; `superseded` and `duplicate` set `closed.replaced_by`; every transition appends one history entry.
A request that sets contradictory values in one call (such as `--revisit-at` with a state other than `deferred`) is refused as a usage error.

- Interim ruling: an agent acting on its own ruling moves the card to `interim` with `interim: {option (an option letter), reason, applied_by (identity record), at}`; only the owner's answer or `withdrawn`, `superseded`, or `duplicate` closes it, and an answer to a card holding an `interim` carries `interim_result` (`confirms` or `overrides`, else a usage error).
  The monitor never acts on a card's behalf.
- Deferred: carries `revisit_at`; listing hides it until `revisit_at` passes, then lists it as open with `due: true` (computed, never stored); time never moves it.
  An `interim` card is listed as open.
- `archive [ID ...]` sets `archived_at` on resolved cards (all resolved without it when no ids; an unresolved card is refused with an error record naming its status, and so is an already archived named card).
- `is_open(card)` and `is_resolved(card)` read only `status`; resolved means `answered`, `withdrawn`, `superseded`, or `duplicate`; fleet tools reach them through `require_skill("decision-log")`; a missing status fails the schema.
- `check ID` prints the card id, `status`, and a `result`; an exit 1 with an error record (a missing file, a wrong log, or no work root in strict mode) means the check itself failed, and the caller reports it and never reads it as "no blocker".
  The results are `open` (open, a fresh `interim`, or a not-yet-due `deferred`; exit 0), `deferred_due` (exit 1), `interim_stale` (an `interim` older than the age limit since its last status change; exit 1), `answered` (0), `closed_without_answer` (0), `missing` (error `card_missing`, exit 1).
  Only `answered`, `closed_without_answer`, and `missing` mark a blocker stale; an interim or deferred card reads as open for a blocker ledger.
  The age limit is `--interim-max-age-seconds`, then `DECISION_LOG_INTERIM_MAX_AGE_SECONDS`, default 604800 (OQ-07).

## Commands

Traces To: R-DL-008, R-DL-009

- `init [--title] [--log-id]`.
- `add QUESTION [--type] [--option TEXT ...] [--recommend REF --reason TEXT] [--supersedes ID ...] [--owner] [--context] [--follows] [--requester] [--blocks REF ...] [--key]`: the type defaults to `decision`; a decision needs two or more options plus `--recommend` and `--reason`; a question needs `--owner` and `--context`; `--recommend` and `--reason` go together.
  Output names the card id and `created: true`, or `created: false` with the id alone when an unresolved card already holds the key or an open card has the same type, question, and options (a retried add).
- `add STATEMENT --type ruling --evidence QUOTE [--evidence-where] [--evidence-when] [--scope TEXT] [--tag TAG ...] [--supersedes ID ...] [--key]` records a ruling card (the positional text is the `statement`); `--evidence` (the operator's verbatim quote) is required, and a missing or empty one is a usage error; `--option`, `--recommend`, `--owner`, and `--context` are usage errors on a ruling.
  `--supersedes` replaces earlier rulings or answered cards as the existing chain does.
- `promote ID [--option ...] [--recommend --reason]`: keeps id, context, owner, options, and recommendation unless replaced (options without `--recommend` drop the old recommendation); the result must be a valid decision; refuses a card already a decision or not open.
- `list`: `cards` of summaries (`id`, type, owner, status, question, `changed_at`, `revisit_at` and `due` for deferred, `archived` (a boolean), and for an answered card `quote` and `ruling`).
  The list filters are these.
  - `--status` (repeatable; `all`; default `open`, `interim`, and `deferred` once `revisit_at` has passed, or every status with `--ruling` or `--key`).
  - `--due` (only deferred cards whose `revisit_at` has passed).
  - `--archived` and `--not-archived` (filter on `archived_at`).
  - `--key` (only cards holding that key).
  - `--search PATTERN` (the shared matcher: `-e -F -i -s -S -w -x -v -U`, smart case, over question, context, option texts, key, and answer note).
  - `--ruling ID` (a ruling id; matches answered-card rulings and direct `ruling` cards alike; a ruling card's summary holds `statement`, `scope`, `tags`, `quote`, and `ruling`).
  - `--type`.
  - `--since` and `--until` (inclusive bounds on `changed_at`, the last history entry's time, unchanged by archiving; each a timestamp, a UTC date (the start of that day for `--since`, its end for `--until`), or a duration such as `24h` read as that long ago; an invalid or out-of-range value is a usage error listing these forms; both combine with every other filter and leave the default statuses unchanged).
  File order otherwise.
  `list --status answered --search TEXT` is the lookup to run before asking the operator again.
- `show CITATION` prints the whole card (a card id, `<log-id>:D-0f`, a ruling citation, or `--ruling ID`) and lists the cards that follow it.
- `answer ID --evidence QUOTE [--evidence-where] [--evidence-when] [--option] [--option-text] [--note] [--by] [--record] [--operator] [--interim-result] [--revise]`, or `answer ID --append TEXT [--option] [--evidence-where] [--evidence-when] [--by] [--record]`: `answer D-0f B` is read as `--option B`.
  It refuses an answered card without `--revise` or `--append` (`transition_refused`) and `--revise` or `--append` on a card that is not answered; see Card Status for both.
  It refuses a withdrawn, superseded, or duplicate card, and its `result` names the letter, the new status, and the ruling id when one was assigned.
- `close ID --reason TEXT [--status withdrawn|superseded|duplicate] [--replaced-by ID]` closes an unresolved card with that status (default `withdrawn`); `--replaced-by` stores `closed.replaced_by` and is required with `--status superseded` or `duplicate` and refused with `withdrawn`; `close --key KEY --reason TEXT` closes all holders as withdrawn and cannot combine with `--status` or `--replaced-by`; a resolved card is refused.
- `set-status ID STATUS [--note] [--option --reason] [--revisit-at]`: the only command for `interim` (needs `--option` and `--reason`, records the caller as `applied_by`), `deferred` (needs `--revisit-at`), and `deferred` back to `open`; finals go through `answer` and `close`.
- `export --rulings [--format markdown]` prints Markdown titled `Rulings` with every ruling, answered-card rulings and direct `ruling` cards together in ruling-id order: citation, statement or question, scope, tags, the decision or answer, the quote with where and when, status, and replacement links.
- Exit codes follow the shared table; only `check` exits 1 for a result.
  Usage errors cover these.
  - a question missing `--owner` or `--context`
  - `--status` or `--replaced-by` with `--key`, `--replaced-by` without `--status superseded` or `duplicate`, and that status without `--replaced-by`
  - a bad or future timestamp
  - option-rule violations (two or more options for a decision, 2 to 26 on add, `--recommend` with `--reason`, a recommendation naming an option)
  - an answer with neither `--option` nor `--note` or that would exceed 26 options
  - an invalid citation, a ruling id where a card id is needed or the reverse, and an invalid `--log-id`
- An unknown card id outside `check`, and a `blocks` `task` or `card` ref that names nothing existing (each named, Q-MISSING-BLOCK-REF), is a `general_error` (exit 1), and a status that does not allow the change is a `transition_refused`; neither is a usage error.
- Synonyms (beyond the shared list): `--log-file` is `--file`; for `add` and `promote`, `--choice` is `--option`, `--why` is `--reason`, `--recommendation` is `--recommend`; `add` also `--asker` is `--requester` and `--replaces` is `--supersedes`.
  For `answer`, `--choice` and `--chosen` are `--option`, `--quote` and `--words` are `--evidence`, `--where` and `--when` are `--evidence-where` and `--evidence-when`, `--comment` is `--note`, `--answered-by` is `--by`, `--ref` is `--record`; for `close`, `--why` is `--reason`; for `set-status`, `--when` is `--revisit-at`.
  Card id arguments (folded as the [shared library](agent-fleet-lib.md#file-envelope) states): `ID`, `--follows`, `--supersedes`, `--replaced-by`, each id of `archive`; ruling ids (`--ruling ID`, `U-07`) fold the same way.
