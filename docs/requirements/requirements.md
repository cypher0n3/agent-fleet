# Requirements

## Overview

This file states what the agent fleet suite must do.
The suite is the skills `agent-fleet`, `herdr`, `decision-log`, `work-log`, and `task-management`, the shared skill `agent-fleet-lib`, and the pi plugin.
The [specifications](../specs/README.md) say how.
Each requirement is one list item with one `SHALL` or `SHALL NOT` statement, and each is traced from a section of a specification.
Ruling ids in parentheses (for example `OQ-12` or `Q-REG`) are the owner's rulings that the text carries.
Skill migration (including moving a fleet folder from an old path) belongs to `agent-fleet-migrate`, and skills sync belongs to dotagents.

## Library Requirements

- R-LIB-001: The suite SHALL live in one repository that installs as an external skill source, with its shared code in one skill, `agent-fleet-lib`, held once in the source.
- R-LIB-002: Each tool SHALL find its sibling skills from its own location and SHALL report a missing sibling skill as `skill_missing` (exit 13).
- R-LIB-003: Skill names SHALL stay the same, and requirements and specifications SHALL move with the skills.
- R-LIB-004: The repository SHALL NOT hold private hosts, repositories, agent names, user paths, or secrets, and private patterns SHALL be kept outside it.
- R-LIB-005: The shipped tools SHALL use only the Python standard library (3.11, Linux and macOS) with no compiled parts, and SHALL run offline; tooling that only CI and development run MAY use other packages.
- R-LIB-006: One gate (`just ci`) SHALL run lint, the private-detail scan, tests with 100 percent coverage, and the traceability check, with no lint suppressions, and every requirement SHALL have a test.
- R-LIB-010: Every tool-maintained file SHALL name its `schema` and `kind` from a closed list, and its schema SHALL ship with the format.
- R-LIB-011: Formats SHALL change only as the specifications list, and only the new formats SHALL be read and written; an old format SHALL be refused with a named fix.
- R-LIB-012: Every stored moment SHALL use one date-and-time form, SHALL be stored once, and SHALL be read from fields, never from ids or file names.
- R-LIB-013: Addresses SHALL use one stored form (`name@fleet`), counters SHALL be declared, derived fields SHALL be absent, short agent-only data SHALL be NDJSON, and typed references SHALL be records.
- R-LIB-014: An id SHALL be a prefix letter and a lowercase hex counter in digit pairs, never reused (`T-` task, `D-` decision card, `U-` ruling, `W-` work-log entry restarting each day, `M-` saved message), and a citation SHALL name its scope where the id is not unique alone: `<log-id>:D-<hex>`, `<log-id>:U-<hex>`, `<date>:W-<hex>` (Q-ID-PREFIXES).
- R-LIB-015: `kind` SHALL name only a file format, except herdr's own `kind` for an agent program, and every other category field, switch, and word SHALL be `type` (Q-KIND-TYPE).
- R-LIB-020: Standard output SHALL be one YAML document by default in every tool except `herdr_send.py` (R-SEND-022), with results as records, lists holding only items, and JSON printed only when asked with `--json` (Q-SEED).
- R-LIB-021: Every field SHALL have one type, and errors, remedies, notes, and outcomes SHALL be records with codes, with a command to run given as its argument list.
- R-LIB-022: No program SHALL read meaning from prose, and service log lines and check reports SHALL be records or documents.
- R-LIB-023: Lists SHALL be short by default with everything on request, problems SHALL come first with fine items counted, the summary SHALL be a field, and large output SHALL be saved to a file and announced as a record.
- R-LIB-024: Exit codes SHALL come from one published table, with one meaning per code across the suite.
- R-LIB-030: Switches SHALL be position-independent, each tool SHALL have a closed synonym table, and switch prefixes SHALL NOT be expanded.
- R-LIB-031: Letters and enum values SHALL be case-insensitive.
- R-LIB-032: Derivable values SHALL be defaulted with a reported note, and the common timestamp forms SHALL be accepted.
- R-LIB-033: A usage error SHALL show a corrected example, and an ambiguity SHALL stay an error.
- R-LIB-034: A clear intent SHALL be fixed and reported, escaped line breaks SHALL be read as line breaks, and event text SHALL be folded to one line.
- R-LIB-035: A tool SHALL accept a document as input, validate a whole batch first, run it in order, stop at the first failure, and give one result per batch, reading piped input only from a pipe or file.
- R-LIB-036: The shared parser SHALL accept word-order swaps and singular or plural forms of every switch and a shared synonym list, SHALL name only the canonical switch in help, SHALL refuse an alias that matches two switches as ambiguous, and SHALL give did-you-mean candidates for anything else (Q-ALIAS), seeded with the owner's list (Q-SEED).
- R-LIB-040: A hand-edited tool-maintained file SHALL be repaired only by deterministic rules, with a copy made first, each repair naming its step, and ambiguous content SHALL never be guessed.
- R-LIB-041: Old formats SHALL be refused with the fix named, told apart from damage by schema and kind, without hiding the rest of the file set or stopping a long-running tool.
- R-LIB-050: The YAML subset reader and writer SHALL preserve comments and key order and SHALL reject anything outside the subset.
- R-LIB-051: A schema subset validator SHALL check every fleet schema.
- R-LIB-052: The YAML code SHALL be the only YAML code in the suite.
- R-LIB-053: Every write to a shared file SHALL take the shared lock and replace the file atomically, and readers SHALL NOT wait.
- R-LIB-054: Every YAML file that a tool writes SHALL start with a comment that tells AI agents not to edit the file directly and names the skill and script to use instead, a tool that writes a file without the comment SHALL add it once and keep everything else in the file, and a YAML file that no tool writes SHALL NOT receive it.
- R-LIB-060: Every state machine SHALL have closed state and transition sets, one owning module, one stored state field, named refusals, and a published table that matches the code.
- R-LIB-061: A watched seat SHALL have one normalized state (`working`, `ready`, `blocked`, `unknown`) with the cause kept.
- R-LIB-062: A grant SHALL have one stored status (`granted`, `started`, `expired`, `revoked`).
- R-LIB-063: State SHALL NOT be rebuilt from a log, and counters and times SHALL NOT be states.
- R-LIB-064: A long-running tool SHALL pick up changes to its policy and configuration files without a restart, SHALL validate the whole new content and apply it as one generation, SHALL keep the last good generation and report the error on an invalid file, and SHALL report restart-only settings as pending.
- R-LIB-066: One intended action SHALL be one tool call: a tool SHALL resolve what it can (aliases, implied state changes, derivable values, oversized input) and SHALL refuse only a real contradiction or an integrity risk.
- R-LIB-067: A tool SHALL derive every value the environment provides (caller, fleet, pane, session, work root) and SHALL NOT take a switch for it, and a value it cannot derive SHALL give an error naming the environment variable to set.
- R-LIB-068: Each skill SHALL live in its own top-level folder, and the test suite SHALL live in its own repository attached as a `tests/` submodule that CI requires and checks out, and that a plain clone, a pull, or an install never fetches.
- R-LIB-070: Each file format SHALL be defined once, as a development-time model from which its schema is generated, and the gate SHALL fail when a committed schema differs from its model.
- R-LIB-071: Each public function of the library and the tools SHALL state its preconditions and postconditions as contracts that need no extra package at run time, and the gate SHALL check them with a symbolic checker.
- R-LIB-065: A tool with a state machine SHALL apply a requested transition together with the field changes it implies, SHALL report each as a note, and SHALL still refuse a request that sets contradictory values (Q-AUTOSTATE).

