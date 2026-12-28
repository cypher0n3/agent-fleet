# Decision Log

## Overview

The `decision-log` skill is a command-line tool, `decision_log.py` over the package `decision_log_lib/`, for one YAML file that holds lettered cards: decisions an operator owes, open questions (grill-me sessions or otherwise), and unfixed review findings, and standing operator rulings recorded directly.
Any project or agent can use it; the fleet is one user.
Shared rules (envelope, output, exit table, tolerant input, repair, locking, state-machine form) are in the [shared library](agent-fleet-lib.md).
Each section starts with `Traces To:`, which cites ids from the [requirements](../requirements/requirements.md).

## Storage

Traces To: R-DL-001, R-DL-002

- The file is `--file PATH`, else `DECISION_LOG_FILE`, else inside a fleet work root `{root}/_data/decisions.yaml` (`root` from the fleet configuration, default `agents`), else outside a fleet the per-user log `decision-log/decisions.yaml` under `$XDG_DATA_HOME` (default `~/.local/share`).
  The quartermaster keeps its own cards in the per-user log, never in a fleet work root.
  The tool never uses an ad-hoc dot directory and keeps no cache; the lock file sits beside the log.
- The work root is `AGENT_WORK_ROOT` when set (it must hold the configured root directory, or a command that needs it fails; a command whose file `--file` or the variable names reads it unchecked), else the first directory at or above the current one that fleet discovery selects, else none.
- Strict mode (`--strict` or a non-empty `DECISION_LOG_STRICT`) refuses the per-user fallback with `no_work_root` (exit 1); `--file` and the variable still work.
  The monitor and fleet agents run strict.
- Every command accepts `--file`, `--config`, and `--strict` before or after the command name, and prints `file` (the resolved path) and `log` (the identifier) first.
  `init` creates missing parent directories and fails if the file exists (checked under the lock).
- The log identifier is set at `init` (`--log-id`): lowercase letters, digits, `.`, `_`, `-`, starting with a letter or digit.
  The default is `quartermaster` for the per-user log; otherwise the fleet name (`FLEET_MONITOR_FLEET`), else the work root's folder name, else the file's folder name, lowercased with runs of other characters turned into `-` and edge `-._` stripped; an empty result asks for `--log-id`.
  A card is cited `<log-id>:<letter>` and a ruling `<log-id>:<number>`; a command taking a letter or ruling number accepts a citation, and another log's citation is a `general_error` (exit 1), not a usage error.
- File: kind `agent-fleet-decision-log`; `meta` (`id`, optional `title`, `created`, `updated`, `last_ruling` starting at 0); `cards`, one list, oldest first.
  A card `key`, when present, is a non-empty string.
  A card stays in the list for the life of the file; archiving sets `archived_at`.
- Every write goes through locked writes and validates first; `list`, `show`, `check`, and `export` use the repair helper's in-memory view and leave the file unchanged; readers take no lock; a second writer waiting too long exits 12.
  Comments and layout survive writes.
- The schema `assets/decision-log-schema.yaml` checks shape; the tool also checks: unique letters; `historical` and `recorded_at` together or neither; unique ruling numbers none above `last_ruling`; at most one unresolved card per key; `answer` only when answered (or answered then superseded) and `closed` only when withdrawn, superseded, or duplicate; a decision holds options, a recommendation, and a ruling on every answer, and a question an owner and context.
  A `ruling` card holds a `statement`, an `evidence` with a non-empty quote, a ruling number, and status `answered` or `superseded`, and no `question`, `options`, `recommendation`, or `answer`.
  `status` equals the last `history` status; `supersedes` and `closed.superseded_by` name each other; an ask label exactly when in a session, a `parent` naming a top-level card of the same session, `follows` naming a card; `archived_at` only on a resolved card; 1 to 26 options; the recommendation and each answer name existing option ids; each `option_history` options list is a prefix of the current one.

## Card

Traces To: R-DL-003, R-DL-004, R-DL-010

