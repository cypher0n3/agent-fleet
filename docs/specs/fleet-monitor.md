# Fleet Monitor

## Overview

This specification defines the fleet monitor daemon, its policy and features, wakes, the no-idle protocol and escalation ladder, the quartermaster duties and tools, liveness, notifications, the monitor state file, and the logs and message files the monitor writes.
The requirements are in [Requirements](../requirements/requirements.md).
Shared rules (file envelope, exit codes, repair, locks, seat state, output) are in [Shared Library](agent-fleet-lib.md); send rules are in [Safe Send](herdr.md); budget, backends, and the notional gate are in [Fleet Budget and Backends](fleet-budget.md).
Detection is deterministic and every prompt tells the captain to verify before acting.
Each skill tool is called by its installed path `python3 <skills root>/<skill>/scripts/<tool>`; the daemon resolves each tool's absolute path once at start and fails fast, as a configuration-fatal error, when one is missing.

## Daemon and Policy

Traces To: R-MON-001, R-MON-002

`fleet_monitor.py` (`fleet-monitor`, the daemon) does one tick at a time: read the fleet, evaluate wake conditions, maybe deliver one prompt, always log the decision.
The daemon holds `~/.local/state/fleet-monitor/<fleet>/daemon.lock` without waiting, so a second monitor for the same fleet writes nothing and exits `lock_held` 12 with an error saying another monitor already runs for the fleet; `status` takes no lock.
`fleet_monitor_policy.py` (`fleet-monitor-policy`) is the one validating writer of `policy.yaml`: `show`, `get`, `set`, `unset`, `prompt`, `check`, `watch`, and `notional-gate`; a direct edit never takes effect because start and reload validate.

- `set` takes one or more KEY VALUE pairs, applies them to one copy, validates once, and writes once (an odd count is a usage error); `set KEY --file PATH` (synonym `--from-file` for `--file`) takes one key and multi-line values; keys required together (such as `quartermaster` and `quartermaster_inbox`) are set in one call.
- `unset` takes dotted keys (a setting, a section, or an indexed list item such as `captains.1`), removes them in the order given from one copy, validates once, and writes once, all or nothing; a key the policy does not hold changes nothing and succeeds; it refuses, writing nothing, a required key, a key under `budget.grants`, an operator-only budget key from inside a herdr pane, and any removal whose result is invalid (one half of a quartermaster pair; name both keys in one call).
- `prompt [KEY]` is read-only and prints each `prompt.*` key with its `key`, `text` in use, and `source` (`override` when the policy holds non-empty text, else `default`); an unknown key lists the valid ones; a schema key the policy lacks is an `ignored` note.
- Setting a field at the next free index of a list adds an item (a captain is seeded from its `work_area`, with the first unused name of `captain`, `captain2`, and so on and the first unused `worker_workspace_id` of `w1`, `w2`, and so on; an item of any other list, such as `schedule.duties`, starts empty, so one `set` gives all its required fields).
  Captain names and worker workspace ids are unique; an empty `captains` list uses the admiral as acting captain when its `work_area`, `workspace_id`, and `worker_workspace_id` are set.