## Safe Send Requirements

- R-SEND-001: A send SHALL NOT type over unsubmitted text and SHALL refuse when the input box cannot be verified.
- R-SEND-002: Input-frame chrome SHALL be matched by shape, and unknown chrome SHALL be refused, not guessed.
- R-SEND-003: A top rule SHALL be matched by its width, an empty box SHALL be exactly one line, and placeholders SHALL be matched exactly.
- R-SEND-004: Each profile SHALL be pinned by a captured fixture, and the pasted-rule gap SHALL be documented.
- R-SEND-005: A send SHALL try three tiers in order, each only after the one before refused for a profile or detection reason.
- R-SEND-006: A working target SHALL be steered through its kind profile, and every send SHALL report how it steered.
- R-SEND-007: A second Enter SHALL be pressed only when confirmed, and a queued follow-up, or a dialog that a kind's profile names, SHALL refuse the send.
- R-SEND-008: A failed send SHALL never be resent, and a repeated identical prompt within the window SHALL NOT be saved or sent twice.
- R-SEND-009: A refused send SHALL be saved and delivered in the background, oldest first.
- R-SEND-010: A sender SHALL be a name from a closed set of forms, with reserved names (`fleet-monitor`, `operator*`) refused.
- R-SEND-011: Every message SHALL carry the standard header unless it is one slash command or one shell command.
- R-SEND-012: A long message SHALL be delivered in the same call, as a file in the inbox of the recipient's verified home (never one derived from the sender's workspace) with a pointer, or as ordered parts to the same target.
- R-SEND-013: Every send SHALL end in one outcome with one meaning per exit code and a closed set of reasons, and the report SHALL say what to do.
- R-SEND-014: A dead message SHALL NOT be a target error and SHALL say whether delivery was attempted.
- R-SEND-015: A saved message SHALL have a life cycle with a stored state.
- R-SEND-016: The caller check SHALL prevent mistakes and SHALL NOT be a security boundary.
- R-SEND-017: Saved senders SHALL be stored as names, and the deliverer SHALL be a detached background process.
- R-SEND-018: A `name@fleet` target and a caller's fleet SHALL be resolved by the herdr workspace `label`.
- R-SEND-019: A profile MAY name a signal a pasted rule cannot fake, and a top rule without that signal SHALL be refused when the profile names one.
- R-SEND-020: A repeated frame or chrome refusal on an idle pane SHALL raise a `profile_drift` warning after `send.profile_drift_seconds`, SHALL notify the captain or operator before the message expires, and SHALL be cleared by a later successful send.
- R-SEND-021: The `herdr` skill and `herdr_send.py` SHALL name an agent program only by herdr's `kind` (`--kind`), with the `agent-fleet` skill the one place that maps a harness to its kind (Q-HERDR-DRIFT).
- R-SEND-022: `herdr_send.py` SHALL print one JSON line by default, as herdr does, and YAML when asked with `--yaml` (Q-HERDR-DRIFT).
- R-SEND-023: A send through herdr's own prompt command or the raw fallback SHALL put the text and Enter in one step, and every send SHALL re-read the pane state once after Enter, and when a prompt is then open SHALL report `unconfirmed` instead of `sent`, SHALL NOT resend, answer the prompt, or send another key, and SHALL say the text may have been entered there (Q-SAFE-SEND, Q-POST-SEND-CHECK).
- R-SEND-024: A slash command SHALL be sent on its own, one command per send.
- R-SEND-025: A send SHALL find its target by agent name across every herdr workspace the fleet lists, and SHALL rely on herdr keeping live agent names unique, with no duplicate-name check of its own.
- R-SEND-026: Retired; the number is not reused.
- R-SEND-027: A send to a bare lane name SHALL be refused before any herdr call.
- R-SEND-028: A send that types or pastes the text itself SHALL read the input box back before pressing Enter and SHALL NOT press Enter when the box does not hold the text sent.
- R-SEND-029: When the read-back is incomplete, a send SHALL clear the box with the kind's clear key when the kind has one and SHALL report `not_sent` naming the cause.
- R-SEND-030: A kind that takes a paste SHALL receive the text as one bracketed paste submitted by one Enter, and line breaks inside the paste SHALL NOT submit.
- R-SEND-031: A send SHALL NOT let the text close its own bracketed paste early.
- R-SEND-032: `--no-header` SHALL also accept exactly one line that starts with the shell prefix of the target's kind.
- R-SEND-033: `--shell TEXT` SHALL send one shell command and SHALL add the kind's shell prefix when the text has none.
- R-SEND-034: A shell send SHALL report that it is a host shell command that runs outside the agent's sandbox.
- R-SEND-035: A message with the standard header SHALL NOT start with a slash or a shell prefix.

## Decision Log Requirements