Keys in order: `letter` (uppercase letters, tool-assigned `A` to `Z`, `AA`, ... after the highest in the file, never reused), `type` (`decision`, `question`, `note`, `ruling`), `key`, `session`, `ask`, `parent`, `follows`, `question`, `statement`, `scope`, `tags`, `ruling`, `context`, `owner` (`operator`, `name@fleet`, or `research`), `options` (`id`, `text`), `option_history`, `recommendation` (`option`, `reason`), `blocking`, `status`, `history`, `interim`, `revisit_at`, `archived_at`, `followed_up_at`.
`supersedes`, `requester`, `blocks`, `created`, `historical`, `recorded_at`, `answer`, `closed`, and, on a `ruling` card, `evidence` after `statement`.

- A `decision` needs at least two options and a recommendation, and every answer is an operator ruling.
  A `question` needs `owner` and `context`, may carry options and a recommendation, and its answer is a ruling only when `answer --operator` states the evidence quotes the operator; `promote LETTER` turns an open question into a decision once.
  A `note` is an agent's note to the operator, with no options, and its `note` record holds `level`, `link`, and `captain`.
  A `ruling` is a standing operator ruling recorded directly, with no question, options, recommendation, or answer: it holds `statement` (required text), `scope` (optional text), `tags` (optional list of strings), `evidence` (the same shape as an answer's: the operator's verbatim `quote`, `where`, `when`), and `ruling` (its number).
  It is created `answered`, takes the next number from the ruling counter, is cited `<log-id>:<number>`, and has one state change, `answered` to `superseded` through `add --supersedes`.
  A ruling card without a verbatim operator quote is refused.
  `type` is the only type field: no card-level `kind` (OQ-14).
  `blocking` (default false) marks a card that blocks work (the old kind `blocked` is `blocking: true`; the old kind `note` is type `note`).
- Option ids are uppercase letters assigned in order (`A` for the first `--option`, `B` for the second).
- Sessions: `add --session NAME` gives the next ask label (`Q1`, `Q2`, ...; one more than the highest number already in that session, so a gap is never reused); `--parent LETTER` makes a sub-question labelled `Q7a`... (up to 26, no deeper nesting, same session); `--follows LETTER` records a follow-up, which takes the next top-level label inside a session.
  A `--session` given with `--parent` must name the parent's session.
  A label never changes, and ask order sorts by number then letter.
- A ruling number is `meta.last_ruling + 1`, stored in the same write, assigned only to operator rulings (an operator-quoted answer or a `ruling` card), never reused or changed; a superseded card keeps its answer and number.
  An optional `answer.record` cites an external record.
- `history` entries are `status`, `at`, `actor` (identity record), `note?`; no command edits one.
- `blocks` is a list of typed references whose `type` is from `card_ref_types`: `card`, `issue`, `pull_request`, `task`, `url` (otherwise `unknown_ref_type` with the type as `subject` and these five as `candidates`).
  `card_ref_types` is separate from the shared `ref_types` list and is neither extended by the `ref_types` setting nor extends it.
- Cards added with `--at` (backfill only; past time, never future) have `created` set to it, `historical: true`, and `recorded_at` now; the card takes the next letter and goes at the end; `export` prints `Historical: dated <created>, recorded <recorded_at>`.
- A `key` lets a requester open once and close later: `add --key` with an unresolved card holding the key changes nothing and reports it; a key on a resolved card does not block; `close --key` closes every unresolved holder (closing none succeeds).
  The monitor's stuck-input card key is `stuck-input:<captain>:<first 12 hex of the SHA-256 of the visible screen lines>`.
