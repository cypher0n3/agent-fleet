# Decision Log

## Overview

This specification defines the standalone `decision-log` skill: a command-line tool over one YAML file that holds the decisions an operator owes, open questions (in grill-me sessions or otherwise), and unfixed review findings, as lettered cards.
It keeps the operator decision queue of the [agent fleet specification](agent-fleet.md#operator-decision-queue) outside the `agent-fleet` skill and outside task-management.
Any project or agent can use it; the fleet is one user among others.
It supports grill-me sessions fully: question cards, sessions with sub-questions and follow-ups, answers that a replacement card can supersede, and a Markdown export.

The skill follows the task-management pattern: a thin entry point, `skills/decision-log/scripts/decision_log.py`, over a library package, `decision_log_lib/`, that reads and writes YAML through the shared `yaml_lite` and `schema_lite` packages described in [YAML Lite and Schema Lite](yaml-lite.md#library-location).
The tool needs only the Python 3 standard library and the shared skill `agent-fleet-lib`, which every tool reaches through `require_skill` and whose `locked_file` package provides the [locked writes](yaml-lite.md#locked-file-writes).

Each rule below is a contract that the tests in `.ci_scripts/` check.

## Storage

The decision log is one YAML file.

- `--file PATH` names the file.
- Without `--file`, the environment variable `DECISION_LOG_FILE` names it.
- Without either, inside a fleet work root, the file is the fleet's shared log, `{root}/_data/decisions.yaml` under the work root, where `root` comes from the [fleet configuration](fleet-config.md) and defaults to `agents`.
- Outside a fleet, the file is the per-user log `decision-log/decisions.yaml` under `$XDG_DATA_HOME`, which falls back to `~/.local/share` when the variable is unset or empty, as the XDG Base Directory specification defines.
  The fleet quartermaster keeps its own cards and rulings in this per-user log, never in a fleet's work root.

The fleet configuration is read through the shared reader of [Fleet Configuration and Agent File Layout](fleet-config.md#shared-reader), with the same `--config` flag, `AGENT_FLEET_CONFIG` variable, user-wide file, and precedence, so `root` may come from any of them.
The work root is resolved as [kickoff resolves it](agent-fleet.md#kickoff-ritual):

1. When `AGENT_WORK_ROOT` is set, it is the work root, and it must hold the configured root directory (`agents/` by default); otherwise a command that needs the work root fails rather than fall back, while one whose file `--file` or `DECISION_LOG_FILE` names reads it without checking.
2. Otherwise the work root is the first directory at or above the current directory that the shared [fleet discovery](fleet-config.md#discovery-and-precedence) selects.
3. Otherwise there is no work root, and the per-user log applies.

Strict fleet mode refuses that last step.
With `--strict`, or with `DECISION_LOG_STRICT` set to a non-empty value, a command that finds no work root refuses with the error code `no_work_root` and the exit reason `general_error` (1) instead of using the per-user log.
`--file` and `DECISION_LOG_FILE` still name the file in strict mode.
The fleet-monitor daemon and fleet agents run in strict mode, so a missing work root is an error to report, never a silent write to a private log.

The tool never uses an ad-hoc dot directory; any per-user location it needs comes from the XDG base directories with their standard fallbacks.
The lock file sits beside the log, as [Concurrency](#concurrency) describes, so it needs no per-user location of its own, and the tool keeps no cache.

`init` creates the log's parent directories when they are missing.
Every command prints the resolved path of the file it used, so a caller can see which log it read or changed.

The file has the header fields `schema` and `kind`, with the kind `agent-fleet-decision-log`, and then these keys, in this order, as [Decision Log File](file-formats-decision-log.md#file-layout) defines:

- `meta`: a mapping with `id`, the log's identifier, an optional `title`, the `created` and `updated` times of the file, and `last_ruling`, the highest ruling number assigned so far, starting at `0`.
- `cards`: the one list of every card, oldest first.

A card enters `cards` when it is added and stays there for the life of the file.
Archiving sets the card's `archived_at` field and moves nothing, so no card is filed in a section that disagrees with its status (R-STATE-051).
A resolved card with no `archived_at` is the signal that its staleness scan has not yet run.
A file in the old format, with `open` and `answered` sections and no header, is refused as [Old-Format Refusal](old-format-refusal.md) says, and the `agent-fleet-migrate` skill rewrites it.

Comments and layout in the file survive every write, because the tool reads and writes through `yaml_lite`.
The file is changed only through mutating commands; a hand edit that breaks the schema is repaired where [Tool-Maintained File Repair](file-repair.md) allows it, and otherwise makes every command refuse until it is fixed.
The read commands `list`, `show`, `check`, and `export` use the shared helper's in-memory dry-run view and leave the source file unchanged.

### Log Identifiers

Each log has an identifier, set once at `init`, so cards and rulings can be cited across logs.

- An identifier is lowercase ASCII letters, digits, `.`, `_`, and `-`, starting with a letter or digit.
- `init --log-id ID` sets it.
- Without `--log-id`, the per-user log takes `quartermaster`.
  Any other log takes the fleet name from `FLEET_MONITOR_FLEET` when set, otherwise the work root's folder name when a work root resolves, and otherwise the name of the folder holding the file.
  A derived name is lowercased, each run of characters outside the allowed set becomes `-`, and leading and trailing `-`, `.`, and `_` are stripped; an empty result is an error that asks for `--log-id`.
- A card is cited as `<log-id>:<letter>`, such as `alpha:C`, and a ruling as `<log-id>:<number>`, such as `alpha:12`.

Every command's output names the log's identifier as `log`.

## Card Schema

A card is a mapping with these keys, written in this order:

- `letter`: the card's identifier, one or more uppercase ASCII letters.
- `type`: `decision`, `question`, or `note`; see [Card Types](#card-types).
- `key`: an optional idempotency key, a non-empty string; see [Idempotency Keys](#idempotency-keys).
- `session`: optional; the name of the grill-me session the card belongs to; see [Sessions](#sessions).
- `ask`: present exactly when `session` is; the card's place in the session's ask sequence, such as `Q7` or `Q7a`.
- `parent`: optional; the letter of the session card this sub-question belongs to.
- `follows`: optional; the letter of the card this one follows up.
- `question`: what needs deciding or answering, with enough context to answer without reading anything else.
- `context`: what the answerer needs to know; required on a question and optional on a decision.
- `owner`: who answers: `operator`, an agent's `name@fleet` address, or `research`; required on a question and optional on a decision.
- `options`: one to 26 choices, each a mapping with an `id` and a `text`; `add` and `promote` still require two or more, and only an [answer that adds an option](#option-references) can leave a card with one.
- `option_history`: optional; a list, oldest first, of mappings that each hold `at`, the timestamp of the change, `options`, the card's option list before an answer added an option, and `given`, the exact `--option` value that caused the change, or the `--option-text` value when the answer gave no `--option`.
- `recommendation`: a mapping with `option`, the `id` of the recommended choice, and `reason`, one sentence of reasoning.
- `blocking`: a boolean, false by default, true for a card that blocks work; and for a note card `note`, the record of `level`, `link`, and `captain` (see [Types and Blocking](file-formats-decision-log.md#types-and-blocking)).
- `status`: one of the seven card states `open`, `interim`, `deferred`, `answered`, `withdrawn`, `superseded`, and `duplicate`; see [Decision Card](state-machines-decision-log.md#decision-card).
- `history`, `interim`, `revisit_at`, `archived_at`, `followed_up_at`, and `supersedes`: the fields of [Card Fields](file-formats-decision-log.md#card-fields).
- `requester`: optional; the `name@fleet` address of who opened the card, such as `captain@demo` or `fleet-monitor@demo`.
- `blocks`: optional; a list of typed references to the work this card blocks, as [Typed References](file-formats.md#typed-references) shapes them, with `type` from the closed list `card_ref_types` (`card`, `issue`, `pull_request`, `task`, and `url`) of [Card References](file-formats-decision-log.md#card-references), such as task-management tasks.
- `created`: the timestamp the card was added; for a historical card, the past time given with `--at`; see [Historical Cards](#historical-cards).
- `historical`: optional, `true` only on a card added with `--at`.
- `recorded_at`: present exactly when `historical` is, the timestamp the card was really added.
- `answer`: present only when `status` is `answered`; see [Answers](#answers).
- `closed`: present only when `status` is `withdrawn`, `superseded`, or `duplicate`; see [Closing a Card](#closing-a-card).

Every stored timestamp is in the host's local offset, to the second, in the form `2026-12-11T10:00:00-05:00` (R-FMT-014).

### Card Types

A `decision` is a choice the operator owes.
It needs `options` and a `recommendation`, and every answer it holds is an operator ruling with a ruling number.

A `question` is anything asked of the operator, of an agent, or of research, in a grill-me session or otherwise, and also any review finding left unfixed by the change that found it.
It needs `owner` and `context`, and it may carry `options` and a `recommendation`.
A recommendation needs options and names one of them.
A question's answer takes a ruling number only when the answer is the operator's; see [Rulings](#rulings).
`promote` turns an open question into a decision.

A `note` is an agent's note to the operator, shown to the operator and answered or closed like any card, with no options.

Both types share one file, one lock, one letter sequence, one log identifier, and the same `check` exit codes, and either can be cited as a blocker.

### Sessions

A session groups the cards of one grill-me session under a name, in the order they were asked.

- `add --session NAME` puts a card in a session and gives it the next ask label, `Q1`, `Q2`, and so on, one more than the highest number in the session.
- `add --parent LETTER` makes a sub-question of a top-level session card; it joins the parent's session and takes the parent's label with the next lowercase letter, `Q7a`, `Q7b`, and so on, up to 26 sub-questions.
  A sub-question cannot have sub-questions of its own, and a `--session` given with `--parent` must name the parent's session.
- `add --follows LETTER` records that a card follows up an earlier one; inside a session the follow-up still takes the next top-level label.
- A card's ask label never changes.
- A session's ask order sorts by number, then by sub-question letter, so `Q7` comes before `Q7a`, and `Q7a` before `Q8`, whatever the order of the cards in the file.

### Letters

The tool assigns a card's letter; a caller never chooses one.

- Letters run `A` to `Z`, then `AA`, `AB`, and so on, in the order of spreadsheet columns.
- A new card takes the letter after the highest letter in the file, so the first card is `A`.
- A letter is never reused within a file, because cards are never deleted and archived cards keep their letters.
- A letter is unique across the file; a file with a repeated letter fails validation.

A letter on its own names a card for the life of the file, which is what lets a blocker ledger cite it.

### Rulings

An operator ruling is an answer given by the operator, and its `answer` mapping carries a ruling number so the ruling can be cited.

- Every answer to a decision is an operator ruling.
- An answer to a question is an operator ruling only when `answer --operator` states that the evidence quotes the operator; any other answer to a question, such as one from research or an agent, carries no ruling number.
- `answer` assigns, to each operator ruling, the number `meta.last_ruling + 1` and stores it back in `meta.last_ruling` in the same write.
- Numbers are assigned in the order answers are recorded, are never reused, and never change, including when the card is archived.
- Only operator rulings hold a ruling number; withdrawn and superseded cards and answers that are not the operator's do not consume one.
- A superseded answered card keeps its answer and its ruling number, and the replacement card takes a new number when its answer is an operator ruling.
- Ruling numbers are unique across the file, and none exceeds `meta.last_ruling`.

When a project keeps a separate record repository, the ruling is also committed there, and the answer's optional `record` field cites that record, such as a commit or a file path and entry number.

### Evidence

A ruling stands on the operator's own words, and the tool relies on the agent recording it to quote them properly, not on any technical gate.

- `answer` requires `--evidence QUOTE`, the source's words quoted verbatim (the operator's, for a ruling), and records `--evidence-where TYPE:REF`, where they were given, such as a session or a channel, and `--evidence-when TIMESTAMP`, when they were given.
  `--evidence-when` is normalised to the local-offset timestamp form, and a `--evidence-when` more than 5 minutes after the current time is refused, since evidence cannot postdate its recording.
  `--evidence-where` takes the pair `TYPE:REF`, with the type from `session`, `pane`, `channel`, `file`, and `url`, and a bare text is a usage error that lists the types (see [Evidence](file-formats-decision-log.md#evidence)).
  `--evidence-where` and `--evidence-when` are defaulted when omitted, and the accepted timestamp forms are those of [Tolerant CLI](cli-tolerance.md#tool-sections).
- The agent recording a ruling is responsible for exact quoting and accurate evidence.
- A ruling without a verbatim quote of the operator is not an operator ruling, whatever the card says.

The tool also records who recorded the answer, as audit information only; it gates nothing.
`recorded_by.pane` is always present: `HERDR_PANE_ID` when set, and otherwise null (see [Evidence](file-formats-decision-log.md#evidence)).
`recorded_by.agent` is the agent's `name@fleet` address when the current directory is inside an agent home, a standalone or lane peer folder resolved through [folder identity](fleet-config.md#inferring-the-agent-from-the-working-directory) and matched to the `agents` map, and is left out otherwise.

### Options

Each option's `id` is an uppercase letter assigned in order, `A` for the first `--option`, `B` for the second, and so on.
The recommendation names one of the card's option IDs.

### Option References

An option reference is a value that names one option: `answer --option` and `--recommend` of `add` and `promote` take one.
The same rules apply to every such place, and each fix is reported as a note record, as [Tolerant CLI](cli-tolerance.md#golden-rule) requires.
A command that takes a card letter, such as `close --superseded-by`, does not name an option, so these rules do not apply to it.

A reference is resolved in this order:

1. Trim it.
   Strip one leading prefix, which is one ASCII letter written as `(b)`, with or without whitespace after it, as `b` followed by `)`, `.`, `:`, or `-` and then whitespace or the end, or as the word `option` and whitespace before it, such as `option b` or `Option B)`.
   `B-tree` has no prefix, and `(b)foo` has the prefix `(b)`.
2. When the value is a single ASCII letter, or the prefix was all of it, the reference is that letter, upper-cased.
   Otherwise it is the text after the prefix.
3. A letter that an option of the card holds names that option.
4. A text is compared with each option's text, ignoring case and surrounding whitespace, and names the option whose text equals it.
   Only an equal text names an option, so `node` does not name `Use node`, `no` does not name `Use node`, and a near miss such as `Postgress 15` or `Postgres 16` against `Postgres 15` names none.
   When it equals several options, the reference is an error that names them.
5. A letter that no option of the card holds is an error on `add`, `promote`, and `answer` alike: a usage error that lists the card's options, such as `options are A (x1), B (y1)`, and whose example uses the first option's letter.
   A letter never adds an option and never skips ahead to the next unused letter.
6. A text that step 4 left unresolved names no option.
   `add` and `promote` refuse it with the same usage error as step 5.
   `answer` adds an option, as below.

`answer` adds an option only in two cases, since the evidence shows the operator chose something new: `--option-text` is given without `--option`, or `--option` is a text, not a letter, that names no option.

- The new option's ID is the next unused letter, the letter after the card's last option ID, or `A` on a card with none.
  A card that already holds 26 options refuses the answer.
- The option's text is `--option-text` when given, otherwise the text after the prefix of the reference.
- The card's option list from before is appended to `option_history`, with the exact `--option` value as `given`, or the `--option-text` value when there is no `--option`, in the same write as the answer.
- The answer's `option` is the resolved or added option ID.

`add` and `promote` strip a letter prefix, in the form of step 1, from each `--option` text with a note record of code `normalized`, whatever letter it names.
They then collapse option texts equal ignoring case and whitespace into the first, with a note record of code `dropped`, before counting options and resolving `--recommend`.

When `--option` resolves to an existing option and `--option-text` is also given, a text equal to that option's text, ignoring case and surrounding whitespace, is accepted without a line.
Any other text is ambiguous between answering the existing option and adding a new one, so it is a usage error that names the option and its text and shows both corrections: `--option` alone, and `--option-text` alone.

Each fix is reported in one of these forms:

- a reference that is not exactly the ID it names: a `normalized` note with `from` the given reference and `to` the ID.
- an added option: a `created` note with the ID in `to` and the text in `detail`.
- a stripped prefix on `add` or `promote`: a `normalized` note with `from` the given text and `to` the text without the prefix.
- a collapsed option text: a `dropped` note with `from` the given text and `to` the text it collapsed into.

### Answers

An `answer` mapping holds:

- `option`: optional; the chosen option ID.
- `note`: optional; free text, such as an answer that picks no listed option or adds a condition.
- `by`: optional; the `name@fleet` address of who answered.
- `ruling`: the ruling number, present only on an operator ruling; see [Rulings](#rulings).
- `record`: optional; a reference to the ruling in an external record repository.
- `evidence`: a mapping with `quote`, `where`, and `when`; see [Evidence](#evidence).
- `recorded_by`: a mapping with `pane` and an optional `agent`; see [Evidence](#evidence).
- `at`: the time the answer was recorded.
- `interim_result`: `confirms` or `overrides`, required exactly when the card holds an `interim` mapping (R-STATE-049).

An answer holds at least one of `option` and `note`, and an `option` must be one of the card's options, which an [added option](#option-references) is.

### Replacing an Answered Card

An answered card is final, so no command revises or reopens it (R-STATE-024).
To change an answer, the caller adds a new card with `add --supersedes LETTER ...`, naming each answered card it replaces; the switch takes one or more letters, repeated or listed.
In the same locked write, the new card records `supersedes` as the list of those letters, each old card moves from `answered` to `superseded` with `closed.superseded_by` naming the new card, and a history entry on each old card records the change.
The old card keeps its `answer`, its evidence, and its ruling number, and the new card takes its own ruling number when its answer is an operator ruling.
`--supersedes` refuses the whole command, writing nothing, when any named card is not `answered`; an unanswered card is replaced with `close --superseded-by` instead.
`show` prints a superseded card with its `closed` mapping and a replacement card with its `supersedes` list, and each names the other.

### Closing a Card

A `closed` mapping holds:

- `note`: why the card closed without an answer, or why it was replaced.
- `superseded_by`: present only when `status` is `superseded`; the letter of the card that replaces this one, which must exist in the file.
- `duplicate_of`: present only when `status` is `duplicate`; the letter of the card that already asks the same thing, which must exist in the file.
- `at`: the time the card closed.

### Historical Cards

Traces To: R-FLEET-240

`add --at TIMESTAMP` moves a card kept elsewhere into the log at the time it was really opened, matching the work log's [Historical Entries](work-log.md#historical-entries).
It is for backfill only, and the switch's help says so.

- The value, and the refusal of a future time, are those of [Past Times](cli-tolerance.md#past-times).
- `created` is the time given, and the card holds `historical: true` and `recorded_at`, the current time.
- The card takes the next letter and goes at the end of `cards`, whatever its date, and no existing card changes.
- `show` prints `historical` and `recorded_at` as stored, a `list` summary holds both, and `export` prints a `Historical: dated <created>, recorded <recorded_at>` line.
- Its answer needs no other switch: `answer` takes `--evidence-when` for the time the words were given, and its `at` stays the time it was recorded.

### Idempotency Keys

A key lets an automated requester open a card once and close it later without tracking the letter.

- At most one unresolved card may hold a given key.
- `add --key KEY` with an unresolved card already holding that key changes nothing and reports the existing card.
- A key on a resolved card does not block a new card with the same key, so a condition that clears and recurs opens a fresh card.
- `close --key KEY` closes every unresolved card holding the key.
- `add` without `--key` follows [Retried Commands](cli-tolerance.md#retried-commands), which return an open card that already holds the same request.

The fleet-monitor daemon's `stuck_input` card uses the key `stuck-input:<captain>:<first 12 hex of the draft hash>`, where the draft hash is the SHA-256 of the visible screen lines, since herdr does not expose the draft text, so it opens one card per stuck draft and closes that card itself once the captain's input box is empty, as the [fleet-monitor daemon](agent-fleet.md#fleet-monitor-daemon) requires.

## Commands

Every command accepts `--file PATH`, `--config PATH`, `--fleet NAME`, and `--strict`, before or after the command name.
`--fleet NAME` is the fleet name, taken as R-FLEET-218 says, and `--strict` is the boolean switch of [Storage](#storage); the two are independent.
The switch synonyms, case-insensitive letters and enumerated values, and derived defaults of every command are those of [Tolerant CLI](cli-tolerance.md#tool-sections).
Wherever a command takes a letter, it also takes a citation `<log-id>:<letter>`; wherever it takes a ruling number, it also takes `<log-id>:<number>`.
A citation naming another log's identifier is an error.
A command that changes the file validates the result before writing it and writes nothing when validation fails.

### `init`

`init [--title TEXT] [--log-id ID]` creates the file and any missing parent directories, with the header, `meta` holding the log identifier and `last_ruling: 0`, and an empty `cards` list.
It fails when the file already exists; it checks that while holding the lock, so two concurrent `init` runs create the file once.

### `add`

`add QUESTION [--type decision|question|note] [--option TEXT ...] [--recommend OPTION --reason TEXT] [--supersedes LETTER ...]` opens a card; the type defaults to `decision`.

- A decision needs `--option` at least twice, `--recommend`, and `--reason`.
- A question needs `--owner NAME` and `--context TEXT`, and may take options and a recommendation.
- `--option` is repeated once per choice, and a card with options has between two and 26.
- `--recommend` takes an [option reference](#option-references) to one of the card's options, and `--recommend` and `--reason` go together.
- `--supersedes LETTER ...` replaces one or more answered cards as [Replacing an Answered Card](#replacing-an-answered-card) says.
- `--blocking` marks a card that blocks work, and a note card, `--type note`, takes `--level`, `--link`, and `--captain` for its `note` fields.
- `--owner NAME` and `--context TEXT` are optional on a decision.
- `--session NAME`, `--parent LETTER`, and `--follows LETTER` place the card; see [Sessions](#sessions).
- `--requester ADDRESS`, `--blocks REF ...`, and `--key KEY` are optional, with `--blocks` taking typed references whose type is in `card_ref_types`.
- `--at TIMESTAMP` backdates the card; see [Historical Cards](#historical-cards).

The output names the card's letter, its `ask` label when the new card is in a session, and whether it was created, as `created: true`, or already open under the same key or as the same retried request, as `created: false`, in which case it names only the letter.

### `promote`

`promote LETTER [--option TEXT ...] [--recommend OPTION --reason TEXT]` turns an open question into a decision.
The card keeps its letter, session, ask label, context, and owner; it keeps its options and recommendation unless the flags replace them, and options given without `--recommend` drop the old recommendation.
The result must hold everything a decision needs, or nothing is written.
`promote` refuses a card that is already a decision or is not open.

### `list`

`list` prints a mapping whose `cards` key holds a summary of each matching card, an empty list when none match: its letter, type, session, ask label, and owner when set, status, question, `changed_at`, `revisit_at` and `due` for a deferred card, and `archived` as a boolean.

- `--status STATUS` filters by status and may be repeated; the default is every unresolved status, `open`, `interim`, and `deferred`, with a deferred card left out until its `revisit_at` has passed (R-STATE-071), or every status when `--ruling`, `--session`, or `--key` is given, and `all` matches every status.
- `--due` keeps only deferred cards whose `revisit_at` has passed, and `--archived` and `--not-archived` filter on `archived_at`.
- `--key KEY` keeps only cards holding that key.
- `--search PATTERN` keeps only cards whose question, context, option texts, key, or answer note match the pattern, read as [R-FLEET-244](../requirements/fleet-search-requirements.md#r-fleet-244-one-rg-style-matcher) and [The Matcher](fleet-search.md#the-matcher) read it, with `-e`, `-F`, `-i`, `-s`, `-S`, `-w`, `-x`, `-v`, and `-U`; a pattern with no capital letter ignores case.
  `list --status answered --search TEXT` is the lookup of recorded rulings to run before asking the operator again.
- `--ruling N` keeps only the card holding ruling number `N`, given as a number or a citation.
- `--type TYPE` keeps only decisions or only questions.
- `--session NAME` keeps only the session's cards and lists them in ask order.
- `--since WHEN` and `--until WHEN` keep only cards whose `changed_at` falls within the bounds, inclusive; they combine with every other filter and leave the default statuses unchanged (R-FLEET-121 in [Agent Fleet Coordination Requirements](../requirements/agent-fleet-requirements.md#r-fleet-121-decision-log-change-date-filters)).
  `changed_at` is the `at` time of the card's last `history` entry; archiving does not change it, so archived cards still match.
  WHEN is a timestamp in any form the shared timestamp parser accepts, a UTC date `YYYY-MM-DD` (the start of the day for `--since` and its end for `--until`), or a duration such as `24h`, read as that long ago; an invalid or out-of-range value is a usage error that lists these forms.

An answered card's summary also carries, as `quote`, its evidence quote, and its `ruling` number when it has one.

Without `--session`, cards are listed in file order.
A sub-question whose parent is also listed appears in the parent's `subquestions` list instead of at the top level.

### `show`

`show CITATION` prints the whole card.
The citation is a letter, `<log-id>:<letter>`, or a ruling citation `<log-id>:<number>`; `show --ruling N` also selects the card holding ruling number `N`.

### `answer`

`answer LETTER --evidence QUOTE [--evidence-where TYPE:REF] [--evidence-when TIMESTAMP] [--option OPTION] [--option-text TEXT] [--note TEXT] [--by ADDRESS] [--record REF] [--operator] [--interim-result confirms|overrides]` records the answer with its evidence and recorder, assigns a ruling number to an operator ruling, and sets the status to `answered`.
`--operator` states that the evidence quotes the operator; it makes a question's answer a ruling, and a decision's answer is a ruling with or without it.
`--interim-result` is required when the card holds an `interim` mapping (R-STATE-049), and a card is never answered twice, because `answered` is final (see [Replacing an Answered Card](#replacing-an-answered-card)).
`answer` declares `--option` as its `stray_switch`, so the example of `answer A B` is `answer A --option B`, as [Usage Errors](cli-tolerance.md#usage-errors) orders.
The `result` record names the letter, the status, and the ruling number when one was assigned.
It needs `--option` or `--note`, resolves `--option` as an [option reference](#option-references) and adds the option when none matches, adds an option with the next letter, with a `created` note, when `--option-text` comes without `--option`, refuses an answered card with the error code `transition_refused`, and refuses a withdrawn, superseded, or duplicate card.

### `close`

`close LETTER --reason TEXT` withdraws an unresolved card, setting its status to `withdrawn`, with the reason as `closed.note`.
With `--superseded-by LETTER`, the status is `superseded` instead, and the replacing card must exist and differ from the closed one; with `--duplicate-of LETTER`, the status is `duplicate`, and the card it names must exist and differ from the closed one.
`close --key KEY --reason TEXT` closes every unresolved card holding the key, and closing none is a success, so a requester can repeat it safely.
`close` refuses a resolved card, and `--superseded-by` and `--duplicate-of` cannot be combined with `--key`.

### `archive`

`archive [LETTER ...]` sets `archived_at` on resolved cards and moves nothing.
Without letters it archives every resolved card that has no `archived_at`; with letters it archives those cards and refuses any that is unresolved or already archived.
`followed-up LETTER ...` sets `followed_up_at` on resolved cards, and refuses an unresolved card (R-STATE-051).

### `set-status`

`set-status LETTER STATUS [--note TEXT] [--option OPTION --reason TEXT] [--revisit-at TIMESTAMP]` is the one command for the `status_set` transitions that no other command makes (R-STATE-024).
It moves a card to `interim`, with `--option` and `--reason` required and the caller recorded as `interim.applied_by`, or to `deferred`, with `--revisit-at` required, or back from `deferred` to `open`.
It appends one history entry, refuses a change that [Decision Card](state-machines-decision-log.md#decision-card) does not allow with the error code `transition_refused`, and takes the final statuses through `answer` and `close`.

### `export`

`export --session NAME [--format markdown]` prints the session as a Markdown section titled `Resolved Questions`, ready to paste into the document the session refines; `markdown` is the only format and the default.

- An intro sentence follows the title: ``The questions of session `<name>` in decision log `<log id>`, in the order they were asked.``
- Each card gets a heading with its ask label, `###` for a top-level card and `####` for a sub-question, in ask order.
- Under each heading, a list gives the card's citation, type, and status, the card it follows up, the question, context, owner, options with the recommended one marked, the recommendation's reason, the decision or answer with its note, ruling citation, who answered, and the quoted evidence with where and when it was given, the card that replaces it or that it replaces, and the note of a closed card.
- The output uses lists, never tables, and puts each sentence of a text on its own line, so it passes the repository's Markdown lint when written to a `.md` file.
- A session with no cards is an error.

Unlike every other command, `export` prints Markdown, not YAML, and does not start with `file` and `log`.

### `check`

`check LETTER` reports the card's resolution, for a blocker ledger, as [Check Result](state-machines-decision-log.md#check-result) defines.
It prints the letter, the card's `status`, and a `result` code from the closed list `open`, `deferred_due`, `interim_stale`, `answered`, `closed_without_answer`, and `missing`.
It exits `0` for a result that needs no attention (`open`, `answered`, `closed_without_answer`), and `1` for `deferred_due`, `interim_stale`, and `card_missing`.
Only the `answered`, `closed_without_answer`, and `missing` results mark a blocker stale, and an exit `1` with an error record, such as a missing file, a wrong log, or no work root in strict mode, means the check itself failed; the caller reports it as an error and never reads it as "no blocker".

### Exit Codes

Every command exits with a reason of the shared [exit-code table](output-contracts.md#exit-codes), and the error record's `code` names the finer cause.
It exits `0` on success.
It exits `1` (`general_error`) on an error: a missing or invalid file, no work root in strict mode, a citation for another log, an unknown letter outside `check`, or a failed write.
It exits `2` (`usage_error`) on a usage error, which also prints a corrected example command as [Tolerant CLI](cli-tolerance.md#usage-errors) defines.
A refused state change is the error code `transition_refused` with `refused_retryable` (10) when a corrected call can succeed, and a lock that stayed held past its timeout exits `lock_held` (12).
A file in the old format exits `old_format` (11), and a missing sibling skill exits `missing_skill` (13).
Only `check` exits `1` for a result and not an error.

## Output

Every command except `export` prints one YAML document on standard output, as [Output Contracts](output-contracts.md#the-output-document) defines, with a `summary`, `result` and `items` as the command needs them, and `notes`.
The document starts with `file`, the resolved path of the log, and `log`, its identifier.
A failed command adds the `error` record, and on a terminal one line `Error: <message>` ends with `exit <code> (<reason>)` on standard error.
A repair of a hand-edited log is a note record in the document, as [Tool-Maintained File Repair](file-repair.md) defines.
The Markdown of `export` is the one document that command prints, and it carries no `file` and `log` keys.

## Concurrency

Every write goes through the shared [locked file writes](yaml-lite.md#locked-file-writes).

- Every command that changes the file, `init` included, holds the exclusive lock on the sidecar of the log's resolved path from before it reads the file until after the rename, so two writers never lose each other's changes and letters and ruling numbers are never reused.
- A second writer waits for the lock, then reads the file the first writer left.
- Where `flock` is unavailable, as on Windows, the lock is an exclusively created sidecar with a stale timeout, so the guarantee holds there too.
- A writer that cannot take the lock within the timeout refuses with the exit reason `lock_held` (12) and changes nothing.
- The new content is synced to disk in a temporary file, renamed over the log, and the directory is synced, so a crash leaves the old log or the new one, never a partial one.

Readers take no lock: `list`, `show`, and `check` read whichever whole file the last rename left.

## Validation Schema

`skills/decision-log/assets/decision-log-schema.yaml` is the schema for the file, in the YAML schema form, within the [schema subset](yaml-lite.md#schema-subset).
The subset has no `minItems` or `maxItems`, so the schema leaves the option count to the tool's own checks below.
It checks the shape and types of the file and of every card.

The tool checks what the schema subset cannot express:

- Letters are unique across the file.
- A card holds both `historical` and `recorded_at`, or neither.
- Ruling numbers are unique, and none exceeds `meta.last_ruling`.
- At most one open card holds each key.
- A card's `answer` appears only when it is answered or was answered before it was superseded, and `closed` only when it is withdrawn, superseded, or duplicate.
- A decision holds options, a recommendation, and a ruling number on every answer; a question holds an owner and context.
- A card's `status` equals its last `history` entry, and each letter in `supersedes` names a card whose `closed.superseded_by` is this card, and each `closed.superseded_by` names a card whose `supersedes` lists the other.
- A card holds an ask label exactly when it is in a session, a `parent` names a top-level card of the same session, and `follows` names a card in the file.
- A card with `archived_at` is resolved.
- A card with options has between 1 and 26.
- The recommendation and every answer name option IDs the card has.
- Each `option_history` entry holds a list of options that is a prefix of the card's current options.

## Traceability

The skill implements these parts of the agent fleet specification and requirements.

- [Operator Decision Queue](agent-fleet.md#operator-decision-queue)
- [Fleet Monitor Daemon](agent-fleet.md#fleet-monitor-daemon)
- [Kickoff Ritual](agent-fleet.md#kickoff-ritual)
- [Fleet Configuration and Agent File Layout](fleet-config.md)
- [R-FLEET-074: Decision Log Follows the Layout](../requirements/agent-fleet-requirements.md#r-fleet-074-decision-log-follows-the-layout)
- [R-FLEET-075: Agent Identity Follows the Layout](../requirements/agent-fleet-requirements.md#r-fleet-075-agent-identity-follows-the-layout)
- Operator Rulings
- [Tolerant CLI](cli-tolerance.md)
- [R-FLEET-085: Clear Intent Is Fixed and Reported](../requirements/agent-fleet-requirements.md#r-fleet-085-clear-intent-is-fixed-and-reported)
- [R-FLEET-086: Answers Resolve and Add Options](../requirements/agent-fleet-requirements.md#r-fleet-086-answers-resolve-and-add-options)
- [R-FLEET-087: Option Input Is Cleaned](../requirements/agent-fleet-requirements.md#r-fleet-087-option-input-is-cleaned)
- [R-FLEET-089: Escaped Line Breaks Are Read as Line Breaks](../requirements/agent-fleet-requirements.md#r-fleet-089-escaped-line-breaks-are-read-as-line-breaks)
- [R-FLEET-091: Retried Adds Return the Existing Item](../requirements/agent-fleet-requirements.md#r-fleet-091-retried-adds-return-the-existing-item)
- [R-FLEET-094: Hand-Edited Tool Files Are Repaired](../requirements/agent-fleet-requirements.md#r-fleet-094-hand-edited-tool-files-are-repaired)
- [R-FLEET-240: Backdated Decision Cards](../requirements/agent-fleet-requirements.md#r-fleet-240-backdated-decision-cards)
- [R-FLEET-011: Operator Decision Queue](../requirements/agent-fleet-requirements.md#r-fleet-011-operator-decision-queue)
- [R-FLEET-035: Peer Messages Are Not Approval](../requirements/agent-fleet-requirements.md#r-fleet-035-peer-messages-are-not-approval)
- [Decision Card](state-machines-decision-log.md#decision-card), with R-STATE-023, R-STATE-024, R-STATE-048 to R-STATE-052, R-STATE-071, and R-STATE-072
- [Decision Log File](file-formats-decision-log.md)