- R-DL-001: A decision log SHALL be one file of cards at a fixed default path, with a documented search order.
- R-DL-002: Each card SHALL be recorded by the caller that the shared caller rule resolves, and the tool SHALL NOT take a switch for it.
- R-DL-003: A card SHALL hold an id (`D-` and a lowercase hex counter in digit pairs, never reused, Q-HEX-FORM, Q-ID-PREFIXES), question, options, recommendation, status, and evidence.
- R-DL-004: A silent default SHALL NOT be stored, and archive SHALL be a dated field.
- R-DL-006: A card status SHALL be a state machine with interim, deferred, and answered cards distinguished and a check that tells resolutions apart.
- R-DL-007: A check SHALL flag overdue cards, and backdated cards SHALL be refused except as documented.
- R-DL-008: The decision log SHALL provide commands to add, answer, check, list, close, and defer cards.
- R-DL-010: The decision log SHALL record a standing operator ruling directly as a `ruling` card with its statement, optional scope, verbatim operator quote, and optional tags, given a ruling id from the ruling counter (`U-` and a lowercase hex counter in digit pairs, cited `<log-id>:U-<hex>`, Q-HEX-FORM, Q-ID-PREFIXES) and changed only by supersession, and SHALL show answered-card rulings and direct rulings together.
- R-DL-009: The decision log SHALL be the sole record of operator provenance, and no work product SHALL cite it.
- R-DL-011: A card MAY name the card it came out of (`follows`), and a card with a non-empty `blocks` list of typed item or scope references SHALL be blocking.
- R-DL-012: The decision log SHALL let `answer --revise` correct a recorded answer's quote, time, or option letter for the same decision, keeping the replaced values in the card's `revisions`, and SHALL change a decision only by supersession (Q-REVISE).

## Work Log Requirements

- R-WL-001: The work log SHALL record what agents did, append-only, readable by people and agents.
- R-WL-002: The work log SHALL be one file per day under one root and SHALL be safe for shared use.
- R-WL-003: Entries SHALL have stable identifiers, and forced deletes SHALL be refused unless forced.
- R-WL-004: A root SHALL have one IANA time zone, the user's home zone, stored in its root file and never following the host, with historical backfill marked.
- R-WL-005: An entry SHALL hold a title, body, and appends, with fields not repeated in day files.
- R-WL-006: An entry SHALL have an id (`W-` and a lowercase hex counter in digit pairs, restarting each day) and SHALL be addressable as `YYYY-MM-DD@CODE:W-<hex>` (Q-ID-PREFIXES).
- R-WL-007: The work log SHALL provide commands to add, append, list, show, export, and set the time zone.
- R-WL-008: Search SHALL use the shared matcher.
- R-WL-009: The skill SHALL instruct agents on what to log and how to add history (Q-WL-3).
- R-WL-010: A redact command SHALL be a dry run unless forced, and a forced redaction SHALL replace only the matching text and keep the entry and its time.
- R-WL-011: Every work-log list, show, and export result SHALL state the log zone, a write from a host in another zone SHALL say that days follow the log zone, and a time SHALL be shown converted to the reader's zone only when that zone differs from the stored time's.

## Task Management Requirements

- R-TASK-001: The task tool SHALL provide the file, task, and subtask commands with documented exit codes.
- R-TASK-002: Writers SHALL take turns with a lock timeout, readers SHALL NOT wait, and every change SHALL be confirmed.
- R-TASK-003: `init` SHALL create an empty file and SHALL NOT overwrite one, and a missing file SHALL be named, and SHALL accept an optional `--title` for the file title.
- R-TASK-004: A malformed structure SHALL be refused on load, the schema and dependencies SHALL be checked on load, every write SHALL be validated first, and comments and layout SHALL be kept.
- R-TASK-005: Task ids SHALL be generated, or imported with `--id` from an existing id, unique, and renamable to a free id with references updated.
- R-TASK-006: Subtasks SHALL have an existing parent, a move SHALL never create a loop, removal SHALL need recursion for subtasks and drop dependencies, and clean SHALL remove done tasks and report each.
- R-TASK-007: Assignee, priority, due date, and text fields SHALL be edited, cleared, and matched to their type by rule.
- R-TASK-008: List fields (tags, repos) SHALL be edited without duplicates or empty lists, and no-change SHALL be reported.
- R-TASK-009: Status SHALL be a state machine with completion stamp rules and shortcuts.
- R-TASK-010: A blocked reason SHALL set blocked and SHALL be removed on unblock.
- R-TASK-011: Backdated tasks and status changes SHALL be accepted only as documented.
- R-TASK-012: A task SHALL be claimed under lock, a claim SHALL be derived from the status history and SHALL exist only while the task is in progress, only the claimant or its captain SHALL release it (a claimant with no captain releases its own), and a captain SHALL release a dead peer's claim.
- R-TASK-013: A task SHALL hold typed refs from a closed type list, repaired by rule, and ref input forms SHALL be accepted.
- R-TASK-014: Trackers, board settings, user settings, and a config command SHALL be provided, with ref inheritance.
- R-TASK-015: Listing SHALL show open tasks by default, with filters, order, ready filter, search, and refs rollup.
- R-TASK-016: Dry run SHALL write nothing and report the change, and output SHALL follow the other tools.
- R-TASK-017: `todos update` SHALL append or prepend text to a description with a blank line between the old and new text, SHALL set the description when none exists, and SHALL refuse the combination with `--description` (Q-DESC, Q-DESC-2).
- R-TASK-018: `todos.py update` SHALL accept `--reason TEXT`, which sets `blocked_reason` when the target status is `blocked` and `reason` when it is `cancelled`, so a task is blocked or cancelled in one call, and SHALL refuse `--reason` for any other target status.
- R-TASK-019: `todos.py list` SHALL accept `unassigned` as an assignee type and list the tasks with no assignee.
- R-TASK-020: A task's priority SHALL be an integer from 0 to 9, lower is higher, and 0 SHALL mean do this now (Q-DISPATCH-TOOL).
- R-TASK-021: A task SHALL be assignable to a lane as well as to an agent, and any peer of the lane SHALL be able to claim it (Q-DISPATCH-STOPGAP).
- R-TASK-022: Task ids SHALL be generated as `T-` and a lowercase hex counter in digit pairs, starting at `01`, widening a pair at a time, never reused, and drawn for tasks and subtasks from one counter per file; subtask ids SHALL be flat and stable, and `list` and `show` SHALL print each task's computed path (Q-HEX-FORM, Q-ID-PREFIXES, Q-SUBTASK-IDS).
- R-TASK-023: An agent SHALL set a task's `directed_by` (the source of the user's words: verbatim text, where, when) only when it can quote the user (Q-OWNER-DIRECTED).
- R-TASK-024: A task id given with `add --id` or `update --new-id` SHALL hold at most five words, a longer one SHALL be cut after its fifth word and the cut SHALL be reported as a note, and the cut SHALL NOT be an error.

## Agent Fleet Requirements

