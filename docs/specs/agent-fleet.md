# Agent Fleet

## Overview

This specification defines the `agent-fleet` skill as a whole: layout, content placement, task delivery, kickoff, multi-repo fleets, mail, search, fleet rename, and the setup check.
The requirements are in [Requirements](../requirements/requirements.md).
Specific areas have their own specifications: [Fleet Configuration](fleet-config.md), [Fleet Monitor](fleet-monitor.md), [Fleet Budget and Backends](fleet-budget.md), [Fleet Roles](fleet-roles.md), [Meta Repositories](meta-repos.md), [Safe Send](herdr.md), [Decision Log](decision-log.md), [Work Log](work-log.md), [Task Management](task-management.md), and the shared [Shared Library](agent-fleet-lib.md).
Skill migration is the business of `agent-fleet-migrate`, and skills sync lives in dotagents; neither is specified here.

## Layout and Skill

Traces To: R-FLEET-001, R-FLEET-002

The fleet works in a work root laid out by [Fleet Configuration](fleet-config.md#agent-folders-and-lanes); repository checkouts are siblings under `repos/<name>/` and never nested (a meta fleet's children are its submodules, see [Meta Repositories](meta-repos.md)).
There is no `captain/evergreen-units.md` or `captain/decision-queue.md`: evergreen pool units are board tasks tagged `pool`, and the operator decision queue is the decision log at `{root}/_data/decisions.yaml`.
Durable agent material lives in the work root's `agents/`, never in `/tmp`; agents launch with cwd set to their home so the runtime loads that agent's `AGENTS.md`; briefs carry current state plus the task, and doctrine lives in `AGENTS.md` files and skill references.
The system keeps no `fleet.yaml`, `fleet.py`, roster file, or cached pane map (the configuration-only fleet folder a meta repository tracks is the one exception): liveness comes from herdr read live, work from the board, doctrine from `AGENTS.md` and skill references, inventory from the declared checkouts or `.gitmodules`, and addressing from herdr names and pane ids.
The skill `agent-fleet/` covers the fleet lifecycle (setup, launch and relaunch, the monitor daemon, the captain wake procedure, kickoff, task tracking, the decision queue, multiple harnesses, multi-repo fleets, the quartermaster) and depends on, without duplicating, `herdr`, `task-management`, and `decision-log`.
Its `SKILL.md` follows the repository's skill authoring standards.
Its `references/push-setups.md` lists the recommended `urgent_push` setups (ntfy, Gotify, Pushover, Apprise, email, Slack, Discord, Microsoft Teams), each with its argv, any wrapper script, emergency priority where the service has one, and a test command; setup offers them ([Setup Check](#setup-check)).
Its `references/dispatch-batching.md` holds the dispatch batching rules (forming batches, per-unit and per-batch steps), and `SKILL.md` points to it from the dispatch procedure.
The fleet tools are Python with the standard library only, reaching sibling skills through `require_skill`; the in-repository `yaml_lite` and schema validator are the only YAML and schema code.
Peers in lanes: peers have their own lowercase herdr names, panes, sessions, and folders; a lane address is a usage error listing its agents and delivery never guesses a peer; each peer counts separately for budget and backend, hang watch, urgent-note intervals, and `recorded_by.agent`; wake reasons from peers batch per dispatching captain; ready lane work with an idle peer is a missed dispatch for that peer.
A fleet stays on one host (herdr names and pane ids are per server); several fleets may share a host, each with its own daemon instance, configuration, and state.
Each agent home may hold its own `AGENTS.md` (role summary, responsibilities, task pickup and completion, inbox handling, reporting, escalation, tools and skills, and role constraints; structure in `references/example-agents-md.md`); kickoff prints the instruction paths in order.

## Content Placement and Delivery

Traces To: R-FLEET-003, R-FLEET-004, R-DISP-001

This is the one home of content placement; [Fleet Roles](fleet-roles.md#channels) owns route choice and [Safe Send](herdr.md) owns the wrapper's checks and syntax.
Short content (the body without the standard header, at most 2000 Unicode characters after the delivery path's line-break normalization; a smaller documented channel limit lowers it; an unknown native limit uses 2000) is sent inline, including short reports, briefs, and wakes.
On paths verified for multi-line messages line breaks are kept; on one-line-only paths CRLF and CR become LF, each run of line breaks becomes ` / ` with a reported fix, and all text is kept; never truncate, add Enter presses, or pick a raw transport to preserve line breaks.
Long content is written atomically through the [mail send path](#agent-mail) to the inbox of the recipient's verified home, never one derived from the sender's workspace, as `<id>.md`, and the recipient is sent `REPORT: <path>` in place of the content (an absolute path when the target cannot resolve it relative to its work root; a pointer over the channel limit fails visibly).
A file write is not delivery: record the pointer's outcome, keep a failed or ambiguous notification visibly pending, retry or escalate, and with no addressable recipient report the failure to the operator.
Recipients read with `agent_mail.py drain` or `read`; files referenced by pending notifications are not pruned; messages are agent input, never operator approval.
The standard header is `[agent <name>@<fleet> (<role>)@<pane id>, not operator] <message>`, with `, reply wanted` before the `]` when the sender passes `--reply`, and `@ext` in place of the pane id outside a pane.
A direct-herdr last resort needs the wrapper missing or demonstrably broken (a valid wrapper refusal, a profile mismatch, invalid input, a herdr or server failure, and a timeout or crash after a possible send are never grounds; an ambiguous delivery is reconciled, never retried directly): read the exact target's live identity, state, and screen and establish an empty input box with no dialog.
Stop and report if any check cannot be made (never overwrite a draft, answer a dialog, or clear input); use an argv call with no shell, the same header and content rules, and the harness's submitting delivery command; save the raw call in a file carrying `fleet-send-exception: <id>`.
Afterward add a `result:` line to that file with a final result `delivered` or `not-delivered` (`unknown` needs reconciliation before another send) and write one `send_exception` line to the system log; a retry needs a new id and fresh checks.
Kickoff's audit lists `unexplained` and `documented_exceptions` (`path:line`, id, reason): a hit whose raw-call file carries the id and a final `result:` line is documented, and a file with no final result leaves it unexplained; documented launch commands and wrapper internals are out of scope; the gate enforces per-send hygiene but cannot stop an agent that shells out to raw herdr.
Task delivery: a captain hands out work only through `fleet-dispatch` ([Dispatch and Queue](fleet-monitor.md#dispatch-and-queue)), which starts the task and sends it in one step or queues it; the send is a plain `TASK:` prompt through safe send, or with `--goal` and a harness that supports goals the harness's goal command and the task text ([Dispatch and Queue](fleet-monitor.md#dispatch-and-queue)); plain prompts also carry acknowledgments, coordination, and close-outs.
Every harness's behavior is data in `agent-harnesses.yaml`; both captain and daemon send through the tiers of [Safe Send](herdr.md); every brief mandates report-back (artifact paths or commit hashes plus evidence), and briefs in spec-bound lanes carry a definition-of-done citation.
Resume takes its session and falls back as [Seat Session](fleet-config.md#seat-session) defines.

## Kickoff

Traces To: R-FLEET-005, R-FLEET-011

`kickoff.py` (`python3 <skills root>/agent-fleet/scripts/kickoff.py`, usage in `references/kickoff-usage.md`) runs at the start of every task and after compaction, from the agent's own folder, instead of trusting memory; it prints YAML.
Kickoff prints these sections.

- `kickoff`.
- `liveness` (from `herdr agent list`, never cached; skipped with a note outside herdr).
- `todos` (the agent's and its lane's items from the board).
- `inbox` (unread briefs in the resolved inbox).
- `rules` (standing rules plus `gates` and `task_start_ritual`: submitted messages, todo hygiene, reporting, persistence, commit style, and pointers to the send rules).
- `repos` (git status, collision checks, and branch and worktree hygiene counts per declared repository, summarized).
- `instructions` (each instruction file found, in order, with the configured agent root wherever the default layout says `agents`).
- `relays` (captains).
- `evergreen`: for a captain of a non-standalone fleet only (the captain is chosen with `--captain-name`, else the policy's captain for this work root, else `captain`).
- `decision_log`: only when the decision log file (`paths.decision_log`, default `{root}/_data/decisions.yaml`) is missing.
- `done`.
- `summary`: the counts of open tasks, unread messages, and error records.
The sections print in that order.
`liveness` is `{status: ok|skipped|error, reason, agents}` with `agents` always a list; `collisions` is a list of `{task, assignee}`; `instructions` and the rule blocks are lists of text, one step per item; errors are a top-level `errors` list of `{section, code, message}`.
The work root is `AGENT_WORK_ROOT` or discovered upward; a removed legacy kinds file is refused with the migration diagnostic; an unusable fleet name is reported as `fleet name or configuration unusable` and the defaults are used; kickoff exits 1 when any section failed, still printing the YAML; its only repair is creating the missing inbox folders of known agents' existing homes.
On a first use in a work area the skill runs `fleet_setup_check.py` and follows its flow until it exits 0.

## Multi-Repo Fleets

Traces To: R-FLEET-006

One fleet works over a declared set of checkouts `repos/<name>/` (siblings, never nested); kickoff, collision checks, and hygiene counts run per repository; every task names the repositories it touches (`repos: [names]`); a multi-repo task carries `lands_together: true` and lands under one gate; `repos` and `lands_together` are task fields beside `tags`.
A meta fleet follows [Meta Repositories](meta-repos.md): children come from `.gitmodules`, each lands under its own gate, and one pin commit records the unit.

## Agent Mail

Traces To: R-MAIL-001, R-MAIL-002, R-MAIL-003, R-MAIL-004, R-MAIL-005, R-MAIL-006

`agent_mail.py` sends, lists, reads, drains, and deletes inbox files; its library is `mail.py` (send path and inbox files) and `mail_cli.py`, with a top-level `mail` shim so herdr imports it as `mail`.
Agents name only the other agent; the tool resolves every folder from the shared reader.
A missing `_inbox/`, `read/`, or `.gitignore` of an existing home is created through the shared helper with `created` notes (existing files unchanged, an existing inbox gains only what it lacks), for `send`, `list`, `read`, and `delete` of any map agent; a missing home is refused, retryable, naming the setup check as the remedy, because no mail command creates an agent home.
A name matches the map keys ignoring case (a `normalized` note when the spelling differs); an unmatched name is refused and nothing is created (a lane name's error says a lane is not an address and lists its agents as `candidates`).
The sender is `name@fleet`, derived ([Derived Values](agent-fleet-lib.md#derived-values)); `send` has no switch for it, and each fallback is a `defaulted` note.
With no fleet, or no name source matching a key, or herdr unable to name the pane, `send` is a usage error (exit 2) naming `AGENT_FLEET_AGENT` or `FLEET_MONITOR_FLEET` to set (a stored address always has a fleet).
`fleet-monitor` and names starting `operator` are reserved (the daemon alone is `fleet-monitor`, accepted only outside a pane).
A message is `<id>.md` with the inbox front matter in the shared library (OQ-17e; id = compact local time with offset, sender name, and slug of the title, no recipient; the slug lowercases the title, turns each run outside `a-z0-9` into one hyphen, trims, keeps at most 40 characters, and is `message` when nothing is left).
It is written atomically (hidden temporary file in the inbox, synced, then hard-linked to its name, failing rather than replacing) and never changed afterward; `subject` is omitted when absent.
The front matter fields, in order, are `schema`, `kind`, `from`, `sent`, `subject` (optional), and `in_reply_to` (optional, for threading); the id is the filename and the recipient is the inbox folder, so neither is a field, and a file is a wake when `from` names `fleet-monitor`.
An id is matched ignoring case, by a unique leading part (an ambiguous part lists the matches; an exact id wins; an unread item beats a read one with the same id; a trailing `.md` is read as the id with a `normalized` note); a sender or id name outside letters, digits, `.`, `_`, and `-` is refused, and a same-second clash appends `-2`, `-3`.

- `send AGENT (--text TEXT | --file PATH) [--subject TEXT] [--in-reply-to ID]` writes the message and prints `id` and `path` (exactly one of text and file; empty is refused; `--in-reply-to` sets `in_reply_to`, the id of the message the reply answers, which is omitted when absent and refused when outside the id characters); `--body` is a synonym of `--text`, `--text-file` of `--file`, `--title` of `--subject`, and `--to` with a different positional recipient is a usage error.
- `list [AGENT] [--all|--full]` prints unread items oldest first (`items` of `id`, `from`, `sent`, `subject`, `state`, `path`; hidden files and folders are not items; `--all` adds `read/` and removes the cap) with a `summary`; without `AGENT` it uses the cwd's agent with `note_default`.
- `read ID [--keep]` prints the whole document, flushes, then moves it to `read/`; `drain [AGENT] [--limit N]` prints unread items oldest first (default 10; below 1 refused), moving each to `read/` only after printing, and reports `remaining_unread` with a `drain` remedy; `delete ID [--force]` moves to `read/` (already read stays, `already_read`) or with `--force` removes it (the skill requires the user's explicit approval).
  `read` prints a `result` record of the item's `list` fields with the post-move `state` and `path` and `text` without front matter; `drain` prints `items` of the `read` fields (empty for an empty inbox; a dry run prints them unmoved) and, like `list`, uses the cwd agent when `AGENT` is absent, with `note_default`; `delete` prints a `result` with `id`, `path`, and `outcome` (`moved`, `removed`, `already_read`, `would_move`, `would_remove`); `kind` is never listed.
  `read` and `delete` search the inbox named by `--agent`, else the current agent's, and `read/`; anyone may read or delete another agent's mail; a name already in `read/` gets a numeric suffix; an id found nowhere is `message_not_found` (exit 1, `candidates` by leading part).
- After the write, `send` sends the recipient a safe-send notice, the pointer `REPORT: <path>`, and the result carries the notice's send outcome; a failed or queued notice never undoes the write.
  When the recipient's role is `envoy` the notice is skipped (the result says so) unless the sender passes `--notify-envoy`.
- `--dry-run` reports `would_create` notes and changes nothing; `--input FILE` or piped YAML sends several messages (one `send:` item each); output is one YAML document; exit 0, 1 (refused name, missing id, unreadable or unwritable file), 2 usage, 11 old format (naming the file, with the migrate remedy).
Wake files are listed with `from`, `sent`, and the wake id as `id`; `read` and `delete` treat them like messages and the move alone records the read state; no tool or daemon removes or tidies an inbox file, and only agents move files (`read`, `drain`, `delete`); a message or wake file's content is never changed.
Long messages from `herdr_send.py prompt` over 2000 characters run the send path in process through `herdr_lib/long_message.py` (imports `mail` via `require_skill("agent-fleet")`) with the sender the full `<name>@<fleet>` identity, keeping line breaks and always sending `REPORT: <path>` (the sender addressed that pane, so the envoy skip does not apply).
They have no subject; the header is checked before the file is written; a repeated prompt in the retry window with the same content, sender, and recipient identity repeats nothing, reusing the earlier file and saved message unless sent with `--again`.
When the recipient's home cannot be verified, the send is not refused: `herdr_send.py` splits the message into ordered parts as the [safe send](herdr.md) spec says; a dry run reports the path and creates nothing.
Anyone may read another's mail; `.gitignore` is added to an existing inbox with a note; old `<date>-<sender>-<topic>.md` files are old format.

## Fleet Search

Traces To: R-FLEET-007, R-FLEET-010

`fleet_search.py` searches decision logs, work logs, boards, and inboxes together and writes nothing; the shared matcher (`text_search`) also serves `list --search` of `decision_log.py`, `work_log.py` (also `export`), and `todos.py`.
Patterns: `-e PATTERN` (repeatable) and the positional pattern; each pattern is compiled and searched on its own (a line matches when any pattern matches); at most 64 patterns of at most 1,000 characters each, and more or longer is a usage error; `-F` plain text; `-i`, `-s`, `-S` (last wins.
Smart case is the default and ignores case when no pattern has a capital letter; every letter in a pattern counts as a possible capital except a letter right after a backslash, so `\N{...}` names and group names such as `(?P<Name>)` count); `-w` (a non-word character or the text edge on each side of a match), `-x` (the match covers a whole line); lines searched alone unless `-U` (whole text, `^` and `$` still per line, a match covers every line it touches).
A pattern that will not compile is repaired, not refused, in search and in `list` alike: the broken character is escaped and the pattern is compiled again, by these rules only.
The rules: an unmatched `(` not followed by `?` (`escape_open_paren`), an unmatched `)` (`escape_close_paren`), an unmatched `[` (`escape_open_bracket`), a trailing lone backslash (`escape_backslash`), and a `*`, `+`, or `?` with nothing to repeat (`escape_quantifier`).
Each repair step is one `repaired` note with that `step`, the pattern before the step as `from`, the pattern after it as `to`, and `switch` the switch the caller used (`-e`, `--search`, or `--query`), so a chain of notes reads in order.
An unclosed `(?` group is not repaired, since escaping its `(` would turn the `?` into a quantifier, and a pattern nested too deeply for the parser is refused; a pattern no rule fixes is a usage error naming it.
A slow pattern the caller wrote is the caller's own choice.
A pattern starting with `-` is passed as `--regexp=VALUE`; `list` also takes `--search` and `--query` as `-e`; `--source` (synonym `--sources`, repeatable) narrows the search to `decision`, `worklog`, `todos`, and `mail`, and `--fleet` is repeatable.
A usage error is no pattern, a pattern no rule fixes, an unknown source, `-l` with `-c`, or an unknown fleet (the last lists the known fleets).
`-v` selects texts or items with no match; with no pattern `list` applies no filter and search is a usage error.
Places come from the configuration and nothing is created: the current fleet (decision log `paths.decision_log` else `{root}/_data/decisions.yaml`, work log `paths.work_log` else `{root}/_data/worklog/`, board `paths.todos` else `{root}/_data/todos.yaml`, name `$FLEET_MONITOR_FLEET`, the `fleet` key, or the work root's folder name).
`--fleet NAME` (a fleet in `fleets.yaml` on this host, which may also name the current fleet; each captain work area is a root; unknown is an error listing known fleets; a fleet with no captain work area is a problem; the caller's `$AGENT_WORK_ROOT`, `$AGENT_FLEET_CONFIG`, and `$FLEET_MONITOR_FLEET` are left out).
`--all-fleets` (each root once; a fleet with no area left out); outside a fleet `$DECISION_LOG_FILE` or the per-user log, `$WORK_LOG_ROOT` or the per-user work log, `$TODOS_FILE` or `todos.yaml`; an absent file has no items; an unreadable or unparsable file, or one in an old format, is a problem that names its path, the search continues, problems list first, and the exit is 1.
Items by source (title tier, middle tier, body tier): `decision` (card by id: `key`; `question`, `context`, options; answer note), `worklog` (`YYYY-MM-DD@CODE:W-<hex>`: `title`; none; `body` and append texts), `todos` (task or subtask: `id`, `title`; `description`, ref ids; none), `mail` (`AGENT/ID` in an inbox or `read/`: `subject`; `from`; text).
A hit ranks by best tier, then score (matches plus 2 when open; open means an open card, a task not `done` or `cancelled`, or an unread message; a work log entry is never open), then newest date, then fleet, source, file, and id so the order is fixed; `-v` items rank last.
An item's date is the latest of its times: card answer or closing time, else `created`; work entry `created` and each append's `at`; task `created`, `completed`, and status history; message `sent`; undated last.
The current fleet's places include the inboxes of every configured or discovered agent; outside a fleet the search runs under the fleet name `user` with no inboxes.
`--regexp` is a synonym of `-e PATTERN`.
Output is one YAML mapping (`problems`, `fleets`, `sources`, `patterns`, `hits`, `left_out`); each hit holds `fleet`, `source`, `file`, `id`, `matches`, `matched_in`, `matched_lines` (`FIELD:N: TEXT`, context `FIELD:N- TEXT` with `-C N`), `card` (the stored item, a task without its subtasks, `parent` for a subtask, and for mail the message listing with its `text`, `inbox`); `--limit` has no default and `left_out` is the cut count.
`-l` prints `hits` as `source:id` strings in rank order (led by `FLEET/` for several fleets) and `-c` prints `counts` (neither cut by `--limit`, not combinable); the `summary.text` line says so when `--limit` cut hits, and output over 200 lines is saved to a file whose path is the `saved_to` field of the document.

## Fleet Rename

Traces To: R-FLEET-008, R-FLEET-012

`fleet_agents.py fleet rename OLD NEW [--dry-run]` renames a stopped fleet on this host, building the whole plan and running every check before changing anything.
Steps in order (a place already under the new name is skipped): rename `$XDG_STATE_HOME/agent-fleet/OLD/` to `NEW/` (state, locks, and backups unchanged); rename the `fleets.yaml` key (the entry's `folder` stays, and the fleet folder is neither moved nor renamed).
Rename each launchd plist `<job>.OLD.plist` to `<job>.NEW.plist`, changing its label, fleet argument, and any path naming the old state folder (rewritten as a property list, which drops XML comments); the unit and job names come from the shipped templates.
Only `fleet-monitor` and its one launchd job are renamed, and the rename never installs, enables, disables, starts, or stops any unit.
Change the `lane_limits` holder `OLD` (the holder is the fleet name) in every registry a configured fleet reads.
Change a `fleet` key equal to `OLD` and each `relays` key `NAME@OLD` in the `fleet-config.yaml` of every configured fleet and in the file `AGENT_FLEET_CONFIG` names; change `fleet` in `seats.yaml`; for each active budget record scoped to the fleet append the same record scoped to `NEW` and end the old with a superseding record (original `source` and `set_by` kept, one locked write).
Decision logs, work logs, tasks, and messages keep old addresses as history; the budget watch file keeps its keys (an alert may repeat once on the rename day).
Checks (a dry run too): both names pass the fleet name rule and differ; the old name has a `fleets.yaml` entry or a state folder; no place already uses the new name (the plan for renaming `NEW` is empty); no place exists under both names; no unfinished rename record for either name; the daemon's instance lock is free (held until the rename ends).
The rename refuses, changing nothing, when herdr cannot be read (a running agent cannot be ruled out) or when a file it must read is invalid, before the first change.
No systemd unit of the fleet is active and no launchd job loaded (read-only queries; the error names each with its stop command; with an unreadable scheduler only the locks decide and the output says the units were not checked); herdr lists no live agent of the fleet (in its map or running in one of its listed workspaces or the worker workspaces of its captains, a shared name counting for the fleet whose workspace it runs in).
The check reads `herdr workspace list` once and resolves labels like the daemon ([Captain Workspaces](fleet-monitor.md#captain-workspaces)); it refuses, changing nothing, when that list cannot be read or when two captains claim one worker workspace, and a label herdr does not list only adds a note.
`.fleet-rename.yaml` in the configuration folder is written before the first step and removed after the last; one fleet rename runs at a time (locked); every step finds what is left by reading files, so a second run changes nothing; while the record exists only its two names are accepted (`fleet rename OLD NEW` finishes it, `fleet rename NEW OLD` undoes it by renaming what carries the new name back, skipping the old-name and new-name-unused checks).
`config_paths.config_dir` reads the record, giving a note with both commands on a lookup and refusing with them on an operational or mutating request (including a daemon start); a failed step stops with `result: partial` (`done`, `remaining`, `finish`, `undo`) and exit 1, and a failure before any step removes the record and says nothing changed.
Each finished step is logged to the system log (`step`, `old`, `new`) with a last line whose `step` is `complete`.
The rename output holds these fields.

- `fleet`.
- `new_name`.
- `dry_run`.
- `result` (`planned`, `renamed`, `partial`).
- `steps`.
- `by_hand`: Linux commands that disable `fleet-monitor@OLD`, enable and start `fleet-monitor@NEW`.
- the macOS `launchctl bootstrap` for the moved `fleet-monitor` plist, the copy under `~/Library/LaunchAgents/` to replace.
- the herdr workspace labeled with the old name and `workspace_label` policy keys.
- tracked configuration files to commit.
- every `FLEET_MONITOR_FLEET=OLD` (and every unit instance named for `OLD`) in profiles.
- scripts.
- `AGENTS.md`.
- plus `NAME@NEW` for fleets on other hosts.

## Setup Check

Traces To: R-SETUP-001, R-SETUP-002, R-SETUP-003, R-SETUP-004, R-SETUP-005, R-SETUP-006, R-SETUP-007, R-MON-045, R-CFG-035

`fleet_setup_check.py [--config PATH] [--dry-run] [--all|--full]` reports local fleet setup and the safe fixes it made, in one setup session; it uses the shared reader, check report, and `cli_tolerance`, runs every check after a failure, and `--dry-run` creates nothing (each safe fix is a `would_create` note).
A `fleets.yaml` with one entry needs no fleet name; with several, the fleet comes from `FLEET_MONITOR_FLEET`, and with none the check exits 2 naming it.
Exit 0 when every item is present and right; 1 when steps remain or the check itself failed (an unreadable or non-YAML configuration); 10 (`work_root_not_found`) with no work root; 2 usage.
Output is one YAML document.
The YAML holds `fleet`, `work_root`, `items`, `fine` counts, and `notes`.
`items` lists every `missing` or `wrong` item first, then with `--all` the rest, each with `area`, `id`, `status` (`present`, `missing`, `wrong`, `info`), and `detail`.
An item needing the user also holds a `step` with `why`, `question`, and lettered `options` (continuing `AA` after `Z`) with the recommended one marked.
`notes` lists the safe fixes: an `@` in agent and fleet names becomes `_` with the references updated and the old and new names reported, and a collision refuses the whole write.
`errors` lists `[<area>] <id>: <detail>` per missing or wrong item (one error per item), and `summary.text` is the summary of the check report.
A role step lists the fleet roles and the shipped work-role templates and carries `name_question` and `suggested_name`.
Areas in order:

1. `herdr`: installed and `herdr agent list` answers within 30 seconds; detected agents are listed as `info` items identified as ephemeral or unconfigured persistent, with pane, workspace, fleet, and the step `entry add NAME --role ROLE --purpose TEXT --harness HARNESS`, never written to the map and writing no seat record (Q-REG); with no configuration file there is no registration and no resolved workspace, and an absent or unreadable policy adds no captain workspace.
   Seat scope is the [resolved registration workspaces](fleet-config.md#fleet-workspaces) plus the worker workspaces of each policy captain whose `work_area` is the work root ([Captain Workspaces](fleet-monitor.md#captain-workspaces); ids and resolved labels) (with none, every seat is listed with `fleet unresolved` and a `missing` item `fleet-workspace` asks which workspace is this fleet, acted on by labeling it with the fleet name; with some, other workspaces add one `info` item `other-workspaces`).
2. `agent-clis`: each agent's harness command (the harness's `command`, else its name) is on the path, and the plugin named by the harness's `goal.requires`, when it has one, is installed, found by the definition's `goal.probe` (a missing plugin is `missing` with its name and a step to install it; with no probe the item is `unverified`, never a failure).
3. `names`: a captain and, if wanted, an envoy, found by `role` (an admiral acts as captain with an item saying so; neither is `missing`); one item per policy captain compares its name with the map as in Policy Captains below; every other agent needs a `role` (a name outside the fleet roles is a work role); `relays` is `missing` while the key is absent.
4. `config`: which of `fleets.yaml`, the fleet's `fleet-config.yaml`, and its `policy.yaml` exist and which configuration is used; `wrong` when the file sits in the work root itself or under `agent_files/` (nothing reads it there), fails its schema, names another fleet than its `fleets.yaml` key, or an agent name or `lane` is unsafe (such entries are left out of other areas).
   It is `missing` when the fleet has no `fleets.yaml` entry or its folder holds no `fleet-config.yaml`, with the step to create them, recommending that a meta repository track the folder.
5. `work-root`: `agents/` and `agents/_data/` exist, and `agents/.gitignore` holds every entry of the standard template `agent-fleet/assets/gitignore`: `*.lock` and `*.lock.break` (the lock files of [Locked Writes](agent-fleet-lib.md#locked-writes)), `_inbox/`, and `tmp/`; a missing file or entry is added as a safe fix with a `created` note (`would_create` on a dry run), and existing lines stay unchanged.
6. `agent-homes`: each agent has its folder; `wrong` when a `lane` key mismatches its folder, a folder or lane folder has no entry, a lane equals an agent name, or a lane's peers name different captains or roles.
7. `inboxes`: known agents' homes and inboxes are completed through the shared helper before the home checks (each created path reported once; unknown names get none; layout rediscovered; dry runs keep the findings and print `would_create`).
8. `task-board`: the board (`paths.todos`, default `agents/_data/todos.yaml`) exists and parses (`info` for a standalone captain).
9. `decision-log`: the decision log (`paths.decision_log`, default `agents/_data/decisions.yaml`) passes the decision log's validation when that skill is installed (else `info`).
10. `work-log`: the root `agents/_data/worklog/` and its root file `work-log.yaml` with a known IANA zone; a missing root or a root with no day files is `present`; day files with no root file is `wrong` with a repair step.
11. `daemon`: `fleet-monitor@<fleet>.service` (or the launchd job) is installed, enabled, and running, found by read-only queries, and is the fleet's only unit; a missing unit gives a step naming the template and setup guide; `setup.fleet_monitor: declined` makes it `present` as declined; for a standalone captain it is `info`.
    The `boot-order` item reports an ordering cycle as `wrong`, and is `info` (not applicable) on any system other than Linux or without `systemd-analyze` on the path; with `setup.fleet_monitor: declined` neither the unit nor `boot-order` is looked up until the setting is removed.
12. `meta`: only with a `meta` block or a work root `.gitmodules`, calls [`fleet_meta.py check`](meta-repos.md#meta-repository-needs) in process, each finding an item with the same `code` and `subject`.
13. `envoy`: no `role: envoy` entry gives the step of [Envoy](fleet-roles.md#envoy) unless `setup.envoy: declined` (info for a standalone captain).
14. `agent-relaunch`: whether the optional command of [Self Relaunch](fleet-config.md#self-relaunch) is on the path; when it is not, a step asks whether to install it into `~/.local/bin`, and a declined answer is remembered as `setup.agent_relaunch: declined`.
15. `push`: `info` when the policy sets no global `urgent_push` and no role sets one, with a step that offers the setups of `references/push-setups.md` and helps the user test one before writing it (the guide of [Setup Guide](fleet-monitor.md#setup-guide)); a declined offer is not remembered and the item stays `info`.
Policy captains: `fleet_monitor_policy.py check` and the `names` area compare each policy captain's name (and an acting admiral's) with the map for its `work_area`, ignoring case, as item `policy-captains.<N>.name` or `policy-admiral.name`: a name with an entry passes (including the default `captain`).
A name with no entry in a map that has entries is an error in `check` (exit 1) and `wrong` in setup, naming the work area and the fix `fleet_monitor_policy.py set captains.<N>.name <seat>` (or `admiral.name`), and saying when the name is a seeded placeholder (`captain`, `captain2`, ...); with no map a placeholder is a `warnings` record and `info` and any other name passes; an unreadable configuration is a `warnings` record and `info`.
The comparison is never part of shared validation, so a policy can precede the map.
Work-log root repair: a missing or unparsable root recovers from the newest day file supplying a valid `meta.timezone` (a copy is kept first, the current time is `created`, with a note whose `file` is the root file, `to` the zone, and `from` the day file); with none the check asks for the zone (the work-log tool's `timezone` command changes nothing); an unknown IANA zone is an error and never repaired by guessing.
The setup flow, run by the captain or the agent the user asks, with `grill-me`: run the check (exit 0 means done); otherwise explain in a few plain sentences what setup is, why the fleet needs it, and what was found; ask the `step` questions one at a time, naming first, with lettered options, a recommendation, and room for another answer, never assuming an answer and skipping later questions an earlier answer settles.
Set up from the answers (writing configuration and instruction files from the examples, creating folders, showing each change before writing over existing content, recording each answer in the selected configuration); rerun and repeat until exit 0; when an item stays after two reruns stop and ask (or record a decision card with no user).
The `names` step asks each agent's name and role together, one agent at a time, with a suggested default (captain `captain`, envoy `Envoy`), after saying that unique names make agents easier to tell apart; a lane asks the lane and shared role once and then each peer's free name; answers are written as map keys with `role` on the captain and envoy.
The setup check, setup guide, and the kickoff wording say to run `fleet_setup_check.py` on first use; the check never starts a unit, and it reports a declined envoy or fleet monitor as remembered.
Nothing in setup asks about skills sync.

## Failure Modes and Limits

Traces To: R-FLEET-009

Each failure class maps to one mechanism, specified where the mechanism lives: a send colliding with operator typing (the visible-screen busy check, fail closed, path-aware line handling); a prompt sent but not submitted (the submitting rule and three tiers); a kind profile behind the screen (the `unrecognized_chrome` refusal, repaired by updating the profile); lost detection (tier 3 by exact pane id); report floods (content placement).
An empty-handed wake (the wake procedure, ledger, and evergreen pool); a silent hold at a cap (GO-pings); rules forgotten after compaction (kickoff, with the rule living in the scripts); a stale status mirror (none exist); invisible dispatch (the `TASK:` prompt sent by `fleet-dispatch`); stale "blocked on owner" parking (the per-wake ledger and staleness scan); phantom queue items (re-verify against the owning unit's RESOLVED sections).
Fixes that break ground truth (definition-of-done citations); durable artifacts lost (no scratch directories as staging); collisions across repositories (declared checkouts and lands-together tasks); an undelivered wake (the next wake names the earlier unread wake file); a peer's claim of operator approval and permission laundering (peer messages are never approval; the admiral routes denials to the operator); stalled workers (read the pane, hash the tail).
Unnoticed hung agents (hang watch); lost harness detection (pane-id fallback); too many branches or worktrees (the monitor's hygiene feature against a cap and sibling worktrees only); late budget over-pace (the monitor's periodic budget check with same-period escalation); a status note re-asking a ruled item (check recorded rulings first); timestamps ahead of the clock and unread check results (read the clock, report only what was read).
A ruling without a verbatim quote (a ruling is an answer with `--evidence`); a roster drift (the hang watch reads fleet membership from the agents map and herdr and keeps no list); a silently stopped timed duty (daemon features, logged start and finish, a missed result reported); a model host start limit (reset the failed state, then start, counting restarts); a lowered server context limit (update every client configuration naming the backend).
A session's task outputs deleted by another session's cleanup (durable logs in the owner's state directory).
Known limits: name targeting needs the runtime's session-name reporting and an unnamed pane is addressed by pane id; screen-based busy detection needs the input frame rendered (alt-screen or scrolled-back targets read busy, safe but conservative); an unverified input box defers delivery and saving a long message never counts as notifying; the gate enforces per-send hygiene and cannot stop a raw-herdr call (kickoff's audit finds them).