- A removed setting reads as its schema default.
Both tools derive the fleet from `FLEET_MONITOR_FLEET` and take no fleet switch; everything the daemon owns is instanced by fleet, so several fleets share a host, each watching one herdr server.
Validation runs at write time, at daemon start (an invalid policy fails fast, visible in systemd), and at hot reload ([Hot Reload](#hot-reload)).
A reload that changes a captain's `work_area` or `name` resets that captain's state.
Layout: policy at `~/.config/agent-fleet/fleets/<fleet>/policy.yaml` (with seeded `policy-schema.yaml`); state `state.yaml` and logs in `~/.local/state/fleet-monitor/<fleet>/`; systemd template unit `fleet-monitor@<fleet>.service` (`Type=notify`, `WatchdogSec` from `liveness.watchdog_seconds`, `After=herdr.service`, `Restart=on-failure`, `RestartPreventExitStatus=11 16`) started by hand, never by setup; it is the fleet's only unit (see [Features](#features)).
The policy keys, their types, and their defaults are in [Policy Format](#policy-format).
Every captain in the list gets the full wake evaluation against its own board, state, cooldown, and rate limit; its long wakes go to its own `inbox`.

## Policy Format

Traces To: R-MON-002, R-MON-023, R-MON-027, R-MON-030

`policy.yaml` has kind `agent-fleet-policy`.
The format is defined once by its model in `contracts/`, generated to the schema `policy-schema.yaml` that the policy tool seeds beside the policy ([File Envelope](agent-fleet-lib.md#file-envelope)); the lists below state that model in the field-list notation of the same section.
Every record is closed, so a key not listed here is refused (a removed key is an old format, below), and each default applies only when the key is absent.
Three forms recur.

- argv: a list of strings, each non-empty, with the executable first; the daemon runs it without a shell and never splits a string.
- quiet window: the record `start` and `end`, both required `clock` values; the window holds each time from `start` up to but not including `end`, passes midnight when `start` is later than `end`, and holds no time when they are equal.
- inbox: a `path` of a directory.

A fleet policy requires `tick_seconds`, `captains`, `work`, `gates`, `stall`, `prompting`, `evergreen`, `log`, and `hang_watch`; a budget-only policy ([Pools in Policy](fleet-budget.md#pools-in-policy)) takes each of them from its default.
Every other top-level key is optional.

- `tick_seconds` (integer, at least 10, default 600; seconds): the time between ticks.
- `send.profile_drift_seconds` (integer, at least 1, default 300; seconds).
- `subagents.waiting_seconds` (integer, at least 0, default 7200; seconds): how long a waiting subagent counts ([Counting and Wake Section](fleet-budget.md#counting-and-wake-section)).
- `captains` (list of captain, may be empty); a captain holds these keys.
  - `name` (name, required).
  - `work_area` (path, required): the captain's project work root.
  - `inbox` (inbox, optional): where its long wakes go, default the work area's configured `layout.inbox` for the captain.
  - `workspace_id` (string, optional): the herdr workspace of the captain, used only when `workspace_label` is absent.
  - `workspace_label` (string, optional): the herdr workspace label, compared ignoring case and resolved to an id each tick.
  - `worker_workspace_id` (string, optional): the herdr workspace of its workers.
  - `quartermaster` (name, optional) and `quartermaster_inbox` (inbox, optional): set together or both absent.
  - `admiral` (name, optional) and `admiral_inbox` (inbox, optional): set together or both absent.
- `admiral` (record, optional): `name` (name), `inbox` (inbox), and `operator_inbox` (inbox) are required; `urgent_push` (argv, optional; absent or an empty list means no push, and the daemon runs it, for a real emergency, with the alert text as its last argument); `work_area` (path), `workspace_id` (string), `worker_workspace_id` (string), and `workspace_label` (string), all optional, with the first three set together for an acting captain; `hygiene`; `event_log`.
- `quartermaster` (record, optional): `name` (name), `inbox` (inbox), and `operator_inbox` (inbox) are required; `urgent_push` (argv, optional; as for the admiral); `hygiene`; `event_log`.
- `hygiene` (record, optional, under the admiral or quartermaster): `branch_cap` and `worktree_cap` (integers, at least 1, default 20; a count of branches or of worktrees per repository).
- `event_log` (record, optional, under the admiral or quartermaster): `max_entries` (integer, at least 100, default 2000).
- `work` (record): `todos` (string, optional; a path relative to the captain's `work_area`, default the configured todo file), `statuses` (list of string, default `pending` and `in_progress`), `assignee_types` (list of agent type, default `agent`).
- `gates.min_other_agents_working` (integer, at least 0, default 1; 0 turns it off).
- `stall` (record): `seconds` (integer, at least 60, default 1800; seconds of unchanged output tail), `hash_lines` (integer, at least 1, default 20; tail lines hashed), `evidence_lines` (integer, at least 1, default 12; tail lines a stall wake carries).
- `hang_watch` (record): `file` (string, default `hang_watch.yaml`; a file name inside the policy's folder), `min_minutes_between_wakes` (integer, at least 1, default 30; minutes), `miss_ticks` (integer, at least 1, default 3).
- `prompting` (record): `cooldown_seconds` (integer, at least 0, default 300), `max_prompts_per_hour` (integer, at least 1, default 6), `duty_seconds` (integer, at least 60, default 14400), `check_in_delay_bound_seconds` (integer, at least 60, default the effective `duty_seconds`), `stuck_input_ticks` (integer, at least 1, default 5), `wake_file_ttl_seconds` (integer, at least 1, default 86400), `wake_file_retention_days` (integer, at least 1, default 7); all in seconds except the ticks and days.
- `no_idle` (record, optional): `outcome_window_minutes` (integer, at least 1, default 10; minutes) and `missing_captain_refire_hours` (integer, at least 1, default 4; hours).
- `evergreen.min_units` (integer, at least 0, default 3): the unstarted pool tasks the board keeps.
- `schedule` (record, optional): `duties` (list of duty) and `quiet_hours` (quiet window, optional; the admiral's status notes send only problems inside it).
  A duty holds `name` (name, unique among duties), `result_file` (string; absolute, or relative to `$XDG_STATE_HOME/quartermaster`), `max_age_minutes` (integer, at least 1; minutes), and exactly one of `every_minutes` (integer, at least 1; minutes) or `at` (non-empty list of `clock` values, local time); no other key.
- `backups.keep` (integer, at least 1, default 10).
- `log.max_entries` (integer, at least 100, default 2000): the wake log's rotation size.
- `backends` (record, optional): `registry` (string; an absolute or `~`-relative path, default `$XDG_CONFIG_HOME/agent-fleet/backends.yaml`), `holders` (list of string, default the fleet name), `timeout_seconds` (integer, at least 1, default 3; seconds); the suspect-check keys are `backend_check.every_seconds` (integer, at least 60, default 900) and `backend_check.limit_seconds` (integer, at least 1, default 60), both seconds, with `backend_check` a top-level record.
- `budget` (record, optional): the keys and types are in [Pools in Policy](fleet-budget.md#pools-in-policy).
- `features` (record, optional): [Features](#features).
- `liveness` (record, optional): [Liveness](#liveness).
- `notify` (record, optional): `desktop` (`auto`, `on`, or `off`; default `auto`), `urgency` (`low`, `normal`, or `critical`; absent means the notifier's own), `hung_excerpt` (boolean, default true), `quiet_hours` (quiet window; absent means none), and `notes`; the effects are in [Liveness](#liveness).
- `notify.notes` (record, optional; every key optional; an unknown key or an out-of-range value is refused; who may send and the two level names are fixed):
  - `title_max` (integer, 1 to 200, default 60; characters) and `body_max` (integer, 1 to 400, default 300; characters).
  - `urgent` (record): `per_sender_seconds` (integer, at least 0, default 900; seconds, 0 turns the limit off) and `quiet_hours` (`send` or `hold`, default `send`).
  - `fyi` (record): `per_fleet_seconds` (integer, at least 0, default 3600; seconds, 0 turns the limit off) and `quiet_hours` (`hold`, `send`, or `drop`, default `hold`).
- `prompt` (record, optional): text overrides, each a string (multi-line allowed) whose absence or empty value means the built-in text.
  The fixed keys are `header` (adds a line above `WAKE: <reasons>`), `verify_pointer` (every wake), `evidence_pointer` (a wake with evidence), `backend_pointer` (a wake with the Backends section), `review_pointer` (the backlog review), `duties_pointer` (the `routine_duties` and `duty_flagged` wakes, and a duty wake with no `duty:<name>` key), and `no_idle_violation` (the violation body); each replaces a pointer line.
  A dynamic key `duty:<name>`, with `<name>` a `schedule.duties[].name`, replaces the pointer line of that duty's wake; a key for a name that is not a configured duty is refused.
  Overrides count toward message length, and the built-in texts live in the daemon, with every wake keeping at least one pointer to the captain's "Handling a WAKE".
  A policy that already sets a `prompt.*` key keeps its old text until the key is cleared with `fleet-monitor-policy set prompt.<key> ''`, and the skill's upgrade note says so.

`work.todos` resolves against the captain's `work_area`.
`liveness.watchdog_seconds` is restart-only ([Hot Reload](#hot-reload)).
Operator-only budget keys (refused from inside a pane): `budget.small_adjustment_max_percent` and every `budget.pools[]` entry's whole entry, `name`, `money`, `meter`, `allowance`, and `fleet_override`; `budget.over_pace_percent`, `budget.behind_pace_percent`, and `budget.quiet_hours` are not operator-only.
Removed keys (`prompting.backlog_review_seconds`, `prompting.review_seconds`, `gates.running_review_max_agents`, `quartermaster_captain`, `seats.local`, `watchdog_startup_grace_seconds`, a `budget` under `admiral` or `quartermaster`) make a policy an old format, and `agent-fleet-migrate` drops them; a policy holding only the first three loads, and `check` and the daemon's log name them as ignored.

## Hot Reload

Traces To: R-MON-002, R-MON-027

The daemon and `seat-watch` follow [Live Configuration](agent-fleet-lib.md#live-configuration) for `policy.yaml` and the fleet configuration file, and the daemon checks the files before each tick's decisions, before each wake, and before each send, and reads the applied generation.
An invalid edit is rejected, the last good policy keeps running, the `policy_invalid_reload` degraded condition is set and the error goes to `wake_log.yaml`; a later valid edit clears the condition.
A restart-only key changed in a valid edit stays unapplied and is listed as `pending_restart` (with the key) in `fleet-monitor status` and as a `reload_pending` warning in the next wake.
A reload that changes a captain's `work_area` or `name` resets that captain's state, and a reload never resets cooldown, rate-limit, or cadence clocks.

## Hang Watch

Traces To: R-MON-003, R-MON-004, R-MON-029

The hang watch is part of the daemon.
It tracks agents by name, keyed with the pane id: when a name vanishes but a tracked pane persists under a new name the state carries over; when both are gone it is dropped.
When a tracked pane is still in herdr's pane listing but the agent list shows no agent for it (detection lost), the pane-id fallback keeps the saved agent while the pane's foreground process group is not its shell (`herdr pane process-info`; unreadable keeps the fallback); an agent shown outside the captain's scope is not a fallback and is dropped.
The list `hang_watch.yaml` (kind `agent-fleet-hang-watch`, in the fleet's config folder, written only by `fleet-monitor-policy watch add CAPTAIN ENTRY`, `watch remove CAPTAIN ENTRY`, and `watch show`) has the standard envelope, `schema` then `kind`, and one more key.

- `captains` (map of name to list of record, required, empty when nothing is watched): the key is a policy captain name, unique ignoring case; a captain with no record is absent from the map.
- A record is closed and holds exactly one of `name` (a name, the lowercase herdr name) or `pane` (string, a herdr pane id of `[A-Za-z0-9_-]+` parts joined by `:`, such as `w1:p6`; the command line gives it as `pane:<id>`) for a seat herdr cannot name.
- The records of one captain are unique: names compare ignoring case, and pane ids compare exactly.

The writer takes the shared lock, writes a temporary file and renames it, and copies the old file to `hang_watch.yaml.bak-<timestamp>-<tag>` keeping `backups.keep`.
The list holds only name-to-captain mappings, never status, panes for named seats, or counts (the miss count lives in the seat record); a `pane` record is looked up by pane id (miss counter keyed `pane:<id>@<fleet>`) and replaced by a `name` record when the pane later has a name.
Beside the list the daemon watches every non-captain seat in the captain's `worker_workspace_id`.
Each tick it checks each listed name against the live listing and flags a missing name with a `watch_miss` warning (subject the name or `pane:<id>`); after `hang_watch.miss_ticks` consecutive misses it drops it (`watch_drop`, or `watch_drop_failed` with `error`, written once per episode and retried each tick).
A persistent watcher and an on-call agent are excluded from miss counting.
The reasons are `stall_likely` (a working pane's output tail unchanged for `stall.seconds` after removing the kind's `stall_ignore` patterns and hashing; a pane that looks idle is read first; only verified kinds are evaluated) and `blocked` (herdr reports `blocked`, or an idle or done pane matches the kind's `blocked_pattern`); hang wakes follow `hang_watch.min_minutes_between_wakes` and are exempt from `max_prompts_per_hour`.
An agent's `in_progress` claim on the board is its expected state (Q-EXPECT): when its seat ends, or it idles past `stall.seconds` while it still holds the claim, the captain's next wake lists `seat_ended_early` with the task id; it adds no record and no limit of its own.
Wakes are batched per captain: every stall and blocked reason in a tick goes into one wake, at most one per captain per `hang_watch.min_minutes_between_wakes` (default 30); a stall wake carries the last 12 non-blank lines of each agent's output tail; peers are tracked separately.
The seat state machine and its causes are in the shared library; the `seats` records and `watch` records here are the stored form.
Watch membership states: `watched`, `missing` (consecutive `watch.misses`), `dropped` (at `miss_ticks`, removed from the list), `released` (the daemon reads a `seat_gone` of reason `released`, or the seat record `unknown` with cause `pane_without_agent` while the pane is live), `forgotten` (pane vanished, removed); a drop that fails keeps the count at the limit and retries.
Only the daemon writes `watch.state` and `watch.misses`; the seat watcher keeps its own count in memory and reports through the seat's `state` and `seat_gone`.
A seat that is gone from herdr is simply no longer watched; ephemeral seats are never added by tooling.

## Wake Preconditions and Reasons

Traces To: R-MON-005, R-MON-006, R-MON-007

The preconditions, in order, are these.

- captain state (herdr `idle`, `done`, or `working`; any other is `captain_not_wakeable` with `detail.state`).
- input box empty (`input_not_empty`, or `input_unverified` with `detail.cause` `no_profile`, `no_frame`, `reflowing`).
- not compacting (the kind's `compacting` pattern, else `compacting_unverified` warning and satisfied).
- at least one reason (`no_reason`).
- cooldown (`prompting.cooldown_seconds`).
- the hourly cap (`max_prompts_per_hour`).
a duty wake ignores both cooldown and cap since its cadence limits it.
A working captain is woken like an idle one (its agent queues or steers the line), except for `work_pending`, which needs an idle captain (herdr reports `idle` or `done`); unsubmitted input is busy, not working.
The reasons:

- `work_pending`: the fleet is below `gates.min_other_agents_working`, the captain is idle, the fleet is not full, and ready work exists (a `pending` task in `work.statuses` with an assignee type in `work.assignee_types` whose `depends_on` tasks are all `done`; blocked tasks never count; no status counts as `pending`; unassigned pool tasks count against `evergreen.min_units`); it repeats under cooldown and cap; the captain is not counted as a worker.
  With no ready work no low-work reason exists and the backlog review rides `routine_duties`; there is no `backlog_review` reason.
  A fleet that is full holds it ([Fleet Budget and Backends](fleet-budget.md#counting-and-wake-section)).
- `routine_duties` (OQ-10, which combines the check-in wake with the earlier hourly-duties wake of OQ-03, OQ-04, and OQ-04a; periods and delays are stored in seconds): one combined wake every `prompting.duty_seconds` carrying the check-in, backlog review, backlog cleanup, new-work search, blocked tasks, and running review; it is stamped `routine_duties.last_wake_at` and due at that plus the cadence (or when the captain was first seen).
  While the captain works it is delayed, never skipped (a `wake_delayed` event with `wake` `routine_duties`, `reason` `captain_working`, `due_at`), sent at the first idle tick, and at `check_in_delay_bound_seconds` after `due_at` sent whatever the captain's state with the reason `delay_bound` (subject the original due time); it still defers to the input-box checks.
  The policy stores no preset name; setup stores the chosen seconds in `prompting.duty_seconds` with the policy command, asking the cadence with presets `daily` (86400), `hourly` (3600), `every-4-hours` (14400, recommended default), and `other` (seconds).
- `stall_likely` and `blocked` (above).
- `stuck-input` is never a wake reason: a draft whose SHA-256 of the visible screen lines is unchanged for `prompting.stuck_input_ticks` ticks opens an operator card keyed `stuck-input:<captain>:<first 12 hex of the draft hash>` (`stuck.state` `clear`, `counting`, `card_open`; unchanged or changed drafts close and reopen as the machine says; only an empty box closes the card; an unverified box or an unwakeable captain leaves it open; Cursor reflow is neither empty nor a draft).
  The decision-log CLI runs with `--strict` and the captain's `AGENT_WORK_ROOT` and no `DECISION_LOG_FILE`.
  `stuck.draft_hash`, `stuck.ticks`, and `stuck.card_key` sit beside `stuck.state`; a changed draft closes the open card with closing reason `draft_changed` and returns to `counting`, and an empty box closes it with `box_empty`.
  The reason label `stuck_input` is used only for a stuck draft, and a decision-log initialization error uses its own code.
Blocked tasks, the running review, and the backlog review are wake content, never reasons (the routine-duties wake lists the blocked tasks, the running review, and the backlog review when they apply, and a `work_pending` wake lists the blocked tasks); the no-idle reminder rides the next wake of any reason, and `no_idle_violation` is not a reason.
A duty wake instance has a `schedule` of duties and a `quartermaster` or `admiral` identity; a duty whose tool is a daemon feature ([Features](#features): budget check-in, hygiene, seat watch) has that feature produce its result, while the duty's wake timing stays in `schedule.duties` (`every_minutes` or `at`).
Each run logs its start and finish, and writes a result file (a relative `result_file` resolves under `$XDG_STATE_HOME/quartermaster`); the daemon wakes the assigned role with pointers; `status-note` goes to the admiral, others to the admiral or a configured quartermaster; a missing role logs `role_missing` (subject the role) instead of reassigning.
A duty with `every_minutes` is due that long after its last wake (never woken is due at once), one with `at` times is due when the latest occurrence at or before now, on whatever day, is after its last wake (a never-woken one is due at the first occurrence after the state file's `meta.created`) (a spring-skipped time fires just after the gap, an autumn-repeated time on its first pass only).
A run that did not happen is logged as missed and reported; a result older than `max_age_minutes` when due adds a `duty_missed` warning (`<duty>: missed`); the duty's last wake time is `duty_wakes.<duty>.last_wake_at`.
Evergreen: each tick the daemon counts open unassigned tasks tagged `pool` (malformed tags are not counted; only a `pending`, unassigned `pool` task counts as unstarted, and a blocked pool task is paused and does not count toward `evergreen.min_units`); below `evergreen.min_units` it records a `pool_low` warning and adds a pool-low line to any wake.
The wake log records every tick; an `under_dispatch` alarm is set when a `work_pending` wake follows another `work_pending` wake with no increase in running workers between them.

## Wake Delivery

Traces To: R-MON-008, R-MON-009, R-MON-010

Allocate a unique wake id before rendering (the inbox id form: compact local time, sender name, subject slug; for a wake the slug is built from its first reason code), and render one body: first line `WAKE: <reasons>` with `Wake id: <wake id>`, a pointer to the standing verification instructions and any alarm name, evidence and duty results and blocked items, then the backend section, review and routine markers, and warnings.
Evidence, blockers, and warnings are inert: control characters pass through `one_line`, nothing reaches a shell, and each is prefixed ` | ` so a line starting `[agent` or `[operator` cannot imitate a header.
Reason tokens are the enumerated reasons, `duty:<name>`, or `<reason>:<agent>` (a name outside `[a-z][a-z0-9_-]{0,31}` uses the pane id).
Short wakes go inline (folded only when the path needs one line); long wakes write `<wake id>.md` (`message_kind: wake`, `expires`, `reasons`) in the captain's inbox and send `WAKE <path>: <reasons>; wake=<wake id>`; neither `WAKE` nor `REPORT` is a headerless exception.
The daemon sends through a private temporary `--file` payload: `herdr_send.py prompt --wait 0` (its unit sets `AGENT_FLEET_AGENT=fleet-monitor` and `FLEET_MONITOR_FLEET`) plus the captain kind's delivery flags and never `--disable-working` or `--raw-fallback`; it refuses to start when `HERDR_ENV=1` or a pane id is set (the first guard would refuse every send); a repeated wake id is handled once.
Wake file lifecycle: the captain drains a delivered file into `read/`; a clean not-delivered result removes the file only after the saved pointer is confirmed dropped (a failed drop or ambiguous delivery keeps the file and id and reports it, never leaving a dangling pointer); startup and pre-wake cleanup move superseded or expired unread wakes to `read/` using `wake_file_ttl_seconds`, deleting read, superseded, or expired files after `wake_file_retention_days`.
A protected wake (record `ambiguous` or `superseded`) is never tidied; the mail tool's move and the tidy log `wake_read` (`wake_id`, `reason` `read`, `superseded`, `expired`).
A wake file has no `state` field and is never rewritten.
Wake file states are the folder (unread at the top, `read/` otherwise); the record's wake id is the file stem.
On any non-zero exit whose report has `kept: true` the daemon runs `herdr_send.py pending drop <message_id>`; at startup and before each wake it sweeps `pending drop --target <captain> --from fleet-monitor@<fleet>` (the sender filter) (a saved `fleet-monitor` message is stale because the daemon re-decides each tick); a sweep refused because the captain is missing stays pending until herdr lists the captain again in the workspace resolved by captain lookup.
Outcome handling by send report (`outcome`, `reason`, `retryable`, `stop`, `kept`; never wording):

- `sent`: start the cooldown.
- `usage_error`, `not_in_herdr`, `invalid_input`, a missing TUI profile (`no_profile`, which fails before the save and drops nothing), or an ambiguous target, wrong agent kind, agent-owned `run` target, or own pane: configuration-fatal, log and exit 16.
- `refused_retryable` or `target_not_ready`: drop the saved wake, log the skip, do not consume the cooldown, retry next tick (check for stuck input, a scrolled screen, a dialog, or an `unknown` status).
- `target_missing` and `target_invalid`: a missing captain (no agents found, not found) is a skip with backoff, a `captain_missing` log entry naming cause and remedy (`herdr agent name <name> not found in workspace <id>`), and the sweep stays pending; `message_dead` (another caller dropped or expired it) needs nothing.
- `herdr_error`: log, do not consume the cooldown, retry (drop only if `kept: true`; a failed send marks the saved message `dead` with reason `send_failed`); a persistent failed fleet read is backoff.
- `uncertain` (a timeout record or any result not classifiable as delivered or not delivered): the wake record stays `ambiguous`; a retry reuses the wake id (and file name), matches the reason set saved in the `wakes` record, and logs `review_retry` (`captain`, `wake_id`) in place of `review_wake`.
  A clean not-delivered result stays a first delivery that may mint a new id; a pending wake ends when it lands or a different reason set supersedes it, and a captain name or work-area change discards a pending retry; checks and ladder windows count one wake per id.
- any other exit (a crashed tool, a signal): drop only if `kept`, log the skip with the exit code, do not consume the cooldown, retry.
Failure classes: skip (log, no cooldown, retry); backoff (herdr unreachable: skip ticks, retry from `tick_seconds` doubling to 3600 seconds, send and sweep nothing, log each skip; on return reset the backoff, rerun the startup sweep, and re-establish stall baselines; systemd does not restart); config-fatal (log and exit 16, `RestartPreventExitStatus=11 16`; other unexpected exits restart).
A `herdr` call over 30 seconds is killed with its processes and counts as herdr unreachable; a `herdr_send.py` or decision-log call over 120 seconds is killed and logged as a timeout skip; these limits are fixed.
SIGTERM or SIGINT only requests a stop: the send under way finishes, no further captain is woken, the sleep is cut short, a `stopping` skip (`detail.why` the signal) and the state are saved, and the daemon exits 0 (143 for SIGTERM).
Each tick appends one entry to `wake_log.yaml` (kind `agent-fleet-wake-log`, `entries` newest last): `at`, `captain`, `decision` (`wake`, `skip`, `error`), `result`, and for a skip or error `reason` (`code`, `subject`, `detail` with keys from `state`, `cause`, `why`, `path`, `exit_code`, `send_outcome`, `workspace`) and `remedy` (`code` from `rename_pane`, `restart_agent`, `update_captain_name`, `trust_agent`, `fix_policy`, and `command` argv).
A remedy's display text is made from its code and never stored.
A wake log entry also holds these.
- `reasons` (`code`, `subject`).
- `warnings` (only `code` is required, with `subject`, `count`, `limit`, `age_seconds`, `message` optional; `degraded` carries an active degraded condition with the component as `subject` and the condition as `message`; codes include `watch_miss`, `watch_drop`, `seat_ended_early`, `tail_unreadable`, `hang_batched`, `compacting_unverified`, `heartbeat_stale`, `pool_low`, `seat_name_unrestored`, `malformed_tags`, `duty_missed`, `degraded`, `reload_pending`).
- `alarm` (`code` `under_dispatch`, `message`).
- `delivery_form`.
- `wake_file`.
- `send` (`wake_id`, `outcome`, `reason`, `exit_code`, `retryable`, `stop`).
- `held` (such as `work-pending: fleet full`).
The skip codes are `captain_not_wakeable`, `input_not_empty`, `input_unverified`, `compacting`, `board_unreadable`, `no_reason`, `role_missing`, `cooldown`, `rate_limit`, `captain_missing`, `captain_missing_backoff`, `send_missing_backoff`, `send_refused`, `send_ambiguous`, `herdr_unreachable`, `no_idle_miss_written`, `no_idle_operator_card_open`, `no_idle_admiral_pinged`, `no_idle_cleared`, and `stopping`; readers match on `code`, never wording.
A tick ends in exactly one result: `captain_missing`, `captain_missing_backoff`, `send_backoff`, `board_unreadable`, `skipped`, `delivered`, `not_delivered`, or `error`.
Over `log.max_entries` the log renames to `wake_log.1.yaml`; an unparsable log is renamed `wake_log.bad-<local compact time>.yaml` and a new file starts with an `error` entry naming it.
The captain's wake record in the state holds `state`, `backoff` (`lookup`, `send` each with `delay_seconds`, `until`), `pacing` (`last_wake_at`, `wakes`), `hold.reasons`, and `dispatch` (`last_work_pending_at`, `running_at_last_work_pending`; both absent until a work-pending wake is delivered, so never woken is told apart from last wake not work-pending by the time field); backoff doubling is capped by one tick, one hour, and the outcome window.
Restart: the daemon loads `state.yaml` and drops agents herdr no longer lists; cooldown, rate-limit, and cadence clocks are timestamps and survive restarts.
The relaunch commands update the seat record under the state file's lock, and the daemon reads the file again on each tick.

## Captain Wake Procedure

Traces To: R-MON-011

On every wake the captain first runs `decision_log.py list --strict --status answered --since <previous wake time>` (no `--fleet`), applies each answer that changes dispatch or todos, and updates the board before dispatching.
A wake may end "no action" only after this order:

1. Mine the board, markers, and evergreen pool tasks first.
2. Decompose gated parents and dispatch the ungated parts.
3. Keep a ledger as proof of empty: each remaining item names a specific existing blocker (a decision-log letter checked with `decision-log check`; only `answered`, `closed_without_answer`, or error `card_missing` marks it stale; `open`, `deferred_due`, `interim` do not); an unnamable blocker is not a blocker, so dispatch now.
4. Alarm `under_dispatch` when fewer than the minimum eligible agents run and nothing was dispatched.
5. Resource caps get explicit GO-pings, never silent holds.
6. Every operator answer landing re-opens a scan.
7. A wake that finds no actionable work refills the board, queues labeled notional work, or records a blocking card (`blocking: true`) asking for direction.
Evergreen pool: board tasks tagged `pool` (no pool file), pre-authorized, ungated, useful; keep at least `evergreen.min_units` unstarted (open and unassigned); an eligible idle agent gets the top unit the same wake; refill by decomposing gated parents and mining "should also..." notes.
After a dispatch read the pane 3 to 5 times about 30 seconds apart (approval dialogs sit unseen) and again 5 to 10 minutes later; silence is not receipt.
The operator decision queue is the decision log at `agents/_data/decisions.yaml`; it is the sole record of operator provenance, and no work product cites a decision-log identifier.
Every cut re-checks cards against landed work; every landed answer triggers the blocker-staleness scan.

## No-Idle Protocol

Traces To: R-MON-012, R-MON-013, R-MON-014

The no-idle rule binds captains and the quartermaster, not workers; its full wording lives once in the skill's `SKILL.md` ("No idleness": limits come first, and ready work waiting for a thread is queued work, not idleness), and the daemon's prompts carry a short form pointing to it (`prompt.no_idle_violation` overrides the violation body).
Valid outcomes of a review wake are refill from directed sources (operator decisions, open issues, approved plans and specs, review findings on the captain's own work), labeled notional work (a board task tagged `notional`, plus `budget:<pool>` on every cloud notional task, cheap to review and discard, yielded to directed work at once), or a blocking card (a decision card with `blocking: true`, captain as requester, escalated to the admiral and operator).
A captain never invents work.
The daemon opens a check only for a delivered captain wake while the fleet is below its minimum and not full, or for a quartermaster or admiral duty wake; reaching the minimum or becoming full clears a captain check without a miss.
Checks live in the `checks` map keyed `<scope>:<subject>` (`captain:<name>`, `duty:<holder>`, `admiral_duty:<holder>`); a record holds `scope`, `subject`, `state`, `trigger_reason`, `wake_ids`, `wake_at`, `due_at` (absolute), `digest`, `outcome`, `flagged`, `reset_outcome`, `miss_count`, `rung` (`none`, `reprompt`, `admiral`, `operator`), and `card` (`none`, `pending`, `open`)/alert fields; one wake counts once per id; all captain wakes share one ladder.
A change to the outcome window affects only checks opened afterwards.
Quartermaster and admiral duties have independent ladders; a miss is written once per outcome window (`no_idle.outcome_window_minutes`) and never per delivery attempt; the ladder survives restart.
At the first tick at or after `due_at`: a visible outcome resets the ladder (writing `checked`), else record a miss and take the next rung.
Visible outcomes are read live, never from the actor's claim: `board` (the digest of task ids, statuses, and assignees differs from the wake's), `notional` (a `notional` task created after the wake), `blocked_card` (a blocking card by the captain after the wake), `motion`, `fleet_full`, `minimum_working`; for duties `duty_acted`, `duty_escalated`, `duty_none_needed`, recorded with `event_log.py ack WAKE_ID --outcome CODE`.
Pane status is never an outcome and an inert (rate-limited or capacity) pane takes misses like any wake with no outcome.
Captain ack outcomes are `read`, `acting`, `deferred`, `declined`; duty outcomes are `acted`, `escalated`, `none_needed`; the other kind is a usage error listing the valid ones.
An outcome counts only if it names the checked wake id and follows that wake; `none_needed` counts only for a duty wake carrying no flag; a later different outcome appends a new `ack` event and replaces the stored one; the same outcome again is an `ignored` note (OQ-17f).
A duty wake is flagged when a result it carries has a flag needing action or is missing or stale, and a flagged duty result gives the wake reason `duty_flagged`, the check's `trigger_reason`, with the duty name as subject.
The check's `flagged` is true when the wake's reasons hold `stall_likely` or `blocked`, or, for a duty wake, when the daemon found a flag in a duty result.
The daemon reads only the result files' own fields: `pools[]` with `pool`, `flags`, and optional `flag`; `repositories[]` with `repository` and `over_cap`; and the file's age.
The flags are the budget check-in `pools[].flags` (the first as `flag`), a hygiene entry with `over_cap: true`, a stalled or missing captain entry in the same tick's wake log (a `stall_likely` or `blocked` reason, a `watch_miss`, or a `hang_batched` warning), and a `duty_missed` warning.
Unknown `flag` values, a non-boolean `over_cap`, and an unreadable result count as flags, and the daemon never writes an `ack`.
Check states: `no_check`, `window_open`, `reprompt_owed`, `admiral_notified`, `operator_card_open`, `hung_before_wake`, and `reset` (record removed after mirroring; moving to `reset` on an outcome, a full fleet, or the working minimum closes an open card with closing reason `closed_by_outcome`); the `ack` command writes only `state`, `outcome`, `flagged`, and `reset_outcome`.
Deferral is never a miss: an input box that is not empty or unverified is a skip logged `input_not_empty` or `input_unverified`, and a draft that stays opens a stuck-input card (herdr exposes `focused` and no input recency, so the daemon defers on the input box check and records `focused`); an approval dialog is `blocked` and skips the wake as `captain_not_wakeable`, and a pane `blocked` or `unknown` for one outcome window is hung.
Ladder events (history only, written through the event log writer): `review_wake` (`captain`, `reason`, `wake_id`, `agent`) on delivery, `checked` (`captain`, `reason`, `outcome`, `agent`), and `miss` (`count`, `captain`, `reason`, `rung`, `agent`); every rung writes its `miss` before acting, and a rotation carries no entry forward.
Captain ladder by miss count `n`: 1, attach the firmer no-idle reminder and the missed outcome to the next captain wake of any reason (content, not a reason; the second window starts at that delivery); 2, notify the captain's admiral (needs both `admiral` and `admiral_inbox`, else skip to the operator rung; a failed notification stays pending and is retried); 3 or more, or any miss when the pane is hung or unreadable, alert the operator.
An acting captain who is the admiral skips self-escalation and reaches the operator at miss 2.
A pane hung or unreadable (herdr `blocked` or `unknown`, or a failed read) for one outcome window, tracked in memory only, with no check open writes a `miss` with `reason: hung_unwoken`, `rung: operator` once per episode, opens the `no-idle:<captain>` card (question: blocked or unknown before any delivered wake) and opens a check (`hung_before_wake`); a failed card add logs an error and retries each tick with no further `miss`, keeping the original question.
A captain missing for one full outcome window raises one operator card per episode keyed `captain-missing:<captain>` (no admiral step; the daemon caps its retry for a missing captain at the outcome window; re-fire after `missing_captain_refire_hours` with a new card key; the daemon checks once at start whether `herdr agent rename --help` exits 0 and otherwise tells the operator to restart the agent under its configured name); finding the captain closes the card.
The operator card is a decision-log card in the captain's fleet log keyed `no-idle:<captain>` naming the captain, wake reason, and miss count; the CLI runs with `--strict`, the captain's work area as `AGENT_WORK_ROOT`, and no `DECISION_LOG_FILE`.
Quartermaster ladder: at miss 1, a duty wake with reason `no_idle_violation`.
At miss 2, or any miss while its pane is hung or unreadable (or unwoken for a window), an alert file goes to `operator_inbox` (kind alert); a failed `urgent_push` is only a `notify` event with result `failed` and never blocks the alert.
The alert `key` is `quartermaster-alert:<quartermaster name>:<episode start stamp>`, or `admiral-alert:<admiral name>:<episode start stamp>` for strategic duties, the stamp a compact local time.
There is one alert per episode, from the miss that reaches the operator until the next counted duty `ack`, with no decision-log card, and it names the duty wake id and the miss count.
An unwritable alert marks the check not alerted and retries with no further `miss`.
A pane hung before any duty wake writes one `miss` with `rung: operator` and `reason` `duty` (`admiral_duty` for strategic duties) and opens a duty check that holds the episode, and the alert says the pane hung before any delivered duty wake.
The ladder ends with the operator.
The miss count in the alert matches the `miss` event.
Episodes: stored in the `episodes` map groups `hung_pane`, `missing_captain`, `board_unparsable` (by captain) with `state` (`missing`, `found_closing`, `closed`), `since`, `last_card_at`, `cards`, and `end_condition` (`lookup` or `delivery`); a refire adds a new card key; a restarted monitor closes what it opened.
A `missing` episode waits for a successful lookup or a delivered wake, per `end_condition`; `found_closing` retries closing every card on each tick until all are closed; an episode that changes class keeps its first class.
An alert is one inbox file in the operator's inbox (`message_kind: alert`, `class`, `key`, `state` `open`, `closed`, or `damaged`, `closed_at`; a closed file failing its schema is reported like a damaged one with state `closed`); the daemon's duty alerts are classed `duty_no_outcome` and `duty_pane_hung`, and the liveness alerts `daemon_restarted` and `herdr_unreachable`; the same finding finds the same alert by key.
An alert failing its schema on read is `damaged` with nothing written, a repair returns it to `open`, and the damage is a degraded condition naming its path; moving an open alert into `read/` changes nothing, and the folder and file name carry no state.

## Captain Lookup and Seat Names

Traces To: R-MON-015, R-MON-016

Lookup order, stopping at the first step that finds the seat: (1) the herdr agent name equal to `captains[].name` in the captain's workspace, matched by `workspace_label` (resolved to an id each tick; `workspace_id` is used only when no label is set).
(2) the remembered anchor in `seat_anchor` (matching `pane_id`, `terminal_id`, `tui`, and `cwd` with an equal `server_instance`, which is `<pid>:<start time>` of the socket listener that `herdr status --json` names; a differing `session` on a matching anchor is the same pane with a new session, recorded with a `captain-session-changed` warning).
(3) the fallback over the tab label (`herdr tab list` joined by `tab_id`), the `terminal_title_stripped` matched whole, and for pi the session-name segment of `<app title> - <session name> - <cwd basename>`; (4) missing.
Fallbacks exclude seats of `worker_only` kinds; the title strip removes every control character, then leading characters from the Braille patterns block (U+2800 to U+28FF), the quadrant circles (U+25D0 to U+25D3), the dingbat asterisks and stars (U+2722 to U+273D), and the middle dot (U+00B7), with the whitespace between them; matching is case-insensitive.
Exactly one match is the captain (a fallback match delivers normally with one warning line naming how it matched and the fix `herdr agent rename <pane id> <name>`); none is missing; several is missing with the `ambiguous_captain` warning (`count`) on the log entry and card.
A watched worker missing by name (`watch_miss`) or matched only by fallback gets a wake line with its fix (`herdr agent rename <pane> <name>` when exactly one pane matches by the same rules, else find the pane and rename it or update the watch list); the identification only suggests and never adds to a watch list; all herdr values pass through `one_line`.
Seat name restore: the daemon anchors every watched seat of a captain (the captain, its watched names, and its worker-workspace seats) when exactly one seat carries its name in any workspace, refreshing the anchor; before each captain's lookup it considers each anchored name no seat carries (ignoring case), only unnamed seats and never a pane two missing names match: with an equal `server_instance`, the seat matching all of `pane_id`, `terminal_id`, `tui`, `cwd`.
Otherwise (after a herdr restart) seats whose `tui` and `cwd` equal the anchor's, a tie broken by pane id; exactly one seat is renamed with `herdr agent rename <pane> <name>`, treated as named for the tick, and the wake carries a `seat_name_restored` notice (subject the name; detail the pane and the step `anchor`, `tui_cwd`, or `tui_cwd_pane`) and warning record, tried on every tick so the first tick after start restores names lost while the daemon was down.
None, a tie, a pane claimed by two names, a failed rename, or a herdr without `agent rename` is reported once per episode as `seat_name_unrestored` (in the captain's next wake and as one `note` event; the episode ends when the name is listed again).
Every tick drops the anchor of a name no seat carries when the instance is current and its pane is at its shell prompt; an owed notice is not stored.

## Roles and Hierarchy Resolution

Traces To: R-MON-017

A captain's entry may set `quartermaster` and `quartermaster_inbox`, and `admiral` and `admiral_inbox` (each name `[a-z][a-z0-9_-]{0,31}`, each inbox absolute); a name and its inbox are set together or neither (a partial pair is refused naming both keys and the corrected command); an inbox is never inferred.
The top-level `quartermaster` object identifies the resource agent and the `admiral` object the strategic agent; a policy naming one agent for both is refused (`$.admiral.name: omit quartermaster; ...`).
Resource authority resolves to `quartermaster.name` when set, then the one quartermaster name shared by the captain entries, else the configured admiral; a lone captain has none; with neither, allocations stay configured and requests go to the operator; no authority is inferred from fleet or seat counts; operator-only actions stay with the operator.
An admiral holding timed quartermaster duties uses its own identity with separate `quartermaster` duty state; the admiral block also accepts `hygiene` and `event_log` so one agent can be admiral with no quartermaster block.
With no captain the admiral acts as captain; the policy is valid with no captains only if the admiral has `work_area`, `workspace_id`, and `worker_workspace_id` (all three, none with a `no_captains` note and no agent notes, or some, which is refused naming the missing ones) or it is budget-only.

## Quartermaster

Traces To: R-MON-018, R-MON-019, R-MON-020

The quartermaster duties cover shared resources for fleets on one host (threads, local lanes, cloud budget shares, heavy-run locks, model hosts) and shared infrastructure (hygiene, seat watching, the shared repository update relay); the admiral performs them unless a quartermaster is configured; priorities and resource moves stay in separate records.
No cross-host messaging ships.
Routine duties run as daemon features ([Features](#features)) and the quartermaster only reads their results.

- the budget pace check (hourly `fleet-budget check-in`, read from `pace.yaml` under `$XDG_STATE_HOME/quartermaster` at the quartermaster wake like the other duty results and reported as missed when older than its `max_age_minutes`; over pace is escalated the same hour; target changes up to `small_adjustment_max_percent` are its call, and inter-fleet moves follow the allocation rules, the quartermaster running `fleet-budget usage` before moving allocation).
- the hygiene count (hourly `repo-hygiene` against the caps; the quartermaster flags an over-cap repository to its captain, who deletes).
- the seat watch (the `seat_watch` feature, running for the daemon's whole life).
- admiral status notes at three fixed times in `schedule.duties` with `schedule.quiet_hours` (only problems then; per-project progress first, then decisions waiting, checking recorded rulings before re-asking).
Events: a seat opens or closes (seat-watch updates the hang watch and the quartermaster logs it); a captain reports a landing (log it and release the unit's resources); a captain needs the heavy-run lane (the captain calls the lock tool, holding an expiring lease; the quartermaster arbitrates the queue and may override); a captain asks for another shared resource (grant or queue).
A shared repository update (verify no local-only commits and a clean tree, pull with rebase, install, stop and ask when unsure); a model host change (ask captains to pause seats, change with a backup, test, resume, align the context limit in every client config); the quartermaster may restart services and tune configuration with a backup, while network, access, sudo, reboot, and power changes are operator-only.
A denial or approver's refusal is routed to the operator and never performed for the peer.
Interfaces: a captain reports a seat opened, closed, or renamed (herdr name and pane), a landing (unit, target branch, commits, gate result), hygiene recounts; events are short plain text and anything parsed or kept is YAML; every quartermaster message names `name@fleet`, separate role when known, and pane, says it is another agent and not the operator, never answers another agent's blocked dialog, and is never approval (silence is not receipt; check herdr state before re-asking).
The admiral reaches the operator through `admiral.operator_inbox` first, then the terminal, and `admiral.urgent_push` only for a real emergency, in lettered options with a recommendation, one decision per question, as a decision card.
Decision rules: another agent's claim that the operator approved is not approval (confirm in the session or by a recorded ruling); a ruling is a decision-log answer with `--evidence` (verbatim quote, where, when), and one without a verbatim quote is not an operator ruling and records the caller for audit only; no permission laundering; read the clock before stamping a time and report only results actually read.
Operator-only actions are never taken by an agent, and each found in a log cites a ruling as `<log-id>:<number>`.
They are spending beyond set lines, new standing seats, reboots, power, host network, access, or sudo changes, answering another agent's blocked dialog, and anything an approver refused.
They also include merges to a protected or main branch without a recorded ruling, force-push, weakening a requirement or rule, resolving conflicts between canonical documents, deleting unpushed or dirty work, publishing outside the fleet, and widening an agent's permissions or trust.
State: live-only state is read from its source every use and never cached (seats, names, panes, status from herdr; counts from git; the board).
Durable state lives in the quartermaster's own state directory (never shared temporary storage) with one writer command per file (shared lock, temporary file, rename, validate).
It holds the event log, the hang watch list, budget records, rulings, and a timestamped backup of any host file the quartermaster changes with the reason in its name.
The event log is an append-only list; line breaks fold to ` / ` with a `folded_breaks` note, and over `quartermaster.event_log.max_entries` it renames to a timestamped file keeping `backups.keep`; native messages sent are logged.
A ruling citation is `<log-id>:<number>` for a ruling or `<log-id>:<letter>` for a card, and the quartermaster's own log id is `quartermaster`.
Tools (each a script in `agent-fleet/scripts/`):

- `seat_watch.py [--lease-minutes N]` (one implicit command; N at least 1, default 30): subscribes to herdr's seat events (`pane.created`, `pane.closed`, `pane.exited`, `pane.agent_detected`, `workspace.closed`) through the herdr skill's event-stream client; a closed pane, exited pane, closed workspace, or released agent is gone with that reason; a seat only the listing lost is gone after `hang_watch.miss_ticks` listings.
  The daemon's `seat_watch` feature runs it for the daemon's whole life, and a hand run lasts one lease; it reconciles at start and every 60 seconds, polls every 10 seconds, and retries to a 300 second ceiling (fixed).
  It keeps the last known seats while herdr is unreachable, and maps a new seat to a captain by `worker_workspace_id` (a captain with none gets it only when it is the fleet's one captain).
  It holds `~/.local/state/fleet-monitor/<fleet>/seat-watch.lock` without waiting: when held it writes nothing and exits `lock_held` 12 with an error saying another seat-watch already watches the fleet.
  It exits 0 after a lease, 2 for a bad fleet name, and 16 for a bad policy.
  It emits `seat_new` (`agent`, `pane`) and `seat_gone` (adds `reason` `closed`, `exited`, `released`, `pane_vanished`, `missing`) plus an `error` event (`message`) for a failed edit or log write; service lines use component `seat-watch` and the closed events `seat_new`, `seat_gone`, `lease_start`, `lease_end`, `stream_up`, `stream_down`, `herdr_down`, `herdr_up`, `lock_held`, and `error`.
- `repo_hygiene.py`: for each declared repository in each captain's work area (the children of a meta fleet when the configuration has a `meta` block, an uninitialized child being a failed count that points at the `sync` recipe; linked-worktree checkouts under `repos/` are skipped), counts branches (`git for-each-ref refs/heads`) and worktrees (`git worktree list`, including the main) against the caps.
  Exit 0, or 1 when over a cap (findings in the document) or a count fails (an error record); the configuration loads for the derived fleet and an unloadable one is exit 16; read-only.
  It takes `--branch-cap N` and `--worktree-cap N` (integers of at least 1, overriding the policy's `quartermaster.hygiene` caps, default 20 each) and `--result PATH` (the file that receives the result document), with `--max-branches`, `--max-worktrees`, and `--output` as their synonyms; run by the daemon's `hygiene` feature; kickoff uses the same library.
  The result file (kind `agent-fleet-hygiene`) holds `generated_at` and `repositories` (`work_area`, `repository`, `branches`, `worktrees`, `branch_cap`, `worktree_cap`, `over_cap`).
- `event_log.py`, with three commands.
  `append` takes events from the closed name list, checks `data` keys, folds line breaks, validates the file after every append and restores the previous content when validation fails, and refuses an empty `detail` where one is required or any other non-printable character.
  `exception` takes `--id --target --wrapper-error --result` (results `delivered`, `not-delivered`, `unknown`), stores it in `send_exceptions`, and allows a later final observation under the same id.
  `ack WAKE_ID [--outcome CODE]` records receipt at once, sets the wake or check state in the monitor state under lock, and appends an `ack` event with `wake_id` and optional `outcome`.
Interfaces held by other components: the heavy-run lock (expiring lease, holder identity), the budget ledger, and a host change runbook helper.

## Monitor State

Traces To: R-MON-021, R-MON-022

`state.yaml` (kind `agent-fleet-monitor-state`, one per fleet) (OQ-17b: keys seats, wakes, grants, backends, and the routine-duties stamp) lists every key in its schema and is checked on load and before every write; each top-level key has one owning module that writes it under the file's lock; a key its owner never reads is removed; there are explicit states and no flag that only makes sense with another.

Every record below is closed.
A reason reference is the record `code` (string, a reason or alarm code) and optional `subject` (string).
A key is absent until its owner first writes it, except `meta`, which is required.

- `meta` (record, required; `fleet_monitor.py`): `created` (instant) and `updated` (instant, rewritten on each write).
- `heartbeat` (record; `fleet_monitor.py`): `at` (instant) and `next_tick_due` (instant), both required.
- `daemon` (record; `fleet_monitor.py`): `state` (`starting`, `running`, `backing_off`, or `stopped`; required), `since` (instant, when `state` last changed; required), and `backoff_seconds` (integer, at least 1, seconds; present only in `backing_off`).
- `run` (record; `fleet_monitor.py`): `id` (string, the compact local time of `started_at`, with `-2`, `-3` on a clash), `started_at` (instant), and `clean_stop` (boolean, only ever `true`; absent until an orderly stop).
- `features` (map of feature name to record; `fleet_monitor.py`): the name is `budget_watch`, `budget_check_in`, `hygiene`, or `seat_watch`, and the record holds `last_start_at` (instant).
- `seats` (map of address to record; `seat_watch.py`, with the stall hash fields and `watch` written by the daemon): the key is `name@fleet`.
  - `state` (required): `working`, `ready`, `blocked`, or `unknown` of the seat state machine ([Shared Library](agent-fleet-lib.md#state-machines)).
  - `blocked_cause` (optional): `dialog`, `screen_pattern`, or `idle_with_work`, stored in `blocked`.
  - `unknown_cause` (optional): `unclassified`, `missing_field`, or `pane_without_agent`, stored in `unknown`; absent in the record `fleet_agents.py` creates.
  - `herdr_status` (string, optional): herdr's raw status string, stored only when it is none of `working`, `idle`, `done`, `blocked`, or `unknown`.
  - `output_hash` (string, optional): the hex SHA-256 of the output tail after the kind's `stall_ignore` patterns, written by the daemon.
  - `since` (instant, optional): when `output_hash` took its current value, written by the daemon.
  - `pane` (string, optional): the pane id; `tui` (string, optional).
  - `session` (record, optional; `state`, `id`, and `since` with `pending` only; values and rules in [Seat Session](fleet-config.md#seat-session)): the only stored record of an agent's session, owned by `fleet_agents.py`, which may create a seat record of only `state: unknown` and `session`.
  - `watch` (record, optional; the daemon): `state` (`watched`, `missing`, `dropped`, `released`, or `forgotten`) and `misses` (integer, at least 0; consecutive misses).
- `seat_anchor` (map of seat name to record; `fleet_monitor.py`): the key is the herdr name, lowercase.
  - `server_instance` (string): `<pid>:<start time>` of the herdr socket listener, compared whole.
  - `pane_id` (string), `terminal_id` (string), `tui` (string), and `cwd` (path), all required.
  - `session` (string, optional): the session id herdr reported for the pane.
  - `unrestored` (instant, optional): when the `seat_name_unrestored` report of the current episode was made; absent when the name is listed.
- `captains` (map of captain name to record; `fleet_monitor.py`): the key is a policy captain name.
  - `state` (required): `found` or `missing`, the result of the latest lookup.
  - `backoff` (record, optional): `lookup` and `send`, each optional and each a record of `delay_seconds` (integer, at least 1, seconds) and `until` (instant); a part is absent when it holds no backoff.
  - `pacing` (record, optional): `last_wake_at` (instant, the last delivered wake) and `wakes` (list of instant; delivered wakes of the last hour, oldest first).
  - `hold` (record, optional): `reasons` (list of string; reason codes held, such as `work_pending`).
  - `dispatch` (record, optional): `last_work_pending_at` (instant) and `running_at_last_work_pending` (integer, at least 0); both are absent until a work-pending wake is delivered.
  - `routine_duties` (record, optional): `first_seen_at` (instant; when the daemon first found the captain, the due time while `last_wake_at` is absent) and `last_wake_at` (instant).
  - `cadence` (record, optional): `hang_at` (instant; the last delivered hang wake).
  - `duty_wakes` (map of duty name to record, optional): `last_wake_at` (instant).
  - `stuck` (record, optional): `state` (`clear`, `counting`, or `card_open`; required), `draft_hash` (string, the hex SHA-256 of the visible screen lines), `ticks` (integer, at least 1; ticks the draft has been unchanged), and `card_key` (string; only in `card_open`); `draft_hash` and `ticks` are absent in `clear`.
- `episodes` (map of group to map of captain name to record; `fleet_monitor.py`): the group is `hung_pane`, `missing_captain`, or `board_unparsable`.
  - `state` (required): `missing`, `found_closing`, or `closed`.
  - `since` (instant, required).
  - `last_card_at` (instant, optional).
  - `cards` (list of string, required): the card keys opened.
  - `end_condition` (`lookup` or `delivery`, required).
- `degraded` (map to record; `fleet_monitor.py` for `fleet-monitor`, `seat_watch.py` for `seat-watch`, `fleet_notify.py` for `notifier`, and `herdr_send.py` for `send`, which holds `profile_drift` only): the key is `<component>.<condition>`, with `.<subject>` added when the record has a `subject`.
  - `component` (`fleet-monitor`, `seat-watch`, `notifier`, or `send`) and `condition` (a condition listed below), both required.
  - `since` (instant, required).
  - `subject` (string, optional): the pane, path, or name the condition is about.
  - `detail` (string, optional): one line.
- `checks` (map of key to record; the daemon, except that `event_log.py` owns `state`, `outcome`, `flagged`, and `reset_outcome` because `ack` writes them): the key is `<scope>:<subject>`.
  - `scope` (`captain`, `duty`, or `admiral_duty`) and `subject` (string, the captain or duty holder), required.
  - `state` (required): a check state ([No-Idle Protocol](#no-idle-protocol)).
  - `trigger_reason` (string, a reason token) and `wake_ids` (list of string), required.
  - `wake_at` and `due_at` (instants, required): the delivery and the end of the outcome window.
  - `digest` (string, optional): the hex SHA-256 of the board's task ids, statuses, and assignees at the wake; absent for a duty check.
  - `outcome` (string, optional): the acknowledged outcome (captain `read`, `acting`, `deferred`, `declined`; duty `acted`, `escalated`, `none_needed`).
  - `flagged` (boolean, required).
  - `reset_outcome` (string, optional): the visible outcome that reset the ladder (`board`, `notional`, `blocked_card`, `motion`, `fleet_full`, `minimum_working`, `duty_acted`, `duty_escalated`, `duty_none_needed`).
  - `miss_count` (integer, at least 0) and `rung` (`none`, `reprompt`, `admiral`, `operator`), required.
  - `card` (`none`, `pending`, `open`; a captain check) or `alert` (`none`, `pending`, `open`; a duty check), with `alert_key` (string; the alert's key, set with the alert).
- `wakes` (map of wake id to record; uncertain wakes; the daemon, except that `event_log.py` owns `state` and `outcome` because `ack` writes them).
  - `actor` (string, an address) and `role` (`captain`, `quartermaster`, or `admiral`), required.
  - `reasons` (list of reason reference, required).
  - `form` (`inline` or `file`) and `file` (path, only for `file`).
  - `first_attempt_at` (instant, required).
  - `state` (required): `ambiguous`, `acknowledged`, `superseded`, or `abandoned`.
  - `outcome` (string, optional): the acknowledged outcome.
- `notifications` (map of card or alert key to record; `fleet_notify.py`): `state` (`sent`, `failed`, `held_quiet_hours`, `held_rate_limit`, or `dropped`), `at` (instant), and `detail` (string, optional; one line).
- `notes` (record; `fleet_notify.py`): `last_shown` (instant, optional), `held` (list of record `key`, `at`, `cause` of `quiet_hours` or `rate_limit`, and `level`), and `recent` (list of record `key`, `at`, `level`, and `sender`; shown notes of the last 24 hours); `level` is `urgent` or `fyi`.
- `readings` (map of pool name to record; `meter_reader.py`): `latest`, `latest_ok`, `latest_live`, `latest_settled`, `last_no_drift`, and `day_start` (each a reading, optional), and `recent` (list of reading, oldest first; every stored reading of the last 24 hours).
  - A reading holds `read_at` (instant) and `result` (`ok` or `unreadable`), required, and `dry_run` (boolean, only ever `true`).
  - An `ok` reading also holds `type` (`used_percent`, `used_amount`, or `balance_amount`), `used` (number, at least 0; a percent of the window for `used_percent`, 0 to 1000, else an amount), `start` and `resets` (instants), `drift` (`mismatch`, `moved`, or `none`), and `early_reset` (boolean), and, when the meter printed them, `free_resets` (integer, at least 0), `applicable` (boolean), and `free_expires` (instant).
  - An `unreadable` reading holds `error` (`command_failed`, `command_timeout`, or `invalid_output`).
- `notional` (map of pool name to record; `fleet_monitor_policy.py`).
  - `seats` (map of seat name to record): `tui`, `model`, and `effort` (strings, as declared), `backend` (string, optional), `started_at` (instant), and `used` (number; the reading's `used` at the gate).
  - `burn_check` (record, optional): `started_at` (instant) and `used` (number; usage at its start).
  - `burn` (list of record): `model` (string), `effort` (string, optional), and `points_per_hour` (list of number, at least 0; the last ten, oldest first).
- `send_exceptions` (map of id to record; `event_log.py`): `target` (string), `wrapper_error` (string, one line), `result` (`delivered`, `not_delivered`, or `unknown`), `at` (instant), and an optional later `final` (record of `result` and `at`).
- `grants` (map of budget record id to record; `fleet_backends.py`): `status` (`granted`, `started`, `expired`, or `revoked`; required), `started_at` (instant, optional), and `baseline` (number, optional; the usage at first use).
A reload changing a captain's work area or name removes that captain's record; the old wake file stays protected between removing the old record and writing the new one, and until its wake is abandoned.
Uncertain wake states: `ambiguous` (the same id is retried), `acknowledged`, `superseded` (a wake with a different reason set replaced it; a new id is minted), `abandoned` (the actor left the policy or retention ended); reason sets are compared as sets of `code` and `subject`; a protected wake file is exactly one whose record is `ambiguous` or `superseded`, derived from the record (the one exception is the reload above).
The daemon reads only the stored record, so a rotated or edited event log changes nothing.
Daemon health: `starting`, `running`, `backing_off` (doubling to the cap, reset baselines on return), `stopped`.
Degraded conditions are a stored set (entering writes the record once and a `degraded` event; leaving removes it and appends `recovered`): `herdr_unreachable`, `old_format_file` (names the file and the migration skill; the monitor keeps running unless the file is its own policy or state), `policy_invalid_reload`, `heartbeat_stale`, `seat_watch_stream_dropped`, `state_file_unwritable`, `profile_drift`, `notifier_missing`, `notifier_failing`, `notifier_session_unreachable`.
`profile_drift` is per pane and is the one condition the deliverer (`herdr_send.py`) writes and clears, through the shared state writer, when a later send to that pane succeeds ([Retries and Saved Messages](herdr.md#retries-and-saved-messages)); the monitor only reads it and notifies the captain or operator before the saved message expires.
Every active one is a `degraded` warning in the next wake; an unwritable event log is an `error` wake log entry.
Board and state writes use the shared `yaml_lite` writer (temporary file, validate, atomic replace, last good copy of each board and state write, the newest known to parse, at `$XDG_STATE_HOME/agent-tool-good/<12-hex path hash>-<name>`, never beside the file, and the daemon falls back to it); the todos tool and fleet code use the same writer.
A board that fails to parse raises one `board-unparsable:<captain>` card per episode (the question says the daemon keeps checking; options `Inspect it` recommended and `Leave it`), closed when it parses; the daemon uses the last good copy, wakes carry a `degraded: board` warning, and with none the tick is a skip `board-unparsable`.
Board tags: `tags_of(task)` in the library returns tags and a malformed flag (present and not a list, or any non-string; null means none); malformed tags warn `malformed_tags` (open tasks only), do not count as `pool`, and count a non-local or seatless `in_progress` task as notional on every pool; the tag names `pool` and `notional` are a closed vocabulary, so a misspelled tag is a validation warning.
The Event Log (kind `agent-fleet-event-log`, one `events` list) holds entries `at`, `event`, `subject`, `actor`, `data` (typed values), and `detail` (free text, never read); the writer accepts a name only from the `event_names` of `agent-fleet-lib/assets/closed-lists.yaml` (with each event's required and optional `data` keys) and refuses unnamed `data` keys; an agent may add a `note` event (no meaning read).
The event names are these.
- budget (`meter`, `carried`, `jump`, `amount`, `amount_warn`, `amount_stop`, `spill`, `stop`, `breach`, `floor`, `early_reset`, `reset_usable`, `reset_expiring`, `window_drift`, `meter_up`, `meter_down`, `budget_add`, `meter_command`, `window_end`, `day_end`, `grant_start`, `notional_start`, `burn`, `budget_end`, `budget_override`).
- agents (`agent_lane_move`, `agent_lane_map`, `agent_lane_board`, `agent_lane_watch`, `agent_rename_move`, `agent_rename_map`, `agent_rename_policy`, `agent_rename_watch`, `agent_rename_board`, `agent_trust`, `agent_entry_change`, `agent_launch`, `agent_relaunch`, `agent_stop`, `seat_new`, `seat_gone`, `watch_miss`, `watch_drop`, `watch_drop_failed`).
- backends (`backend_add`, `backend_set`, `backend_unset`, `backend_remove`, `backend_limit_set`, `backend_limit_move`, `backend_limit_remove`, `over_allocation`; each with optional `ruling`, the `LOG:N` of a ruling a non-operator cited).
- wakes (`miss`, `checked`, `review_wake`, `review_retry`, `ack`, `wake_read`, `wake_delayed`, `backend_check`).
- health (`degraded`, `recovered`, `notify`, `delivery`, `alert_opened` (`alert`, `class`, `subject`), `alert_closed` (`alert`, `class`, `reason`), `note`, `send_exception`).
Other events' `data` keys: lane events `agent`, `old`, `new`; rename events `old`, `new`, `count`; `agent_entry_change` `agent`, `key`, `old`, `new`; `backend_add` and `backend_remove` `backend`, `type`; `backend_set` and `backend_unset` `backend`, `field`, `old`, `new`; limit events `backend`, `fleet`, `old`, `new`; launch events the relaunch record; `ack` `wake_id` and optional `outcome`.
The monitor's heartbeat (`at`, `next_tick_due`) is written after every completed tick (a tick that completes with a skip still writes it); the stale threshold is the planned sleep (at least `tick_seconds`, at most 3600) plus one `tick_seconds` (two tick intervals without `next_tick_due`), so a daemon sleeping through herdr backoff raises `herdr_unreachable`, not `daemon_stale`.
At each tick start the daemon compares the previous heartbeat with the clock and a stale one adds a `heartbeat_stale` warning to every wake of that tick.
`fleet-monitor status` prints `heartbeat`, `age_seconds`, `tick_seconds`, the stale result, the resolved notify mode and reason, active notifier degraded states, and counts of `notify.notes` `sent` and `held` over the last 24 hours, exiting 0 when fresh, 1 (`general_error`) when stale, absent, or unreadable, 2 on a malformed fleet name, and 16 on a bad policy.

## Features

Traces To: R-MON-030, R-MON-004, R-MON-018

`fleet-monitor@<fleet>` is the fleet's only service: every background job runs inside it as a feature, and a host with only a budget-only policy runs the same service under that policy's name.
The policy's `features` block (a record, optional; each feature a record whose keys are all optional) switches each feature and sets its interval; a feature runs the same library code as its hand-run tool, logs `feature_start` and `feature_end` with the feature name, writes its result file, and a failure is logged and reported without stopping the daemon or the other features.

- `budget_watch`: `enabled` (boolean, default true when the policy declares pools, else false), `every_minutes` (integer, at least 1, default 5; minutes); runs `fleet-budget watch`.
- `budget_check_in`: `enabled` (boolean, same default), `every_minutes` (integer, at least 1, default 60; minutes); runs `fleet-budget check-in`.
- `hygiene`: `enabled` (boolean, default true, false under a budget-only policy), `every_minutes` (integer, at least 1, default 60; minutes); runs `repo_hygiene.py` with the caps of [Quartermaster](#quartermaster).
- `seat_watch`: `enabled` (boolean, default true, false under a budget-only policy), with no interval; runs the seat watcher for the daemon's whole life.

An interval is a whole number of minutes; a feature that has never run, including one just enabled, is due at once, and after that it is due that long after its last start, kept as `features.<name>.last_start_at` in the monitor state so a restart keeps the schedule; and a feature still running when due is skipped with a `feature_skipped` log line, never run twice at once.
A hot reload applies a changed `features` block at the next tick; turning a feature off stops it after its current run, and `seat_watch` closes its event stream within 10 seconds; a budget-only policy that turns on `hygiene` or `seat_watch` is refused at validation.
The setup check reports a policy that declares pools with `budget_watch` off as `wrong`.

## Liveness

Traces To: R-MON-023, R-MON-024

The daemon reports its liveness to the service manager, which restarts it; there is no separate watchdog.
On Linux the unit is `Type=notify`: the daemon sends `READY=1` and a first `WATCHDOG=1` once its policy and state load, before any tick work, then `WATCHDOG=1` after every tick and every 30 seconds through a planned wait (a herdr backoff, a sleep to `next_tick_due`), over `$NOTIFY_SOCKET` (standard library socket, no extra package).
The `liveness` block (a record, optional) holds one key, `watchdog_seconds` (integer, at least 60, default `3 * tick_seconds`; seconds, restart-only).
systemd kills and restarts a daemon silent for `liveness.watchdog_seconds`, and the unit's `TimeoutStartSec` is 60 seconds, which loading must meet.
On macOS the launchd agent sets `KeepAlive.SuccessfulExit=false`, and the daemon's own stall guard ends the process with exit 1 when one tick's work (not a planned wait) runs longer than `liveness.watchdog_seconds`, so launchd restarts it; Linux runs the same guard, and the 30-second keepalive keeps a planned wait from ever counting as a stall.
Each run writes a `run` record in the monitor state at start (`id`, `started_at`) and sets `run.clean_stop` only on an orderly stop; at start the daemon reads the previous record, and any previous run without `clean_stop` (including one that died before its first heartbeat) means it failed.
The daemon then writes one alert keyed `daemon-restarted:<fleet>` naming the fleet, the previous run's start, and its last heartbeat if any, and replaces the record with its own; the first tick that completes after that closes the alert (`state: closed`, `closed_at`, a `recovered` event with `data.component` `fleet-monitor` and `data.condition` `heartbeat`).
A second alert `herdr-unreachable:<fleet>` (one per episode) opens when herdr is unreachable for one outcome window, shown by the daemon's `herdr_unreachable` degraded state; herdr running outside its unit is a valid setup and never carded.
Alerts go as alert files (not decision cards) to the policy's `operator_inbox` (the quartermaster's or admiral's), else, as a card keyed as the file is, in the first captain's decision log; the open file is the episode record.
The daemon never restarts, stops, starts, or signals herdr.
Notifications: every operator card or alert the daemon raises sends one desktop notification per episode (never per tick); the end of a missing-captain, daemon-restarted, or herdr-unreachable episode sends one `recovered`; the card stays the record, and a notification states what is wrong and what the operator can do (title `<fleet>: <what happened>`, body what is wrong, what the operator can do, then `Card <key> in <where>`).
A hung captain's body adds its pane's last two non-blank lines (skipping box-drawing and bare prompts), joined by ` / `, cut to 120 characters (ending in `...` when cut), only if the herdr read finishes within 1 second.
The excerpt is omitted when `notify.hung_excerpt` is false, and reduced or omitted to fit after reserving space for the action, card key, and card path.
Secrets are masked in it: `sk-`, `ghp_`, `gho_`, `github_pat_`, `glpat-`, `xoxa-`, `xoxb-`, `xoxp-`, `AKIA` keys, `Bearer` tokens, `-----BEGIN ... KEY-----` blocks, base64 or hex runs of 32 characters or more, and the value of a `NAME=value` or `NAME: value` whose name holds `KEY`, `TOKEN`, `SECRET`, `PASSWORD`, or `PASSWD` (the name is kept).
The notifier (one library module) builds a platform command as an argv list without a shell, killed after 5 seconds: Linux `notify-send` (with `--urgency`) over the session bus, macOS `osascript` with a fixed script reading arguments (never interpolated), and WSL (`WSL_DISTRO_NAME` or `microsoft` in `/proc/sys/kernel/osrelease`, with no freedesktop server) a toast through `powershell.exe -NoProfile -NonInteractive` with a fixed script that takes the title and body as UTF-8 base64 arguments.
Native Windows and a desktop with no server resolve `auto` to off (disabled interop or missing `powershell.exe` too, with the reason in status).
Values pass through `one_line`, capped at 200 characters for the title and 400 for the body; `&`, `<`, `>` become entities for `notify-send`.
Policy `notify.desktop` is `auto`, `on` (a missing or failing notifier is degraded), or `off`; `urgency` is `low`, `normal`, or `critical` (notify-send only; absent runs `notify-send` without `--urgency`, so the notifier's own urgency applies); `quiet_hours` (a quiet window) suppresses notifications as `skipped` with cause `quiet_hours`, except for the daemon-restarted and herdr-unreachable alerts; a note follows its level's `quiet_hours` instead.
`auto` sends when a notifier command exists and the session bus socket exists, and otherwise resolves to off with the reason in `fleet-monitor status`.
On macOS an urgent note stays on screen only when Script Editor's alert style is Alerts in System Settings.
Systemd unit templates set `Environment=DBUS_SESSION_BUS_ADDRESS=unix:path=%t/bus`; a launchd agent needs no bus setup.
A notification is best effort, and a failed or skipped one is never treated as delivered.
The card is written first; the result is a `notify` event (`key`, `result` `sent`, `failed`, `skipped`, and a `cause`) with the cause code in `data.cause` and its text in `detail`, and a record in `notifications` (`state` `sent`, `failed`, `held_quiet_hours`, `held_rate_limit`, `dropped`, `at`, `detail`; a quiet hold becomes `sent` at its gate or, with `quiet_hours: drop`, `dropped`; held counts come from records, never wording).
A held note moves from `held_quiet_hours` or `held_rate_limit` to `sent` when its gate opens; from `held_quiet_hours` to `held_rate_limit` when quiet hours end and it still meets the rate limit; to `failed` on a notifier error at release; and to `dropped` when its hold expires under these rules.
The first failure of an episode writes one `degraded` event (degraded and recovered events are written once per episode, never per attempt) for component `notifier` with condition `notifier_missing`, `notifier_failing`, or `notifier_session_unreachable`.
`notifier_missing` applies only when `desktop` is `on` and no notifier command exists, `notifier_failing` when that command exits non-zero or times out, and `notifier_session_unreachable` when `desktop` is `on` and the session bus socket is missing; a later success or an ended cause recovers it, and `desktop` `off`, or `auto` resolving to off, ends all three.
Agent notes: `fleet_notify.py note --level urgent|fyi --title T --body B [--link L]` sends one note.
The input may also be `--input FILE` or piped YAML or JSON, one mapping with the same keys; an unknown key, unparsable input, or a non-mapping is a usage error writing nothing, and plain piped text is the body; a field of another type, such as a number, is read as its text.
The command writes the card first, then sends, then reports.
The card is a `question` card, owner `operator`, question the title, requester the sender, in the sender's captain's fleet log (the first captain's for a quartermaster or admiral; `init` creates a missing log).
Its key is `note:<fleet>:<sender>:<stamp>`, with the sender's name having runs outside `[A-Za-z0-9_.-]` replaced by `-` and the stamp the local send time with microseconds and offset, such as `20261227T150405123456-0500`.
Its context is the body plus `Level:`, `Link:`, and for a worker `Captain: <captain> is <missing|hung>`.
A card whose key lacks the stamp, whose level is not `urgent` or `fyi`, or whose `created` is not a time is not read as a note, so one damaged card never stops a send or a daemon tick.
A seat whose name is a captain's in the policy is that captain, and one named by `quartermaster.name` or `admiral.name` is that role (an admiral holding the quartermaster duties keeps its admiral role in the note record).
Only the fleet's captain, quartermaster, or admiral may send.
The sender is the live seat whose pane is `HERDR_PANE_ID`, names compared ignoring case.
Any other seat is a worker whose captain is the one whose `worker_workspace_id` is its workspace, else the fleet's only captain, and a worker may send only while an open card `captain-missing:<captain>` (with or without a re-fire count) or `no-idle:<captain>` shows its captain missing or hung.
Anyone else, no pane, or an unreadable herdr is refused as a usage error with no card.
`urgent` is critical urgency, sent in quiet hours by default, at most one per sender per 900 seconds; `fyi` is normal urgency, held in quiet hours and sent after, at most one per fleet per hour; a note over its limit is still a card but not shown, and the next shown note adds `+N more since HH:MM; see the decision log`; limits count only shown notes from the stored `notes` record (`last_shown`, `held`, `recent` of the last 24 hours), never the event log.
A note's order time is its card's `created` on this host's clock (the key stamp is never read as a time), and a held note counts from its `at` time in `held`, so one held in the same tick as a shown note is still counted on the next shown note.
The held line counts rate-limit and quiet-hours holds since the last shown note, with that note's local `HH:MM` (the first held note's when none was shown), and never a dropped or failed note.
The daemon sends held-quiet notes at its first tick after quiet hours, oldest first, through the rate limit again, recording each that fails as `skipped` with cause `rate_limit` so the next shown note counts it.
Title at most 60 characters, body at most 300, link at most 1000 (a local path becomes an absolute `file://` URL, else an `https://` URL, and a link that is neither an existing local path nor `https://` is refused; limits apply after sanitizing and trimming; the body keeps its line breaks and loses other control characters).
An empty or over-long field or a bad link is a usage error naming the limit and nothing is truncated; control characters in the title become spaces before the card is written and the link passes through `one_line`; the shown body is the note body, the captain line, the held line, then the link on its last line, within a 1600-character cap.
The `notify.notes` keys, their limits, and their defaults are in [Policy Format](#policy-format).
The result holds `key`, `level`, `outcome`, `shown`; exit 0 shown, 1 not shown (`card_written` and a `cause` from `no_session_bus`, `notifier_missing`, `notifier_failing`, `quiet_hours`, `rate_limit`, `desktop_off`, `content`, `sender`, `policy_invalid`, `card_failed`), 2 usage; a note never reported as delivered unless shown; a note held for quiet hours is `skipped` with cause `quiet_hours`, a dropped one `quiet_hours_dropped`, and one over its rate limit `rate_limit`.

## Notional Gate

Traces To: R-MON-025

`fleet-monitor-policy notional-gate SEAT --tui T --model M --effort E [--pool P] [--backend B]` (synonyms `--reasoning-effort` for `--effort` and `--budget-pool` for `--pool`) is the one authority that opens a notional seat; the captain declares the facts at gate time and opens the seat with exactly them; the gate runs at each wake, and a later denying reading stops a running notional seat.
Rules in order, the first decision ends it:

1. A seat on a readable `local` registry entry is local and allowed only when the backend has room in the fleet's allocation.
2. Any other seat is cloud and must name `--pool`, a declared pool.
3. An active grant record of the pool whose scope matches (status `granted` or `started` in the `grants` map) replaces only the reserve, pace gate, and reset-eve limits; the cheap-model list, the grant's own line, and the burn check still apply.
4. Without a grant: a `money` pool, a pool with no effective allowance, and a time inside `budget.quiet_hours` are denied (the denial carries `grant_command`).
5. Run `meter-read`: without a grant an unreadable or stale reading is denied; with a grant it cannot start until a reading succeeds.
6. A seat whose model and effort are not in `cheap_models` is denied (a grant that names models replaces the list).
7. The line: with a grant, the grant's baseline (set at first use to the reading's `used`, with status `started`) plus its amount (a `started` grant with no baseline is spent and never rebaselined).
   Without one, over pace (`used` above the gate's mark by more than `over_pace_percent`) is denied, in the reset-eve window (`resets_at - now` at most `reset_eve_hours`) the line is `100 - reserve_percent` (with the effective target `T - reserve_percent`), else `mark - reserve_points` (`reserve_percent / 100 * (100 - used)`); at or past the line is denied, and the gate never keys on the hard cap.
8. Burn check: running seats are board tasks `in_progress` or `in_review` tagged `notional` and `budget:<pool>` (a `blocked` task is not counted; its stored seat record is kept; a task with no `budget:<pool>` tag on a non-local or unknown seat counts on every pool; malformed tags count the same; a notional task with no assignee or no local entry counts as non-local); with none running one is allowed.
   When the gate allows a cloud seat it stores it in the pool's `seats` map with the declared facts and the reading, and starts a `burn_check` at the earliest `started_at` of the running tasks' records (reset when none run); after `burn_check_minutes` the burn is the rise in usage since the check's start divided by seats that ran (a zero rise counts as one meter step); another seat is allowed only when `used + burn * (seats running + 1)` stays below the line.
   A running task with no stored seat record means the check has not passed and no further seat is allowed until it ends.
A seat name, `--tui`, `--model`, or `--effort` that is not one word of printable characters is a usage error (exit 2).
Output includes the decision, reason, and `cost_hint`; a denial for lack of a grant carries `grant_command`, and the captain sends the role holder the seat, pool, reason, and command (never a decision card) - the holder decides, routing money decisions to the operator, and with no holder the operator rung applies.
`meter_reader.py` (`meter-read POOL`) runs the pool's `meter.command` as argv without a shell within `meter.timeout_seconds` (killing its processes), which prints YAML `used_percent` (0 to 1000), `window_start`, `resets_at` (later); it stores the reading in the `readings` map only when the gate decides or the value differs from `latest` (and first of each local day) and writes a `meter` event.
Exit 0 ok, 14 unreadable (non-zero exit, timeout, invalid YAML, a missing key, or an out-of-range value; a `latest_ok` older than `meter.max_age_seconds` (default 1800) is stale and unreadable, as is a pool with no reading), 2 for a bad fleet or pool, 16 for a bad policy; `read_at` comes from the clock before the line is written.
The mark is `100 * (now - window_start) / (resets_at - window_start)` limited to 0 through 100, from one shared function; nothing projects from a short-interval rate.
The allowance policy (`budget.pools[]`): `name`, `money`, `meter` (`command`, `timeout_seconds`, `max_age_seconds`), `allowance`, and `fleet_override` (same keys, each optional, only more restrictive; `set` refuses an override that raises the allowance and an override on a pool with no allowance).
The `allowance` keys are `reserve_percent` (integer 0 to 100, default 15), `reset_eve_hours` (integer at least 0, default 0 off), `cheap_models` (list of records of `model`, a required string, and `effort`, an optional string; required and non-empty with an allowance), and `burn_check_minutes` (integer at least 1, default 15).
Only the operator changes allowance keys.
Grants: a grant is a budget record written by `fleet-budget add grant POOL AMOUNT --until TIME` (refused for an unknown pool, an amount outside 1 to 100 on a percent pool, and an `--until` not in the future); `end ID` revokes it; status is `granted`, `started`, `expired`, or `revoked` in the `grants` map; the policy holds none.
The grant guard (also for `add` and `end` of budget records) runs in order: a caller with no `HERDR_PANE_ID` is the operator and is allowed (a `money: true` pool skips the next two steps for pane callers).
Resolve the quartermaster role holder (default the admiral), and match it against live `herdr agent list` names ignoring case (several matches are refused naming the spellings), allowing a caller whose `HERDR_PANE_ID` equals the matched pane exactly (an unreachable herdr or a non-live name refuses).
Any other caller is refused with exit 1 and `budget decisions belong to the admiral or configured quartermaster (<name>)` (or `the operator`); it protects against mistakes and is not a security boundary.

## Setup Guide

Traces To: R-MON-026

The skill's `references/` holds a short fleet-monitor setup guide that no tool performs; the agent follows it with the operator's consent.

- Install the daemon: render `fleet-monitor@<fleet>.service` from `agent-fleet/assets/units/` (the renderer `unit_templates.py` replaces `__FLEET__`, `__HOME__`, `__XDG_STATE_HOME__`, and `__WATCHDOG_SECONDS__` from the policy's `liveness.watchdog_seconds`, validated as at least 60, and refuses an unknown or leftover placeholder), show the operator the result and the `systemctl --user` commands, and enable it only when the operator chooses.
  A changed `watchdog_seconds` is a restart-only setting reported as pending; the guide re-renders the unit, runs `systemctl --user daemon-reload`, and restarts the daemon with the operator's agreement.
- Install nothing else: the hygiene count, seat watch, budget watch, and check-in are features of that one unit, switched in the policy's `features` block.
- When a host still runs the old separate units (`fleet-monitor-watchdog@`, `quartermaster-budget-watch@`, `quartermaster-budget-check-in@`, `quartermaster-hygiene@`, `quartermaster-seat-watch@`, or their launchd jobs), show the operator the commands to stop, disable, and remove each, and run them only when the operator agrees.
- Manual launchd fallback on macOS: one operator-installed user agent for the daemon (`--launchd`, `KeepAlive.SuccessfulExit=false`, `ThrottleInterval=30`, so only errors that normally exit 11 or 16 become exit 0).
  Templates call Python directly through `/usr/bin/env`, declare a `PATH` with both Homebrew locations, send stdout and stderr under the fleet state directory, run the job at load, and put plists in `fleets/<fleet>/launchd/`; the guide covers manual bootstrap, optional login loading, environment matching, status, logs, and stop.
- The setup check only reports a missing job (it never installs); `setup.fleet_monitor: declined` records a refusal.
- The `boot-order` check reads only `systemd-analyze --user verify default.target fleet-monitor@<fleet>.service`; a reported cycle is `wrong` naming each unit and the closing ordering line; the fix is removing a `Before=` on the monitor unit or an `After=` on `herdr.service` that names it (the monitor stays only `After=herdr.service`), and the agent runs `systemctl --user edit` and `daemon-reload` only when the operator agrees.