- R-FLEET-001: The fleet SHALL coordinate through files and herdr read live, with no status mirror, one source of truth per concern, and per-agent homes.
- R-FLEET-002: The skill SHALL cover the complete fleet lifecycle with the quality standards of the suite.
- R-FLEET-003: Fleet messages SHALL follow one content-placement rule, inline when short and an inbox file with a pointer when long, and SHALL NOT truncate content.
- R-FLEET-004: Work dispatch SHALL send the task as a plain `TASK:` prompt, or as a goal when asked (R-DISP-009), and every brief SHALL require report-back.
- R-FLEET-005: A kickoff script SHALL be run at the start of every task and after compaction.
- R-FLEET-006: A multi-repo fleet SHALL declare its checkouts, name repositories on every task, and land lands-together tasks under their gates.
- R-FLEET-007: A fleet search SHALL cover decision logs, work logs, boards, and inboxes with ranked hits.
- R-FLEET-008: A fleet SHALL be renamed by one resumable command with checks first and by-hand steps listed.
- R-FLEET-009: Each failure class SHALL map to one mechanism, and the known limits SHALL be documented.
- R-FLEET-010: A fleet search SHALL print one YAML document.
- R-FLEET-011: Kickoff SHALL print its sections in one fixed order.
- R-FLEET-012: The fleet rename's running-agent check SHALL count the fleet's listed workspaces and every worker workspace of its captains, and SHALL refuse, changing nothing, when the workspace list cannot be read or two captains claim one workspace.
- R-MAIL-001: One tool SHALL send, list, read, drain, and delete inbox messages.
- R-MAIL-002: Agent names SHALL ignore case, only agents SHALL have inboxes, and missing inbox paths of an existing agent home SHALL be created.
- R-MAIL-003: Messages SHALL say who and when, reading SHALL NOT destroy, and there SHALL be one sending path.
- R-MAIL-004: A reply SHALL carry the id of the message it answers, set with the send switch `--in-reply-to ID`.
- R-MAIL-005: A mail send SHALL also send the recipient a safe-send notice, skipped for an envoy recipient unless the sender passes `--notify-envoy` (Q-ENVOY-NOTIFY).
- R-MAIL-006: No tool or daemon SHALL move, remove, or tidy an inbox file; only agents SHALL move items from an inbox to `read/`, by read, drain, or delete.
- R-SETUP-001: A read-only setup check SHALL report every area and drive one setup session.
- R-SETUP-002: The check SHALL cover the listed areas, scope seats to the fleet, and report an error summary.
- R-SETUP-003: Setup SHALL ask for agent names and roles, one question at a time, record answers in the configuration, and compare policy captain names with the agents map.
- R-SETUP-004: The setup check SHALL ask whether to install the optional `agent-relaunch` command into `~/.local/bin` and SHALL remember a refusal (Q-RELAUNCH).
- R-SETUP-005: The setup check SHALL print one YAML document.
- R-SETUP-006: Setup SHALL give the `agents/` folder the standard `.gitignore` template's entries, adding any missing entry as a safe fix.
- R-SETUP-007: The setup check SHALL confirm that the plugin named by a harness definition's `goal.requires` is installed by running its `goal.probe`, and SHALL report it `unverified`, not failed, when the definition has no probe (Q-GOAL-DISPATCH, Q-GOAL-PROBE).

## Configuration Requirements

- R-CFG-001: Configuration SHALL live under one XDG folder with one file per area, and each fleet SHALL have its own folder.
- R-CFG-002: The configuration file SHALL have a schema that every tool validates first, with unknown keys refused.
- R-CFG-003: Agent homes SHALL be laid out at fixed paths and inboxes by a template with closed placeholders.
- R-CFG-004: Names SHALL match case-insensitively, and case collisions SHALL be refused.
- R-CFG-005: Agent identity SHALL follow the working directory and layout, with discovery by layout and no inference from names; a folder whose name starts with an underscore is never an agent folder, and such a name is never recorded as the agent in a decision-log answer.
- R-CFG-006: One file SHALL be selected whole by a fixed precedence, with the work root and fleet name discovered by rule.
- R-CFG-007: Agents SHALL live in their own homes, with lane folders, free names, and an instruction order.
- R-CFG-008: Peers in a lane SHALL stay distinct, and a lane SHALL match its folder.
- R-CFG-009: Known agents SHALL get inbox folders created in their existing homes by one shared helper.
- R-CFG-010: The agents map SHALL record intended setup only, with a closed key set.
- R-CFG-011: Detected agents SHALL be recorded as temporary agents and SHALL NOT be written to the map.
- R-CFG-012: Launch and relaunch commands SHALL be generated from the entry and harness, never stored.
- R-CFG-013: Each harness SHALL be defined as data only in the shipped harness definitions, a definition SHALL ship only once its live check passes, and a harness with no definition SHALL NOT start.
- R-CFG-014: The agent tool SHALL provide launch, relaunch, stop, temp, check, and entry commands, run only by permitted callers.
- R-CFG-015: Relaunch SHALL continue the session by default, with a clean relaunch starting a fresh session and a quit line read behind a shell prompt prefix.
- R-CFG-016: The agent check SHALL compare the map with live agents and SHALL report unmapped folders.
- R-CFG-017: A trust switch SHALL prove trust on the main checkout before granting trust for a new home.
- R-CFG-018: A relaunch SHALL move the session to the configured home with checks before the exit, and SHALL copy memory where the harness keeps it.
- R-CFG-019: An agent SHALL be renamed by one command that plans and checks everything first.
- R-CFG-020: A user SHALL be able to type `! agent-relaunch`, with no arguments or prompts, in any named herdr agent pane, in a fleet or not, and get the same agent back with a clean context, its model and reasoning level kept, started detached, with one line printed before the quit and, on failure, a shell prompt and the reason (Q-RELAUNCH, Q-RELAUNCH-intent).
- R-CFG-021: The agent tool SHALL let an agent relaunch itself, and no other action on itself (Q-RELAUNCH).
- R-CFG-022: Each harness definition SHALL record where to read the current model and the one reasoning level, confirmed by its live check, and every supported harness SHALL run `! cmd` (Q-RELAUNCH, Q-RELAUNCH-bang).
- R-CFG-023: Converting an agent to a lane SHALL accept `--add N` to add peers, SHALL NOT write the lane's shared `AGENTS.md`, and SHALL change nothing on a repeat.
- R-CFG-024: The tool SHALL read a seat's subagents read-only from the harness's own records for a harness with a defined reader, and every other harness SHALL report subagents as `unknown`.
- R-CFG-025: Only `entry add`, `entry rename`, `entry lane`, and the setup repair SHALL create an agent home; every other tool SHALL resolve folders from the configuration and refuse retryably when a home is missing (Q-MAIL-FIX-ORDER).
- R-CFG-026: One `fleets.yaml` at a stable XDG-backed location SHALL point to the folder of each fleet and SHALL hold nothing else, so every fleet's files are discovered from it.
- R-CFG-027: A fleet's folder SHALL hold its authored, reviewed files (configuration, policy, and the board, decision log, and work log), SHALL be tracked in a meta repository unless the user opts out, and SHALL hold no run-time state; machine state, lock files, and backup files SHALL live under the XDG state folder, never in a tracked location.
- R-CFG-028: One `paths` block of the fleet configuration SHALL repoint any standard path, and no other file SHALL hold a path setting for them.
- R-CFG-029: The fleet configuration SHALL hold one `host_load` block with `work_hours_max_working` (unset means no limit), `heavy_run_lock`, and `min_free_gb` (unset means no floor) (Q-HOST-LOAD-NAMES).
- R-CFG-030: The agents folder SHALL be set by `paths.agents`, and the configuration SHALL hold no top-level `root` key (Q-MONITOR-MISC).
- R-CFG-031: Each harness definition SHALL name the kind herdr knows the harness by (`herdr_kind`, default the harness name) (Q-HERDR-DRIFT).
- R-CFG-032: A harness definition MAY hold a `goal` record with the `command` placed before a task sent as a goal and the plugin it `requires`, and a `probe` command that lists installed plugins (Q-GOAL-DISPATCH, Q-GOAL-PROBE).
- R-CFG-033: A harness definition MAY hold `model_command` and `effort_command`, slash-command templates that change a running seat's model and effort, and each SHALL start with `/` and contain its placeholder (`{model}` or `{effort}`).
- R-CFG-034: A fleet's configuration SHALL accept an optional `workspaces` key of one herdr workspace label or a nonempty list of labels, and a fleet that sets none SHALL use the one workspace labeled with its name.
- R-CFG-035: Setup and the agent check SHALL find a seat by name across every listed workspace and SHALL register detected agents from every listed workspace.
- R-CFG-036: A label of an explicit `workspaces` list that no herdr workspace carries SHALL be skipped with a note while the labels that resolve still register, and the default label SHALL stay silent.
- R-CFG-037: Setup and the agent check SHALL refuse with a usage error (exit 2) that names the workspaces, and write nothing, when a detected name is found in two listed workspaces, ephemeral names included.