- `answer` is `{option?, note?, by?, ruling?, record?, evidence, recorded_by, at, interim_result?}` (`at` is when the answer was recorded, also on a historical card, never the card's `created` or `--evidence-when`); it needs `option` or `note`, and `option` must be one of the card's options.
  `evidence` is `{quote, where: {type, ref}, when}`: the quote is verbatim (the operator's for a ruling; a ruling without a verbatim quote is not an operator ruling), `--evidence-where TYPE:REF` with type from the closed list `evidence_types` (`session`, `pane`, `channel`, `file`, `url`; a bare text is a usage error listing them), `--evidence-when` a timestamp (more than 5 minutes ahead is refused).
  `--evidence-where` defaults to `pane:$HERDR_PANE_ID` (when unset, the missing switch is a usage error) and `--evidence-when` to now, each with a note; the quote is never derived, and the pane is derived before the time, so a missing pane is reported before any note.
  `recorded_by` is audit only: `pane` always (`HERDR_PANE_ID` or null) and `agent` (`name@fleet`) when the working directory is in an agent home; a name that starts with an underscore is never recorded.
- `closed` is `{note, superseded_by | duplicate_of, at}` with the named card existing and different.
- `archived_at` and `followed_up_at` are always present, null meaning not done (a value, not a gap) (R-DL-004).
  There is no silent default, default deadline, applied-default time, or `silent_default` key (Q-P15); an old card with a default applied is migrated as `interim`.

Option references (every `answer --option`, and `--recommend`) resolve in order: trim; strip one prefix (`(b)`, `b)`, `b.`, `b:`, `b-` followed by whitespace or the end, or `option b`; `B-tree` has none); a single ASCII letter, or a prefix that was all of it, is that letter upper-cased, otherwise the text; a letter the card holds names its option; a text equal to one option's text ignoring case and edge whitespace names it (several equal is an error naming them).
A letter the card lacks is a usage error listing the options and never adds one; an unresolved text is refused on `add` and `promote` and on `answer` adds an option.
`answer` adds an option only when `--option-text` comes without `--option`, or `--option` is a text naming no option: it takes the next unused letter (a card with 26 options refuses), its text is `--option-text` or the reference text.
The new option takes the letter after the card's last option id (`A` when it has none) and never fills a gap, the earlier option list goes to `option_history` (oldest first; each entry holds `at`, the option list from before the change, and `given`, the exact `--option` text or the `--option-text` when `--option` was omitted), and a `created` note is recorded with the new id in `to` and the option text in `detail`.
`--option` that resolves with a different `--option-text` is a usage error showing both corrections (an equal text is accepted silently).
`add` and `promote` strip a letter prefix from each `--option` text (`normalized`), then collapse option texts equal ignoring case and whitespace (`dropped`), before counting and resolving `--recommend`.
Free-text switches are the question, `--context`, `--reason`, `--note`, `--evidence`, and `--option-text`; `--option` text is never folded.

## Card Status

Traces To: R-DL-006, R-DL-007

Machine: `states.CARD`; `status` is the only thing that says open or resolved.

- `open`: needs the owner's answer.
- `interim`: an agent acted on its own ruling and the owner has not answered.
  Waits: the owner answers, or the card is withdrawn, superseded, or duplicate.
- `deferred`: put off until `revisit_at`.
  Waits: `revisit_at` passes, after which it is reported due.
- `answered`, `withdrawn`, `superseded`, `duplicate`: final.

Transitions on `status_set`: `open` to any other state except itself; `interim` to `answered`, `withdrawn`, `superseded`, or `duplicate`; `deferred` to `open`, `answered`, `withdrawn`, or `superseded`.
`answered` to `superseded` on `superseded` only (below); a `ruling` card is created `answered` and has this one transition and no other.
`answered` is final with no exit: no command reopens, revises, or clears it, and the `--owner-reopens` switch and answer revisions do not exist (OQ-13).
To change an answer, `add --supersedes LETTER ...` (one or more letters) opens a new card: in one locked write the new card records `supersedes` (a list of letters), each old card moves to `superseded` with `closed.superseded_by` naming the new card and a history entry, and each keeps its answer, evidence, and ruling number.
It refuses the whole command (Q-DL-1), writing nothing, if any named card is not `answered`; an unanswered card is replaced by `close LETTER --superseded-by LETTER`.
`show` shows both links.
A refused change is `transition_refused` (retryable, 10).

Field effects of a transition (Q-AUTOSTATE; each is applied in the same write and reported as a `normalized` note with `step: derived`): `deferred` sets `revisit_at`, and a move out of `deferred` clears it, so `revisit_at` is present exactly while `deferred`.
`interim` sets `interim` (`option`, `reason`, `applied_by`, `at`), and an `answer` that closes it keeps it as audit with its `interim_result`; `answered` sets the answer, evidence, and ruling number; `withdrawn` sets `closed.note` and `closed.at`; `superseded` and `duplicate` set `closed.superseded_by` or `closed.duplicate_of`; every transition appends one history entry.
A request that sets contradictory values in one call (such as `--revisit-at` with a state other than `deferred`) is refused as a usage error.

- Interim ruling: an agent acting on its own ruling moves the card to `interim` with `interim: {option (an option id), reason, applied_by (identity record), at}`; only the owner's answer or `withdrawn`, `superseded`, or `duplicate` closes it, and an answer to a card holding an `interim` carries `interim_result` (`confirms` or `overrides`, else a usage error).
  The monitor never acts on a card's behalf.
- Deferred: carries `revisit_at`; listing hides it until `revisit_at` passes, then lists it as open with `due: true` (computed, never stored); time never moves it.
  An `interim` card is listed as open.
- `archive [LETTER ...]` sets `archived_at` on resolved cards (all resolved without it when no letters; an unresolved card is refused with an error record naming its status, and so is an already archived named card); `followed-up LETTER ...` sets `followed_up_at` and refuses an unresolved card.
- `is_open(card)` and `is_resolved(card)` read only `status`; resolved means `answered`, `withdrawn`, `superseded`, or `duplicate`; fleet tools reach them through `require_skill("decision-log")`; a missing status fails the schema.
- `check LETTER` prints the letter, `status`, and a `result`; an exit 1 with an error record (a missing file, a wrong log, or no work root in strict mode) means the check itself failed, and the caller reports it and never reads it as "no blocker".
  The results are `open` (open, a fresh `interim`, or a not-yet-due `deferred`; exit 0), `deferred_due` (exit 1), `interim_stale` (an `interim` older than the age limit since its last status change; exit 1), `answered` (0), `closed_without_answer` (0), `missing` (error `card_missing`, exit 1).
  Only `answered`, `closed_without_answer`, and `missing` mark a blocker stale; an interim or deferred card reads as open for a blocker ledger.
  The age limit is `--interim-max-age-seconds`, then `DECISION_LOG_INTERIM_MAX_AGE_SECONDS`, default 604800 (OQ-07).

## Commands

Traces To: R-DL-008, R-DL-009

- `init [--title] [--log-id]`.
- `add QUESTION [--type] [--option TEXT ...] [--recommend REF --reason TEXT] [--supersedes LETTER ...] [--owner] [--context] [--blocking] [--level --link --captain] [--session] [--parent] [--follows] [--requester] [--blocks REF ...] [--key] [--at]`: the type defaults to `decision`; a decision needs two or more options plus `--recommend` and `--reason`; a question needs `--owner` and `--context`; `--recommend` and `--reason` go together.
  Output names the letter, the ask label, and `created: true`, or `created: false` with the letter alone when an unresolved card already holds the key or an open card has the same type, question, and options (a retried add).
- `add STATEMENT --type ruling --evidence QUOTE [--evidence-where] [--evidence-when] [--scope TEXT] [--tag TAG ...] [--supersedes LETTER ...] [--key] [--at]` records a ruling card (the positional text is the `statement`); `--evidence` is required and a quote the operator did not say verbatim is not stored by the tool's contract, so a missing or empty quote is a usage error, and `--option`, `--recommend`, `--owner`, `--context`, and `--session` are usage errors on a ruling.
  `--supersedes` replaces earlier rulings or answered cards as the existing chain does.
- `promote LETTER [--option ...] [--recommend --reason]`: keeps letter, session, label, context, owner, options, and recommendation unless replaced (options without `--recommend` drop the old recommendation); the result must be a valid decision; refuses a card already a decision or not open.
- `list`: `cards` of summaries (letter, type, session, ask, owner, status, question, `changed_at`, `revisit_at` and `due` for deferred, `archived` (a boolean), `historical` and `recorded_at` for a historical card, and for an answered card `quote` and `ruling`).
  The list filters are these.
  - `--status` (repeatable; `all`; default `open`, `interim`, and `deferred` once `revisit_at` has passed, or every status with `--ruling`, `--session`, or `--key`).
  - `--due` (only deferred cards whose `revisit_at` has passed).
  - `--archived` and `--not-archived` (filter on `archived_at`).
  - `--key` (only cards holding that key).
  - `--search PATTERN` (the shared matcher: `-e -F -i -s -S -w -x -v -U`, smart case, over question, context, option texts, key, and answer note).
  - `--ruling N` (matches answered-card rulings and direct `ruling` cards alike; a ruling card's summary holds `statement`, `scope`, `tags`, `quote`, and `ruling`).
  - `--type`.
  - `--session` (ask order).
  - `--since` and `--until` (inclusive bounds on `changed_at`, the last history entry's time, unchanged by archiving; each a timestamp, a UTC date (the start of that day for `--since`, its end for `--until`), or a duration such as `24h` read as that long ago; an invalid or out-of-range value is a usage error listing these forms; both combine with every other filter and leave the default statuses unchanged).
  File order otherwise; a sub-question whose parent is listed goes in the parent's `subquestions`.
  `list --status answered --search TEXT` is the lookup to run before asking the operator again.
- `show CITATION` prints the whole card (a letter, `<log-id>:<letter>`, ruling citation, or `--ruling N`).
- `answer LETTER --evidence QUOTE [--evidence-where] [--evidence-when] [--option] [--option-text] [--note] [--by] [--record] [--operator] [--interim-result]`: `answer A B` is read as `--option B`; refuses an answered card (`transition_refused`) and a withdrawn, superseded, or duplicate card; its `result` names the letter, the new status, and the ruling number when one was assigned.
- `close LETTER --reason TEXT [--superseded-by LETTER | --duplicate-of LETTER]` withdraws an unresolved card; `close --key KEY --reason TEXT` closes all holders and cannot combine with the other two; a resolved card is refused.
- `set-status LETTER STATUS [--note] [--option --reason] [--revisit-at]`: the only command for `interim` (needs `--option` and `--reason`, records the caller as `applied_by`), `deferred` (needs `--revisit-at`), and `deferred` back to `open`; finals go through `answer` and `close`.
- `export --session NAME [--format markdown]` (`markdown` is the only format and the default) prints Markdown (no `file` or `log`) titled `Resolved Questions`.
  The intro is ``The questions of session `<name>` in decision log `<log id>`, in the order they were asked.`` Each card has a `###` heading (`####` per sub-question) with its label, in ask order.
  Under each is a list of citation, type, status, follows, question, context, owner, options (recommended marked), the reason, the decision or answer with note, ruling citation, who answered, evidence with where and when, replacement links, and the closing note.
  The output holds lists only, one sentence per line, and a session with no cards is an error.
- `export --rulings [--format markdown]` prints Markdown titled `Rulings` with every ruling, answered-card rulings and direct `ruling` cards together in ruling-number order: citation, statement or question, scope, tags, the decision or answer, the quote with where and when, status, and replacement links.
- Exit codes follow the shared table; only `check` exits 1 for a result.
  Usage errors cover: a question missing `--owner` or `--context`; `--superseded-by` with `--key`; a bad or future timestamp; option-rule violations (two or more options for a decision, 2 to 26 on add, `--recommend` with `--reason`, a recommendation naming an option); an answer with neither `--option` nor `--note` or that would exceed 26 options; an invalid citation, a ruling where a letter is needed or the reverse, and an invalid `--log-id`.
  An unknown letter outside `check` is a `general_error` (exit 1), and a status that does not allow the change is a `transition_refused`; neither is a usage error.
- Synonyms (beyond the shared list): `--log-file` is `--file`; for `add` and `promote`, `--choice` is `--option`, `--why` is `--reason`, `--recommendation` is `--recommend`; `add` also `--asker` is `--requester` and `--replaces` is `--supersedes`.
  For `answer`, `--choice` and `--chosen` are `--option`, `--quote` and `--words` are `--evidence`, `--where` and `--when` are `--evidence-where` and `--evidence-when`, `--comment` is `--note`, `--answered-by` is `--by`, `--ref` is `--record`; for `close`, `--why` is `--reason`, `--replaced-by` is `--superseded-by`, `--same-as` is `--duplicate-of`; for `set-status`, `--when` is `--revisit-at`.
  Letter arguments (folded to uppercase): `LETTER`, `--parent`, `--follows`, `--supersedes`, `--superseded-by`, `--duplicate-of`, each letter of `followed-up` and `archive`.