## Monitor Requirements

- R-MON-001: One daemon and one policy tool SHALL run the fleet monitor, instanced by fleet.
- R-MON-002: The policy tool SHALL be the one validating writer, validated at write, start, and reload, and removed keys SHALL make a policy an old format.
  Removing a policy key the policy does not hold SHALL change nothing and succeed.
- R-MON-003: The hang watch SHALL track agents by name with a pane-id fallback and SHALL take its seats from fleet membership (every non-fleet-role seat with an agent entry, and every seat holding an in-progress claim), with no watch list.
- R-MON-004: Seats SHALL be watched by the daemon's seat-watch feature, and the stale branches and worktrees of each repository SHALL be listed by its hygiene feature.
- R-MON-005: A captain wake SHALL pass fixed preconditions in a fixed order.
- R-MON-006: The wake reasons SHALL be work pending, routine duties, stall, and blocked, with routine duties sent at once even to a busy captain and never skipped.
- R-MON-007: A stuck draft SHALL open an operator card and SHALL NOT be a wake reason.
- R-MON-008: Every wake SHALL have a unique id and a rendered body with inert evidence.
- R-MON-009: A wake SHALL be delivered inline or as a file, and every send outcome SHALL be handled by its report fields.
- R-MON-010: The daemon SHALL log every tick and classify every failure as skip, backoff, or config-fatal.
- R-MON-011: A wake SHALL end "no action" only after the wake procedure, and the evergreen pool SHALL be kept.
- R-MON-012: Captains and the quartermaster SHALL never end a wake idle, and the rule SHALL have one home.
- R-MON-013: The daemon SHALL check each delivered wake's outcome by evidence and escalate misses by a ladder.
- R-MON-014: A missing or hung captain SHALL set one degraded condition per episode, log it, and send one urgent notification.
- R-MON-015: A captain SHALL be found by a fixed lookup order with a fallback.
- R-MON-016: Seat names SHALL be restored when a seat loses its name.
- R-MON-017: The hierarchy and role resolution SHALL be explicit and optional, and the quartermaster SHALL be the first live agent of the policy's ordered `quartermasters` list, else the admiral, else the captain.
- R-MON-018: The quartermaster duties SHALL run as daemon features whose results the quartermaster only reads.
- R-MON-019: Peer messages SHALL NOT be approval, and operator-only actions SHALL NOT be taken by an agent.
- R-MON-020: Quartermaster tools and state SHALL be single-writer and durable.
- R-MON-021: The monitor state file SHALL have a schema with one owner per key and explicit states.
- R-MON-022: Degraded states, logs, and board writes SHALL be recorded and reported.
- R-MON-023: The daemon SHALL report its liveness to the service manager, which restarts a hung or crashed daemon, SHALL log such a restart to the system log, and SHALL alert the operator on an unreachable herdr.
- R-MON-024: Urgent problems and agent notes SHALL send desktop notifications with real detail where a desktop is detected.
- R-MON-025: The notional gate SHALL be the only authority that opens a notional cloud seat.
- R-MON-026: A setup guide SHALL install the one daemon unit by manual steps.
- R-MON-027: The daemon SHALL apply policy and configuration changes at the next tick without a restart, SHALL keep the last good policy and report the error on an invalid edit, and SHALL report restart-only settings as pending.
- R-MON-028: The working-agent count SHALL include each seat's running and waiting subagents, read read-only from the harness's own records, and SHALL be `unknown`, never 0, when they cannot be read; running subagents SHALL count for the gate, alarm, outcome check, lane use, and refusing a seat start at the lane limit, and waiting ones only for the gate, alarm, and outcome check until `subagents.waiting_seconds` (default 7200) passes.
- R-MON-030: All background work of a fleet SHALL run in one service as features with no switches: budget features SHALL run when the policy declares pools, hygiene and seat watch SHALL always run in a fleet policy, and budget watching and the pace check-in SHALL each have their own timer.
- R-MON-029: A captain wake SHALL list a seat that ends or idles past the stall limit (`stall.seconds`) while it holds an `in_progress` claim, with the task id.
- R-MON-031: The daemon SHALL run every check on one wake timer (`wake_delay_minutes`) and send a wake only when a check finds something the captain, quartermaster, or admiral must be woken for, SHALL limit how often a captain is woken by `prompting.cooldown_seconds` alone, and SHALL add a routine-duties wake every `regular_duties_minutes`.
- R-MON-032: Urgent and FYI notifications SHALL fire by channel (`urgent_notes`, `fyi_notes`, `monitor_desktop`, `push`) according to the fleet-wide `quiet_hours` and `work_hours` windows and the `notify.fire` map, holding a blocked note until a window allows it and dropping a blocked desktop notification or push, and `notify.fire` SHALL list no channel for `quiet_hours` by default, so urgent and FYI notes are held there (Q-FIRE-DEFAULTS, Q-FYI-NOTES).
- R-MON-033: The daemon SHALL hold new dispatch, and heavy runs where specified, while the host is under memory pressure, SHALL never stop running work, and SHALL report the hold to the captain after it lasts 30 minutes.
- R-MON-034: During the policy's `work_hours` a fleet SHALL be treated as full at `host_load.work_hours_max_working` working agents, and the limit SHALL lift outside `work_hours`.
- R-MON-035: During `work_hours` at most one heavy test run SHALL run at a time on a host whose fleet configuration sets `host_load.heavy_run_lock`.
- R-MON-036: Anything that needs a user response SHALL go to the decision log as a question; every other alert SHALL go to the system log, with an urgent notification, a captain wake, or neither as specified, and the daemon SHALL write its history only to the system log.
- R-MON-037: A policy SHALL accept `prepend` and `append` wake text, global and per recipient (captain, quartermaster, admiral), with the global text outermost.
- R-MON-038: Every alert SHALL have one level, emergency, urgent, or FYI, and an emergency SHALL fire on the channels of `notify.emergency` (`monitor_desktop` and `push`, both by default, none turning emergency notifications off) in every window, bypassing `notify.fire` (Q-EMERGENCY-LIST, Q-EMERGENCY-MAP).
- R-MON-039: A budget breach, the monitor daemon down, herdr unreachable for one outcome window, and each detectable crash or system error that the specification lists as an emergency SHALL be emergencies (Q-EMERGENCY-LIST).
- R-MON-040: The detectable system errors SHALL have the emergency, urgent, or FYI level that the specification gives each (Q-SYSTEM-ERRORS).
- R-MON-041: The quartermaster SHALL receive every emergency and every urgent host-health alert (Q-SYSTEM-ERRORS).
- R-MON-042: The `notifier_missing` condition SHALL be raised at daemon start when the notification command is not found, and `notifier_failing` after two failed sends in a row (Q-LAST-UNRULED).
- R-MON-043: The service manager SHALL report a crashed monitor daemon as an emergency: on Linux when systemd gives up restarting it, and on macOS when a separate heartbeat check finds its heartbeat stale by more than two tick intervals (Q-DAEMON-DOWN).
- R-MON-044: Emergencies SHALL have no rate limit, and each emergency episode SHALL fire once when it starts and once when it clears (Q-EMERGENCY-RATE).
- R-MON-045: When no `urgent_push` is set, setup SHALL offer the recommended push setups of the skill's reference and help the user test one, and a push command in the policy SHALL contain no token, webhook URL, or password (Q-PUSH-SETUPS, Q-PUSH-SETUP-LIST).
- R-MON-046: The daemon SHALL set `FLEET_ALERT_LEVEL` to `emergency` or `urgent` in the environment of the single `urgent_push` command, so the command can map the level to the service's priority (Q-PUSH-LEVEL).
- R-MON-047: The quartermaster SHALL change a running seat's model or effort with the harness definition's `model_command` or `effort_command`, sent as one slash command, between turns, and SHALL read the pane to confirm that it took effect.
- R-MON-048: A captain's `workspace_label`, `worker_workspace_id`, and `worker_workspace_label` SHALL each take a list, and a single value SHALL still load as a list of one.
- R-MON-049: A captain's worker workspaces SHALL be every listed id plus every listed label that resolves, and captain lookup, hang watch, seat watch, and the backend, budget, note-sender, and fleet rename views SHALL all use that one set.
- R-MON-050: A duplicate captain name, or a worker workspace claimed by two captains, SHALL be an error for the captains it names only, and the daemon, the other captains, and seat watch SHALL keep running.
  A conflicted captain SHALL skip its no-idle and missing-captain checks.
- R-MON-051: A `workspace_label` or `worker_workspace_label` that no herdr workspace carries SHALL be skipped with a note, and the captain's other workspaces SHALL keep working.
- R-MON-052: A workspace list that cannot be read SHALL degrade with a note or refuse, and no view SHALL count fewer workers silently; a seat-start chooser with no warning channel SHALL refuse.
- R-MON-053: Seat watch SHALL reconcile its seats when its workspace map changes.

## Dispatch Requirements

- R-DISP-001: One dispatch command taking a task and a target, a seat or a lane written `+<lane>`, SHALL be the only way a captain hands out work (Q-DISPATCH-TOOL).
- R-DISP-002: Dispatch SHALL check together that the task is pending with its dependencies met, that the target is a live worker seat or a lane with peers in the fleet, the working count against `host_load.work_hours_max_working` during work hours, the memory-pressure hold, the heavy-run lock for a heavy run, the backend lanes, and the budget gate of the seat's pool.
- R-DISP-003: When every check passes and the target is idle, dispatch SHALL start the task for the target and send it through safe send in one step.
- R-DISP-004: Dispatch SHALL queue the task and SHALL NOT refuse it when a limit holds, and SHALL refuse a usage error.
- R-DISP-005: The queue SHALL be a state machine kept in state and not in a tracked file, and each queued item SHALL name its target when queued (Q-QUEUE-MATCH).
- R-DISP-006: When a target is idle and every limit allows, the daemon SHALL send that target's queued item with the lowest priority number, oldest first within a priority, and a lane item SHALL go to an idle peer of the lane (Q-QUEUE-MATCH).
- R-DISP-007: Owner-directed work, a task that holds `directed_by`, SHALL bypass the memory-pressure hold and the budget gate and no other dispatch check, and priority 0 work SHALL be sent first (Q-OWNER-DIRECTED, Q-DISPATCH-BYPASS).
- R-DISP-008: A work-pending wake SHALL report `fleet full: N queued` in place of prompting more dispatch, and work running on a seat with no dispatched task SHALL be flagged `undispatched_work` in the captain's wake.
- R-DISP-009: Dispatch with `--goal` SHALL send the task whole, line breaks kept and without a header, as the harness's goal command and the task text when the harness has a `goal` record, and otherwise SHALL send the plain `TASK:` prompt with a `goal_unsupported` note (Q-GOAL-DISPATCH).

## Budget Requirements

- R-BUD-001: One tool SHALL record, read, pace, and enforce the budget of each usage pool.
- R-BUD-002: Pools SHALL be declared once in the quartermaster's policy, with a budget-only policy for a host with no fleet.
- R-BUD-003: A pool SHALL record its members, models, and flags, and whether it is coordination only SHALL be derived from its members.
- R-BUD-004: Budget rules SHALL live in one append-only record store with expiry shown and targets above 100 supported only with the user's words.
- R-BUD-005: A record SHALL carry the operator's words as its source.
- R-BUD-006: Only an agent of the policy's `quartermasters` list (else the admiral, else the captain) or the operator SHALL record, with money pools the operator's.
- R-BUD-007: Writing records SHALL follow the grant guard and the tolerant-input rules.
- R-BUD-008: A pool's window SHALL carry the vendor's reset, with drift and early reset detected.
- R-BUD-009: A stale or unknown meter SHALL be loud, never zero.
  The first such run of a day, and the first run that recovers, SHALL each be reported to the quartermaster as one budget alert.
- R-BUD-010: A meter command SHALL be limited to an allowlist and SHALL be reported down only after repeated failures.
- R-BUD-011: Day lines SHALL rebase at midnight and follow waking hours, and a target MAY be due before the reset.
- R-BUD-012: Projections SHALL respect the meter's step.
- R-BUD-013: A check-in SHALL report every pool and every active record.
- R-BUD-014: A watch SHALL alert once per window or day through the one note sender, keep no delivery book, and be comparable by dry run.
- R-BUD-015: A stop SHALL reach the captain of every working member seat and the quartermaster, and a stopped worker SHALL finish its unit.
- R-BUD-016: Jumps, floors, spills, resets, and unused shares SHALL be alerted or recorded as specified.
- R-BUD-017: A failed tick SHALL keep an outage open, and a pool without a running watch SHALL be reported.
- R-BUD-018: The gate SHALL honor holds, grants, and allowed models.
- R-BUD-019: Burn tracking SHALL pause while a task is blocked (OQ-17g).
- R-BUD-020: A seat start SHALL honor holds and allowed models.
- R-BUD-021: Cost hints SHALL be shown when a seat is offered.
- R-BUD-022: A free reset SHALL be planned by the user: the quartermaster SHALL get an early notice with a proposed plan, a `reset_plan` record SHALL hold the plan, pace SHALL follow it until a reading shows the reset used, and the window the meter then reports SHALL be the window in force.
- R-BUD-023: A percent pool SHALL warn the quartermaster with an urgent note once per window when it reaches 99 percent or its high projection reaches 100 before the reset, and again at 100 percent, and nothing SHALL stop work automatically.
- R-BUD-024: Budget alerts SHALL have these levels: `breach` an emergency; `near_full`, `full`, and `reset_overdue` urgent; every other alert, `reset_available` included, FYI; `reset_used` SHALL be an internal marker plus a system-log line (Q-BUDGET-KINDS).
- R-BUD-025: A budget breach SHALL be usage past the allowed budget for the window, past 100 percent of a percent pool's window beyond authorized overage or past an amount pool's cap, and SHALL NOT be usage past the pace line (Q-FIRE-DEFAULTS).
- R-BUD-026: The budget watch SHALL print each distinct audience note once across ticks.
- R-BND-001: One host-wide registry SHALL list local and cloud backends with notes.
- R-BND-002: Lane limits SHALL carry a ruling, and an agent allocation SHALL be enforced at seat start.
- R-BND-003: The backend of an agent SHALL come from its entry, and local versus cloud SHALL be decided in one function.
- R-BND-004: An agent allocation SHALL be enforced at seat start and an agent with several backends SHALL be balanced.
- R-BND-005: The operator MAY override allocation, and each override SHALL be recorded.
- R-BND-006: Seats with no entry SHALL be counted by harness, and temporary agents SHALL be recorded.
- R-BND-007: Readings SHALL be honest, with unknown values never shown as zero.
- R-BND-008: Dispatch wakes SHALL carry a backend section, with limits first and full fleets holding low-work wakes.
- R-BND-009: One tool SHALL manage the registry and show a cross-fleet capacity view.
- R-BND-010: Only an agent of the policy's `quartermasters` list (else the admiral, else the captain) or the operator SHALL change the registry, except that any captain MAY flag a backend `suspect` (Q-REGISTRY-GUARD), and resource authority SHALL stay on one host.
- R-BND-011: A suspect backend SHALL be rechecked without disturbing a working seat.
- R-BND-012: Load and health checks SHALL read a host's status or metrics endpoint and SHALL NOT read its journal or service logs.
- R-BND-013: Backend status SHALL be state kept in the host-wide seats file, never in the registry configuration.

## Role Requirements

- R-ROLE-001: The suite SHALL define captain, quartermaster, admiral, grand admiral, armada, fleet, and task force, and SHALL keep one role per agent.
- R-ROLE-002: The fleet roles SHALL be a closed list (captain, envoy, quartermaster, admiral, watcher), and every other role SHALL be a work role.
- R-ROLE-003: Per-role `AGENTS.md` templates SHALL seed a new agent at setup only, with no roles file and no runtime role mapping.
- R-ROLE-004: Name and role SHALL be kept apart.
- R-ROLE-005: Peers SHALL share a role, and a role SHALL seed the seat.
- R-ROLE-006: Lifetime SHALL be persistent, on-call, or ephemeral, and ephemeral agents SHALL never be written to the agents map; a detected one gets a temporary-agent row that lives as long as its seat (Q-REG-2).
- R-ROLE-007: A standalone captain SHALL run with zero seats, and a task force SHALL deploy for one piece of work.
- R-ROLE-008: Relays SHALL be a configured map of `agent@fleet` to the scope that agent may relay, and an architect interim ruling SHALL be an `interim` decision-log card, not a silent default.
- R-ROLE-009: A fleet SHALL have a name, and an agent identity SHALL include the fleet.
- R-ROLE-010: Senders SHALL be names with fleets, reserved names SHALL be refused, and the cutover SHALL be one release.
- R-ROLE-011: Channel choice SHALL have one home: native first, then the wrapper, then audited direct herdr.
- R-ROLE-012: A relayed message SHALL NOT be an approval, and a relay SHALL NOT grant one.
- R-ENVOY-001: An envoy SHALL be an owner-facing role that grills the owner one question at a time.
- R-ENVOY-002: No captain SHALL dispatch to an envoy unless the owner said to or the envoy asked, and agents SHALL message an envoy only for owner items.
- R-ENVOY-003: An envoy SHALL be a meta agent by default, and setup SHALL ask about an envoy.

## Meta Repository Requirements

- R-META-001: A meta repository SHALL be one fleet, with a `meta` configuration block.
- R-META-002: One tool SHALL provide the meta commands with shared exit codes.
- R-META-003: The inventory SHALL come from the submodules.
- R-META-004: Children SHALL land before pins.
- R-META-005: Lands-together SHALL hold every child until all are green and SHALL fix forward on failure.
- R-META-006: The captain SHALL own the pin through a tool, and the pin message SHALL name the children.
- R-META-007: A pin SHALL be refused unless every precondition holds.
- R-META-008: A pin SHALL need gate evidence for exactly the pinned commit.
- R-META-009: Meta checks SHALL run on worktrees and report every error.
  A command run by a meta check SHALL run without a shell within a time limit and SHALL NOT stop the run on failure.
  The lint, check and test tooling SHALL exit 0 with no errors and 1 with any.
- R-META-010: The worktree layout SHALL be configurable and enforced.
- R-META-011: The meta repository SHALL have one linear history committed on `main`.
- R-META-012: A meta commit SHALL be made under the meta lock by a helper and SHALL use no trailer.
- R-META-013: Hygiene SHALL flag worktrees and branches the layout does not allow.
- R-META-014: Instruction files SHALL be read in a fixed order.
- R-META-015: A meta check SHALL report each missing need.
- R-META-016: Missing inboxes SHALL be created by the meta check.
- R-META-017: A tracked fleet file SHALL be configuration only, and the per-user file SHALL win.

## Pi Plugin Requirements

- R-PI-001: The suite SHALL hold a pi plugin that installs with `pi install` from this repository and has no runtime dependencies of its own.
- R-PI-002: In an agent's folder, the plugin SHALL run the installed kickoff at the start of each session.
- R-PI-003: Outside an agent's folder, the plugin SHALL NOT run kickoff.
- R-PI-004: When kickoff fails or takes longer than 120 seconds, the plugin SHALL show the agent the exit code (or the signal of a stopped run), the output, and the command.
- R-PI-005: When none of the suite's skills is installed, the plugin SHALL link its package's copies into the user's skills folder, provided that the package holds their tools.
- R-PI-006: The plugin SHALL NOT change a suite skill that exists or link beside one, except that R-PI-013 lets it add missing skills beside its own links.
- R-PI-007: When only some of the suite's skills are installed, the plugin SHALL name the missing ones.
- R-PI-008: The plugin SHALL leave alone a skills folder that another installer keeps.
- R-PI-009: In an agent's folder, the plugin SHALL run the installed kickoff once for each compaction boundary.
- R-PI-010: In an agent's folder, the plugin SHALL give the agent the output of each kickoff run.
- R-PI-011: When kickoff fails or takes longer than 120 seconds, the plugin SHALL warn the user, except when the user stopped the run with Esc.
- R-PI-012: When the plugin links the suite's skills, it SHALL tell the user.
- R-PI-013: When no other installer keeps the user's skills folder, the package holds the suite's tools, and every suite skill that exists in the folder is a link to the package's copy of that skill, the plugin SHALL link the missing ones.
- R-PI-014: When a link cannot be created because another process made the same link first, the plugin SHALL count it as success.
- R-PI-015: In an agent's folder, the plugin SHALL run the installed kickoff whenever the current branch of the session has no kickoff after its latest compaction, including after a return to an earlier point of the session.
- R-PI-016: The plugin SHALL NOT repeat kickoff when the session is reloaded.
- R-PI-017: When a compaction happens in the middle of an agent's run, the plugin SHALL add the kickoff output to the agent's next request itself, save it in the session when that turn ends, and queue no message, so that no extra turn starts.
- R-PI-018: When the agent has already finished when kickoff is due after a compaction, the plugin SHALL run a fresh kickoff at the next prompt and hold nothing.
- R-PI-019: In a session that is not saved, the plugin SHALL NOT run kickoff.
- R-PI-020: When a compaction is proposed at the end of a turn, the plugin SHALL run kickoff in that step and save its output at once, within the 120 second limit and stoppable with Esc.
- R-PI-021: When a link fails partway, the plugin SHALL remove only the links it made in that run that still resolve to its package's copy of the skill.
- R-PI-022: When the request that carried a mid-run kickoff output fails, the plugin SHALL run kickoff again at the next prompt.
- R-PI-023: A kickoff that runs before a prompt SHALL stop at 120 seconds and SHALL NOT be stoppable with Esc.
- R-PI-024: The plugin SHALL run kickoff once for each compaction boundary, so that all compactions saved at one boundary share one run.
- R-PI-025: When kickoff exits 0 or 1 with empty output, the plugin SHALL treat the run as a failure.
- R-PI-026: When a link fails partway, the plugin SHALL tolerate a link it made that is already gone and SHALL continue removing the others past a failed removal.
- R-PI-027: When a link fails partway, the plugin SHALL report the skill whose link failed first.
- R-PI-028: A folder with a path segment below `agents/` that starts with `_` or `.`, at any depth, or that lies inside a lane within a lane, SHALL NOT be an agent's folder.
- R-PI-029: When the user stops with Esc a kickoff run that a compaction at the end of a turn started, the plugin SHALL count the stop report as the kickoff for that compaction, with report text that tells the agent to run the kickoff command itself.
- R-PI-030: When the user stops with Esc a kickoff run for a request after a mid-run compaction, the plugin SHALL end that request, save nothing, and run kickoff afresh at the next prompt.
- R-PI-031: When a kickoff run is stopped for a reason other than the time limit or Esc, the plugin SHALL report that cause with the signal, or "stopped (killed)" when the cause is unknown.
