# Fleet Monitor

## Overview

This specification defines the fleet monitor daemon, its policy and features, wakes, the no-idle protocol and escalation ladder, the dispatch command and queue, the quartermaster duties and tools, liveness, notifications, the monitor state file, and the system log lines and message files the monitor writes.
The requirements are in [Requirements](../requirements/requirements.md).
Shared rules (file envelope, exit codes, repair, locks, seat state, output) are in [Shared Library](agent-fleet-lib.md); send rules are in [Safe Send](herdr.md); budget, backends, and the notional gate are in [Fleet Budget and Backends](fleet-budget.md).
Detection is deterministic and every prompt tells the captain to verify before acting.
Each skill tool is called by its installed path `python3 <skills root>/<skill>/scripts/<tool>`; the daemon resolves each tool's absolute path once at start and fails fast, as a configuration-fatal error, when one is missing.

## Daemon and Policy

Traces To: R-MON-001, R-MON-002

`fleet_monitor.py` (`fleet-monitor`, the daemon) does one tick at a time: read the fleet, evaluate wake conditions, maybe deliver one prompt, always log the decision.
The daemon holds `$XDG_STATE_HOME/agent-fleet/<fleet>/daemon.lock` without waiting, so a second monitor for the same fleet writes nothing and exits `lock_held` 12 with an error saying another monitor already runs for the fleet; `status` takes no lock.
`fleet_monitor_policy.py` (`fleet-monitor-policy`) is the one validating writer of `policy.yaml`: `show`, `get`, `set`, `unset`, `prompt`, `check`, and `notional-gate`; a direct edit never takes effect because start and reload validate.

- `set` takes one or more KEY VALUE pairs, applies them to one copy, validates once, and writes once (an odd count is a usage error); `set KEY --file PATH` (synonym `--from-file` for `--file`) takes one key and multi-line values.
- `unset` takes dotted keys (a setting, a section, or an indexed list item such as `captains.1`), removes them in the order given from one copy, validates once, and writes once, all or nothing; a key the policy does not hold changes nothing and succeeds; it refuses, writing nothing, a required key, a key under `budget.grants`, an operator-only budget key from inside a herdr pane, and any removal whose result is invalid.
- `prompt [KEY]` is read-only and prints each `prompt.*` key with its `key` and its `text` (empty when unset); an unknown key lists the valid ones.
- Setting a field at the next free index of a list adds an item (a captain is seeded from its `work_area`, with the first unused name of `captain`, `captain2`, and so on and the first unused worker workspace id of `w1`, `w2`, and so on, written as a list of one; an item of any other list, such as `schedule.duties`, starts empty, so one `set` gives all its required fields).
  Captain names are unique, and a worker workspace belongs to one captain ([Captain Workspaces](#captain-workspaces)).
- A removed setting reads as its schema default.

Both tools derive the fleet from `FLEET_MONITOR_FLEET` and take no fleet switch; everything the daemon owns is instanced by fleet, so several fleets share a host, each watching one herdr server.
Validation runs at write time, at daemon start (an invalid policy fails fast, visible in systemd), and at hot reload ([Hot Reload](#hot-reload)).
Layout: `policy.yaml` (with the seeded `policy-schema.yaml`) rides in the fleet's folder beside the fleet configuration file, the folder that `fleets.yaml` names for the fleet ([Fleet Configuration](fleet-config.md)).
Machine state (`state.yaml`, the lock files, the policy backups, and the generated launchd plists in `launchd/`) lives in `$XDG_STATE_HOME/agent-fleet/<fleet>/`, never in the tracked folder.
The systemd template unit `fleet-monitor@<fleet>.service` (`Type=notify`, `WatchdogSec=300`, `After=herdr.service`, `Restart=on-failure`, `RestartPreventExitStatus=11 16`) is started by hand, never by setup, and is the fleet's only unit (see [Features](#features)).
The policy keys, their types, and their defaults are in [Policy Format](#policy-format).
Every captain in the list gets the full wake evaluation against its own board, state, and cooldown; its long wakes go to its own inbox, which the mail tool resolves from its name ([Fleet Configuration](fleet-config.md#inboxes)).
The daemon and the tools it runs write history as structured lines to the system log (the systemd journal on Linux, the unified log on macOS); no history file exists.

## Policy Format

Traces To: R-MON-002, R-MON-023, R-MON-027, R-MON-030, R-MON-031, R-MON-032, R-MON-037, R-MON-038, R-MON-045, R-MON-046, R-MON-048

`policy.yaml` has kind `agent-fleet-policy`.
The format is defined once by its model in `contracts/`, generated to the schema `policy-schema.yaml` that the policy tool seeds beside the policy ([File Envelope](agent-fleet-lib.md#file-envelope)); the lists below state that model in the field-list notation of the same section.
Every record is closed, so a key not listed here is refused (a removed key is an old format, below), and each default applies only when the key is absent.
Two forms recur.

- argv: a list of strings, each non-empty, with the executable first; the daemon runs it without a shell and never splits a string.
- window: the record `start` and `end`, both required `clock` values; the window holds each time from `start` up to but not including `end`, passes midnight when `start` is later than `end`, and holds no time when they are equal.

A policy names an agent by its name only; every agent inbox is resolved by the tools from the layout.

A fleet policy requires `wake_delay_minutes`, `captains`, `gates`, `stall`, `prompting`, `evergreen`, and `hang_watch`; a budget-only policy ([Pools in Policy](fleet-budget.md#pools-in-policy)) takes each of them from its default.
Every other top-level key is optional.

- `wake_delay_minutes` (integer, at least 1, default 10; minutes): the one timer for every check; the daemon runs all its checks at each tick and sends a wake only when the checks find something that the captain, quartermaster, or admiral must be woken for.
- `regular_duties_minutes` (integer, at least 1, default 240; minutes): the interval of the `routine_duties` wake ([Wake Preconditions and Reasons](#wake-preconditions-and-reasons)).
- `quiet_hours` (window, optional; absent means no quiet window), `work_hours` (window, optional; absent means no work window), and `quiet_days` (list of `date`, optional): the fleet-wide windows, in local time; `quiet_hours` wins where the windows overlap.
- `urgent_push` (argv, optional): the global push command; absent or an empty list means no push, and the daemon runs it with the alert text as its last argument; it holds no secret (a meta repository tracks the policy): the argv calls a wrapper script or reads an untracked environment file under `$XDG_CONFIG_HOME/agent-fleet/` (`references/push-setups.md`), for an emergency in any window and for an urgent alert outside `quiet_hours` ([Alert Levels](#alert-levels)).
  The daemon sets `FLEET_ALERT_LEVEL` (`emergency` or `urgent`) in the command's environment, so the one command can map the level to the service's priority.
- `send.profile_drift_seconds` (integer, at least 1, default 300; seconds).
- `subagents.waiting_seconds` (integer, at least 0, default 7200; seconds): how long a waiting subagent counts ([Counting and Wake Section](fleet-budget.md#counting-and-wake-section)).
- `captains` (list of captain; empty only in a budget-only policy); a captain holds these keys.
  An admiral that acts as a captain is listed here like any captain.
  - `name` (name, required).
  - `work_area` (path, required): the captain's project work root.
  - `workspace_id` (string, optional) and `workspace_label` (list of string, optional): the herdr workspace of the captain, by id or by labels (compared ignoring case and resolved to ids each tick); a user may change the labels but not the id, or the reverse.
  - `worker_workspace_id` (list of string, optional) and `worker_workspace_label` (list of string, optional): the herdr workspaces of its workers, matched the same way; a single string under any of the three list keys is a list of one ([Captain Workspaces](#captain-workspaces)).
  - `admiral` (name, optional): the admiral that directs this captain.
- `admiral` (record, optional): `name` (name, required) and `urgent_push` (argv, optional; as the global command, and this one wins over it for a problem escalated to the admiral).
- `quartermaster` (record, optional): `urgent_push` (argv, optional; the push command for a problem escalated to the quartermaster, which wins over the global command); the agents themselves are named in `quartermasters`.
- `quartermasters` (list of name, optional, default empty): the ordered agents that act as quartermaster; the list may include a captain's own name ([Roles and Hierarchy Resolution](#roles-and-hierarchy-resolution)).
- `gates.min_other_agents_working` (integer, at least 0, default 1; 0 turns it off).
- `stall` (record): `seconds` (integer, at least 60, default 1800; seconds of unchanged output tail), `hash_lines` (integer, at least 1, default 20; tail lines hashed), `evidence_lines` (integer, at least 1, default 12; tail lines a stall wake carries).
- `hang_watch.miss_ticks` (integer, at least 1, default 3): the consecutive listings that lose a seat before it counts as gone.
- `prompting` (record): `cooldown_seconds` (integer, at least 0, default 300; seconds, the one limit on how often a captain is woken) and `stuck_input_ticks` (integer, at least 1, default 5; ticks).
- `no_idle.outcome_window_minutes` (integer, at least 1, default 10; minutes).
- `evergreen.min_units` (integer, at least 0, default 3): the unstarted pool tasks the board keeps.
- `schedule.duties` (list of duty, optional): a duty holds `name` (name, unique among duties), `at` (non-empty list of `clock` values, local time), `result_file` (string; absolute, or relative to `$XDG_STATE_HOME/quartermaster`), and `max_age_minutes` (integer, at least 1; minutes); no other key.
  Work that repeats at an interval uses `regular_duties_minutes`.
- `backups.keep` (integer, at least 1, default 10).
- `hygiene_cap` (integer, at least 1, default 20): the branch and worktree count per repository at which the hygiene run warns that stale items are building up; it is a signal and never a hard limit.
- `backend_check.every_seconds` (integer, at least 60, default 900) and `backend_check.limit_seconds` (integer, at least 1, default 60): the suspect-check keys, both seconds.
- `budget` (record, optional): the keys and types are in [Pools in Policy](fleet-budget.md#pools-in-policy); it holds the two budget timers `watch_minutes` and `check_in_minutes` ([Features](#features)).
- `notify.fire` (record, optional): the channels allowed in each window for urgent and FYI alerts ([Alert Levels](#alert-levels)); `work_hours`, `other` (outside both windows), and `quiet_hours` are each a list of channels from `urgent_notes`, `fyi_notes`, `monitor_desktop`, and `push`.
  The defaults are all four channels in `work_hours` and in `other`, and none in `quiet_hours`, where urgent and FYI notes are held until the window ends.
- `notify.emergency` (list of `monitor_desktop` and `push`, optional): the channels an emergency fires on, in every window; the default is both, and an empty list turns emergency notifications off.
  An emergency never reads `notify.fire`.
  Inverting a rule swaps lists.
- `prompt` (record, optional): the text added to every wake; each value is a string (multi-line allowed) whose absence or empty value adds nothing.
  `prepend` and `append` apply to every wake, and the records `captain`, `quartermaster`, and `admiral` each hold their own `prepend` and `append` for the wakes of that recipient.
  The text order is the global `prepend`, the recipient `prepend`, the wake body, the recipient `append`, the global `append`.
  Added text counts toward message length, and the built-in texts live in the daemon, with every wake keeping at least one pointer to the captain's "Handling a WAKE".

`liveness`, `features`, `work`, `log`, and `backends` are not policy keys: the watchdog is a constant ([Liveness](#liveness)), the background jobs have no switches ([Features](#features)), the ready-work rule is a constant, history goes to the system log, and the backend registry and its timeouts are fixed.
Operator-only budget keys (refused from inside a pane): every `budget.pools[]` entry's whole entry, `name`, `money`, `meter`, and `allowance`; `budget.over_pace_percent` and `budget.behind_pace_percent` are not operator-only.
These removed keys make a policy an old format, refused with a remedy naming `agent-fleet-migrate`.

- `tick_seconds`
- `features`
- `liveness`
- `work`
- `log`
- `backends`
- `hygiene`
- `event_log`
- `captains[].quartermaster`
- `admiral.operator_inbox`
- `admiral.work_area`
- `admiral.workspace_id`
- `admiral.worker_workspace_id`
- `admiral.workspace_label`
- `admiral.hygiene`
- `admiral.event_log`
- `quartermaster.name`
- `quartermaster.operator_inbox`
- `quartermaster.hygiene`
- `quartermaster.event_log`
- `hang_watch.file`
- `hang_watch.min_minutes_between_wakes`
- `prompting.max_prompts_per_hour`
- `prompting.duty_seconds`
- `prompting.check_in_delay_bound_seconds`
- `prompting.wake_file_ttl_seconds`
- `prompting.wake_file_retention_days`
- `no_idle.missing_captain_refire_hours`
- `schedule.duties[].every_minutes`
- `schedule.quiet_hours`
- `prompt.backend_pointer`
- `prompt.duties_pointer`
- `prompt.evidence_pointer`
- `prompt.header`
- `prompt.no_idle_violation`
- `prompt.review_pointer`
- `prompt.verify_pointer`
- `notify.desktop`
- `notify.urgency`
- `notify.hung_excerpt`
- `notify.quiet_hours`
- `notify.notes`
- `budget.quiet_hours`
- `budget.quiet_days`
- `budget.breach_margin_points`
- `budget.meter_down_reads`
- `budget.reset_expiry_days`
- `budget.reset_near_points`
- `budget.restop_points`
- `budget.small_adjustment_max_percent`
- `budget.pools[].coordinators`
- `budget.pools[].coordination_only`
- `budget.pools[].stop_mode`
- `budget.pools[].fleet_override`
- `budget.pools[].window_hours`
- `budget.pools[].amount_alert_percents`
- `budget.pools[].allowed_models`
- `budget.pools[].meter.step`
- `budget.pools[].meter.timeout_seconds`
- `budget.pools[].meter.max_age_seconds`
- `budget.pools[].allowance.burn_check_minutes`
- `budget.pools[].allowance.reset_eve_hours`
- `prompting.backlog_review_seconds`
- `prompting.review_seconds`
- `gates.running_review_max_agents`
- `quartermaster_captain`
- `captains[].inbox`
- `quartermaster_inbox`
- `admiral_inbox`
- `admiral.inbox`
- `quartermaster.inbox`
- `seats.local`
- `watchdog_startup_grace_seconds`
- a `budget` under `admiral` or `quartermaster`

## Captain Workspaces

Traces To: R-MON-048, R-MON-049, R-MON-050, R-MON-051, R-MON-052, R-MON-053, R-FLEET-012

One captain can run, and lead workers, across several herdr workspaces.
The keys `workspace_label`, `worker_workspace_id`, and `worker_workspace_label` of a `captains[]` entry each hold a list of unique strings:

- `workspace_label`: the labels of the workspaces where the captain runs, used instead of `workspace_id` when set.
- `worker_workspace_id`: the ids of the workspaces where its workers run.
- `worker_workspace_label`: the labels of more workspaces where its workers run.

The captain's own `workspace_id` stays one id.
A single string under any of the three keys is a list of one: the policy reader turns it into a one-item list in its in-memory view, with no error, and a read never rewrites the file.
`fleet_monitor_policy.py set` takes a comma-separated value for a list key, for example `set captains.0.worker_workspace_label alpha,beta`, and writes the list; a value repeated within one key is refused.

The daemon resolves every label on each tick through `herdr workspace list`, ignoring case, with the shared label resolver of [Fleet Workspaces](fleet-config.md#fleet-workspaces), so a label follows its workspace to a new id after a herdr restart.
A captain's worker workspaces are every `worker_workspace_id` plus every workspace a `worker_workspace_label` resolves to.
This one set is what captain lookup, the hang watch, the seat watch, and every view below use.
A worker workspace belongs to one captain.

Conflicts are errors for the captains they name, not for the policy:

- An id, or a label compared ignoring case, that two captains list as worker workspaces gives each named captain an `error` decision in that tick's log line with reason code `worker_workspace_claimed` (the workspace as `subject`, every captain named in the detail `captains`).
  Those captains run no no-idle and no missing-captain check that tick, and neither watches the workspace.
  The daemon, the other captains, and the seat watch keep running, and the seat watch notes the workspace, skips it, and keeps its lease.
- A captain name found in two of the captain's resolved workspaces is an `error` decision for that captain with reason code `captain_name_duplicate` (the name as `subject`, both workspaces in the detail `workspaces`); the daemon never guesses, and only that captain's tick stops.

A list that cannot be read, or a label that no herdr workspace carries, never fails the policy or the tick:

- A label that no herdr workspace carries is skipped with the warning `workspace_label_missing` for a `workspace_label` or `worker_workspace_label_missing` for a `worker_workspace_label` (the label as `subject`), and the other workspaces of the list keep working; no workspace is guessed from unrelated live agents.
- A list that cannot be read gives the warning `workspace_list_unreadable`.
  While it is unreadable, or a conflict holds, the captain's count of working workers is unknown, so its no-idle check is skipped with that warning and no hang is raised for the missing workers.

Each consumer reads the set this way:

- Captain lookup ([Captain Lookup and Seat Names](#captain-lookup-and-seat-names)) searches every resolved captain workspace, and a captain found in none is missing, with `captain_missing` naming every listed workspace in the detail `workspaces`.
- The hang watch assigns a seat to the captain whose worker workspaces hold the seat's workspace ([Hang Watch](#hang-watch)), and the seat watch does the same: it rereads its map on every listing, and when the map changes it reconciles, watching every live seat that its new captain does not yet list.
  A worker label that resolves to nothing is noted once and skipped, and the notes reach the captain's wake warnings.
- A pending-message sweep ends when the captain's name is listed in any resolved captain workspace; a label that does not resolve only adds its warning.
- Detected agents are registered from every resolved captain and worker workspace ([Fleet Workspaces](fleet-config.md#fleet-workspaces)), and a warning never blocks the workspaces that resolve.
- The backend capacity and usage views, the seat-start chooser, the budget watch's audience, the note sender's worker check, and the fleet rename's running-agent check ([Fleet Rename](agent-fleet.md#fleet-rename)) count the workers the daemon watches, label-only worker workspaces included.
  Each reads `herdr workspace list` once per call and resolves labels through the same resolver; a list that cannot be read, or a label herdr does not list, is noted, and a view never counts fewer workers silently.
  With an unreadable list, the seat-start chooser refuses a backend that has an allocation for the fleet, and otherwise counts only the fleet's own seats and says so; a chooser with no warning channel refuses too, and the notional gate passes its standard error as that channel.
  A label herdr does not list only adds a note, with or without a warning channel.

## Hot Reload

Traces To: R-MON-002, R-MON-027

The daemon and `seat-watch` follow [Live Configuration](agent-fleet-lib.md#live-configuration) for `policy.yaml` and the fleet configuration file; the daemon checks them before each tick's decisions, wake, and send.
An invalid edit is rejected, the last good policy keeps running, the `policy_invalid_reload` degraded condition is set and the error goes to the system log; a later valid edit clears the condition.
A reload that changes a captain's `work_area` or `name` resets that captain's state, and a reload never resets cooldown or cadence clocks.

## Hang Watch

Traces To: R-MON-003, R-MON-004, R-MON-029, R-MON-049

The hang watch is part of the daemon.
There is no watch list: it watches every seat that has an agent entry for the fleet, in any workspace, whose role is not a fleet role ([The Role List](fleet-roles.md#the-role-list)), plus any seat that holds an `in_progress` board claim for the fleet.
A seat in a fleet's folder with no agent entry gets a `seat_unlisted` warning in the captain's next wake; an outside helper is covered by giving it an agent entry.
A seat belongs to the captain whose worker workspaces hold its workspace ([Captain Workspaces](#captain-workspaces)), else the fleet's only captain.
It tracks agents by name, keyed with the pane id: when a name vanishes but a tracked pane persists under a new name the state carries over; when both are gone it is dropped.
When a tracked pane is still in herdr's pane listing but the agent list shows no agent for it (detection lost), the pane-id fallback keeps the saved agent while the pane's foreground process group is not its shell (`herdr pane process-info`; unreadable keeps the fallback); an agent shown outside the captain's scope is not a fallback and is dropped.
A seat that herdr no longer lists is counted in its seat record's `watch.misses` and is gone after `hang_watch.miss_ticks` consecutive listings; a seat that is gone is simply no longer watched.
A persistent watcher and an on-call agent are excluded from miss counting.
The reasons are `stall_likely` (a working pane's output tail unchanged for `stall.seconds` after removing the harness's `stall_ignore` patterns and hashing; a pane that looks idle is read first) and `blocked` (herdr reports `blocked`, or an idle or done pane matches the harness's `blocked_pattern`); hang wakes follow the general wake cooldown (`prompting.cooldown_seconds`) with no spacing of their own.
An agent's `in_progress` claim on the board is its expected state: when its seat ends, or it idles past `stall.seconds` while it still holds the claim, the captain's next wake lists `seat_ended_early` with the task id; it adds no record and no limit of its own.
Wakes are batched per captain: every stall and blocked reason in a tick goes into one wake, at most one per cooldown; a stall wake carries the last `stall.evidence_lines` non-blank lines of each agent's output tail; peers are tracked separately.
A hung pane that stays hung or unreadable for one outcome window sets the `hung_pane` degraded condition ([No-Idle Protocol](#no-idle-protocol)).
The seat state machine and its causes are in the shared library; the `seats` records here are the stored form.
Only the daemon writes `watch.misses`; the seat watcher keeps its own count in memory and reports through the seat's `state` and `seat_gone`.

## Wake Preconditions and Reasons

Traces To: R-MON-005, R-MON-006, R-MON-007, R-MON-031, R-MON-033, R-MON-034, R-MON-035, R-DISP-008

The preconditions, in order, are these.

- captain state (herdr `idle`, `done`, or `working`; any other is `captain_not_wakeable` with `detail.state`).
- input box empty (`input_not_empty`, or `input_unverified` with `detail.cause` `no_profile`, `no_frame`, `reflowing`).
- not compacting (the harness's `compacting` pattern, else `compacting_unverified` warning and satisfied).
- at least one reason (`no_reason`).
- cooldown (`prompting.cooldown_seconds`), the one limit on how often a captain is woken; hang wakes use it too.

A duty wake, the `routine_duties` wake, and the pace check-in wake ignore the cooldown since their own schedule limits them (Q-DUTY-COOLDOWN).
A working captain is woken like an idle one (its agent queues or steers the line), except for `work_pending`, which needs an idle captain (herdr reports `idle` or `done`); unsubmitted input is busy, not working.
The reasons:

- `work_pending`: the fleet is below `gates.min_other_agents_working`, the captain is idle, the fleet is not full, and ready work exists (a `pending` task assigned to an `agent`-type assignee whose `depends_on` tasks are all `done`; blocked tasks never count; no status counts as `pending`; unassigned pool tasks count against `evergreen.min_units`); it repeats under the cooldown; the captain is not counted as a worker.
  With no ready work no low-work reason exists and the backlog review rides `routine_duties`; there is no `backlog_review` reason.
  A fleet that is full holds it ([Fleet Budget and Backends](fleet-budget.md#counting-and-wake-section)).
  While the queue ([Dispatch and Queue](#dispatch-and-queue)) holds N items, the wake says `fleet full: N queued` in place of a prompt to dispatch more ready work.
  While a decision card whose `blocks` holds `fleet:<fleet>` is open, the daemon sends neither `work_pending` nor a low-work wake for that fleet.
- `routine_duties`: one combined wake every `regular_duties_minutes` carrying the check-in, backlog review, backlog cleanup, new-work search, blocked tasks, and running review; it is stamped `routine_duties.last_wake_at` and due at that plus the interval (or when the captain was first seen).
  It is checked on the one timer: when the interval has passed at a tick it is itself a reason to wake, and it joins any other wake of that tick.
  It is sent at once even while the captain is working (the line queues at the prompt), and it still defers to the input-box checks.
  The policy stores no preset name; setup stores the chosen minutes in `regular_duties_minutes` with the policy command, asking the cadence with presets `daily` (1440), `hourly` (60), `every-4-hours` (240, recommended default), and `other` (minutes).
- `stall_likely` and `blocked` (above).
- `stuck-input` is never a wake reason: a draft whose SHA-256 of the visible screen lines is unchanged for `prompting.stuck_input_ticks` ticks opens a decision card (a question) keyed `stuck-input:<captain>:<first 12 hex of the draft hash>` (`stuck.state` `clear`, `counting`, `card_open`; unchanged or changed drafts close and reopen as the machine says; only an empty box closes the card; an unverified box or an unwakeable captain leaves it open; Cursor reflow is neither empty nor a draft).
  The decision-log CLI runs with `--strict` and the captain's `AGENT_WORK_ROOT` and no `DECISION_LOG_FILE`.
  `stuck.draft_hash`, `stuck.ticks`, and `stuck.card_key` sit beside `stuck.state`; a changed draft closes the open card with closing reason `draft_changed` and returns to `counting`, and an empty box closes it with `box_empty`.
  The reason label `stuck_input` is used only for a stuck draft, and a decision-log initialization error uses its own code.

Blocked tasks, the running review, and the backlog review are wake content, never reasons (the routine-duties wake lists the blocked tasks, the running review, and the backlog review when they apply, and a `work_pending` wake lists the blocked tasks); the no-idle reminder rides the next wake of any reason, and `no_idle_violation` is not a reason.
A wake also lists, when they apply, a hygiene section (the stale branches and worktrees of the captain's repositories from the hourly hygiene run, only when something is stale), the tasks whose blocking decision card was answered (ready to unblock), and each `unread earlier wake: <path>`.
A duty wake instance has a `schedule` of duties and a `quartermaster` or `admiral` identity; the budget pace check-in is a wake on its own schedule (`budget.check_in_minutes`) and always wakes the first live agent of `quartermasters`, else the admiral ([Roles and Hierarchy Resolution](#roles-and-hierarchy-resolution)).
A duty has its run logged at start and finish and writes a result file (a relative `result_file` resolves under `$XDG_STATE_HOME/quartermaster`); the daemon wakes the assigned role with pointers; `status-note` goes to the admiral, others to the admiral or a configured quartermaster; a missing role logs `role_missing` (subject the role) instead of reassigning.
A duty is due when the latest `at` occurrence at or before now, on whatever day, is after its last wake (a never-woken one is due at the first occurrence after the state file's `meta.created`) (a spring-skipped time fires just after the gap, an autumn-repeated time on its first pass only).
A run that did not happen is logged as missed and reported; a result older than `max_age_minutes` when due adds a `duty_missed` warning (`<duty>: missed`) and sends an urgent notification ([Notifications](#liveness)); the duty's last wake time is `duty_wakes.<duty>.last_wake_at`.
Evergreen: each tick the daemon counts open unassigned tasks tagged `pool` (malformed tags are not counted; only a `pending`, unassigned `pool` task counts as unstarted, and a blocked pool task is paused and does not count toward `evergreen.min_units`); below `evergreen.min_units` it records a `pool_low` warning and adds a pool-low line to any wake.
Each tick's log line records the decision; an `under_dispatch` alarm is set when a `work_pending` wake follows another `work_pending` wake with no increase in running workers between them.

Memory pressure hold: active from the start, it delays only new starts, never running work.
Each tick the daemon samples the host, and dispatch reads the host again when it decides ([Dispatch and Queue](#dispatch-and-queue)).

- Linux (PSI memory): `some avg60` above 10 holds dispatch; `full avg10` above 5 also holds heavy runs; the hold releases after `some avg60` stays below 5 for 5 minutes.
  CPU PSI only delays heavy runs: while its `some avg60` is above 50, a heavy run waits.
- macOS (`kern.memorystatus_vm_pressure_level`): level 2 holds dispatch, level 4 also holds heavy runs, and the hold releases after 3 samples at level 1.
- A second trigger on either platform: free memory below the per-host `host_load.min_free_gb` of the fleet configuration.

A dispatch hold sends no `work_pending` wake, and a wake lists the hold under `held` so the captain starts nothing new; owner-directed work and seats of a fleet role bypass the hold.
A queued heavy run starts once the running one ends.
After 30 minutes held, the captain's next wake carries a report with the host's top memory users, and the quartermaster gets an urgent alert ([Alert Levels](#alert-levels)).
When the host gives no signal, dispatch continues and the daemon warns once.
The `pressure` record of the monitor state keeps the hold.

Host load limits: both come from the `host_load` block of the fleet configuration of the host ([File Format](fleet-config.md#file-format)) and apply only inside the policy's `work_hours`.
With `host_load.work_hours_max_working` set, the fleet counts as full at that many working agents (the count of [Counting and Wake Section](fleet-budget.md#counting-and-wake-section)), so the daemon holds `work_pending` and the captain is told the fleet is full; outside `work_hours` the limit does not apply.
With `host_load.heavy_run_lock` true, one heavy test run goes at a time through the heavy-run lock, and a second waits until the first ends.

## Wake Delivery

Traces To: R-MON-008, R-MON-009, R-MON-010, R-MON-037, R-MAIL-006

Allocate a unique wake id before rendering (the inbox id form: compact local time, sender name, subject slug; for a wake the slug is built from its first reason code), and render one body.
The first line is `WAKE: <reasons>` with `Wake id: <wake id>`, then a pointer to the standing verification instructions and any alarm name, evidence and duty results and blocked items, then the backend section, review and routine markers, the hygiene section, `unread earlier wake: <path>` lines, and warnings.
The policy's `prompt` text wraps the body in the order of [Policy Format](#policy-format).
Evidence, blockers, and warnings are inert: control characters pass through `one_line`, nothing reaches a shell, and each is prefixed ` | ` so a line starting `[agent` or `[operator` cannot imitate a header.
Reason tokens are the enumerated reasons, `duty:<name>`, or `<reason>:<agent>` (a name outside `[a-z][a-z0-9_-]{0,31}` uses the pane id).
Short wakes go inline (folded only when the path needs one line); long wakes write `<wake id>.md` (a message whose `from` is `fleet-monitor`, which is what makes a file a wake) in the captain's inbox and send `WAKE <path>: <reasons>; wake=<wake id>`; neither `WAKE` nor `REPORT` is a headerless exception.
The daemon sends through a private temporary `--file` payload: `herdr_send.py prompt --wait 0` (its unit sets `AGENT_FLEET_AGENT=fleet-monitor` and `FLEET_MONITOR_FLEET`) and never `--disable-working` or `--raw-fallback`; it refuses to start when `HERDR_ENV=1` or a pane id is set (the first guard would refuse every send); a repeated wake id is handled once.
Wake file lifecycle: only agents move wake files; the captain drains a delivered file into `read/`, and the daemon never moves, removes, or tidies one.
A wake that is superseded, or is not delivered, leaves its file unread in the inbox, and the next wake to that captain lists it as `unread earlier wake: <path>`.
A clean not-delivered result drops the saved pointer message and leaves the file; a failed drop or ambiguous delivery keeps the file and id and reports it, never leaving a dangling pointer.
The mail tool's move logs `wake_read` (`wake_id`, `reason` `read`).
A wake file has no `state` field and is never rewritten.
Wake file states are the folder (unread at the top, `read/` otherwise); the record's wake id is the file stem.
On any non-zero exit whose report has `kept: true` the daemon runs `herdr_send.py pending drop <message_id>`; at startup and before each wake it sweeps `pending drop --target <captain> --from fleet-monitor@<fleet>` (the sender filter) (a saved `fleet-monitor` message is stale because the daemon re-decides each tick); a sweep refused because the captain is missing stays pending until herdr lists the captain again in a workspace resolved by captain lookup.
A workspace list that cannot be read, or a label herdr does not list, also leaves the sweep pending.
Outcome handling by send report (`outcome`, `reason`, `retryable`, `stop`, `kept`; never wording):

- `sent`: start the cooldown.
- `usage_error`, `not_in_herdr`, `invalid_input`, a missing kind profile (`no_profile`, which fails before the save and drops nothing), or an ambiguous target, wrong agent kind (herdr's `kind`), agent-owned `run` target, or own pane: configuration-fatal, log and exit 16.
- `refused_retryable` or `target_not_ready`: drop the saved wake, log the skip, do not consume the cooldown, retry next tick (check for stuck input, a scrolled screen, a dialog, or an `unknown` status).
- `target_missing` and `target_invalid`: a missing captain (no agents found, not found) is a skip with backoff, a `captain_missing` log entry naming cause and remedy (`herdr agent name <name> not found in workspace <id>`), and the sweep stays pending; `message_dead` (another caller dropped or expired it) needs nothing.
- `herdr_error`: log, do not consume the cooldown, retry (drop only if `kept: true`; a failed send marks the saved message `dead` with reason `send_failed`); a persistent failed fleet read is backoff.
- `uncertain` (a timeout record or any result not classifiable as delivered or not delivered): the wake record stays `ambiguous`; a retry reuses the wake id (and file name), matches the reason set saved in the `wakes` record, and logs `review_retry` (`captain`, `wake_id`) in place of `review_wake`.
- `unconfirmed` (a prompt opened after the send; the text may have been entered there): never retried.
  The wake record stays `ambiguous` with `unconfirmed: true` and no retry, no `review_retry`, and no new wake for that captain, until a person reviews the pane and acknowledges, supersedes, or abandons it; the daemon skips with `send_ambiguous` (`send_outcome: unconfirmed`) and sends an urgent note to the owner naming the pane.
  A clean not-delivered result stays a first delivery that may mint a new id; a pending wake ends when it lands or a different reason set supersedes it, and a captain name or work-area change discards a pending retry; checks and ladder windows count one wake per id.
- any other exit (a crashed tool, a signal): drop only if `kept`, log the skip with the exit code, do not consume the cooldown, retry.
Failure classes: skip (log, no cooldown, retry); backoff (herdr unreachable: skip ticks, retry from the wake delay (`wake_delay_minutes`) doubling to 3600 seconds, send and sweep nothing, log each skip; on return reset the backoff, rerun the startup sweep, and re-establish stall baselines; systemd does not restart); config-fatal (log and exit 16, `RestartPreventExitStatus=11 16`; other unexpected exits restart).
A `herdr` call over 30 seconds is killed with its processes and counts as herdr unreachable; a `herdr_send.py` or decision-log call over 120 seconds is killed and logged as a timeout skip; these limits are fixed.
SIGTERM or SIGINT only requests a stop: the send under way finishes, no further captain is woken, the sleep is cut short, a `stopping` skip (`detail.why` the signal) and the state are saved, and the daemon exits 0 (143 for SIGTERM).
Each tick writes one structured line to the system log with `at`, `captain`, `decision` (`wake`, `skip`, `error`), `result`, and for a skip or error `reason` (`code`, `subject`, `detail` with keys from `state`, `cause`, `why`, `path`, `exit_code`, `send_outcome`, `workspace`, and the lists `workspaces` and `captains`) and `remedy` (`code` from `rename_pane`, `restart_agent`, `update_captain_name`, `trust_agent`, `fix_policy`, and `command` argv).
A remedy's display text is made from its code and never stored.
The line also holds these.

- `reasons` (`code`, `subject`).
- `warnings` (only `code` is required, with `subject`, `count`, `limit`, `age_seconds`, `message` optional; `degraded` carries an active degraded condition with the component as `subject` and the condition as `message`).
  The warning codes include `seat_unlisted`, `seat_ended_early`, `tail_unreadable`, `hang_batched`, `compacting_unverified`, `heartbeat_stale`, `pool_low`, `seat_name_unrestored`, `malformed_tags`, `duty_missed`, `degraded`, `workspace_conflict`, `workspace_label_missing`, `worker_workspace_label_missing`, `workspace_list_unreadable`, `undispatched_work`.
- `alarm` (`code` `under_dispatch`, `message`).
- `delivery_form`.
- `wake_file`.
- `send` (`wake_id`, `outcome`, `reason`, `exit_code`, `retryable`, `stop`).
- `held` (such as `work-pending: fleet full`).

The skip codes are `captain_not_wakeable`, `input_not_empty`, `input_unverified`, `compacting`, `board_unreadable`, `no_reason`, `role_missing`, `cooldown`, `captain_missing`, `captain_missing_backoff`, `send_missing_backoff`, `send_refused`, `send_ambiguous`, `herdr_unreachable`, `no_idle_miss_written`, `no_idle_operator_notified`, `no_idle_admiral_pinged`, `no_idle_cleared`, and `stopping`; readers match on `code`, never wording.
The error codes are `worker_workspace_claimed` and `captain_name_duplicate`.
A tick ends in exactly one result: `captain_missing`, `captain_missing_backoff`, `send_backoff`, `board_unreadable`, `skipped`, `delivered`, `not_delivered`, or `error`.
The captain's wake record in the state holds `state`, `backoff` (`lookup`, `send` each with `delay_seconds`, `until`), `pacing` (`last_wake_at`), `hold.reasons`, and `dispatch` (`last_work_pending_at`, `running_at_last_work_pending`; both absent until a work-pending wake is delivered, so never woken is told apart from last wake not work-pending by the time field); backoff doubling is capped by one wake delay, one hour, and the outcome window.
Restart: the daemon loads `state.yaml` and drops agents herdr no longer lists; cooldown and cadence clocks are timestamps and survive restarts.
The relaunch commands update the seat record under the state file's lock, and the daemon reads the file again on each tick.

## Captain Wake Procedure

Traces To: R-MON-011

On every wake the captain first runs `decision_log.py list --strict --status answered --since <previous wake time>` (no `--fleet`), applies each answer that changes dispatch or todos, and updates the board before dispatching.
A wake may end "no action" only after this order:

1. Mine the board, markers, and evergreen pool tasks first.
2. Decompose gated parents and dispatch the ungated parts with `fleet-dispatch` ([Dispatch and Queue](#dispatch-and-queue)).
3. Keep a ledger as proof of empty: each remaining item names a specific existing blocker (a decision-log card id checked with `decision-log check`; only `answered`, `closed_without_answer`, or error `card_missing` marks it stale; `open`, `deferred_due`, `interim` do not); an unnamable blocker is not a blocker, so dispatch now.
4. Alarm `under_dispatch` when fewer than the minimum eligible agents run and nothing was dispatched.
5. Resource caps get explicit GO-pings, never silent holds.
6. Every operator answer landing re-opens a scan.
7. A wake that finds no actionable work refills the board, queues labeled notional work, or adds a decision card whose `blocks` names `fleet:<fleet>`, asking for direction.
Evergreen pool: board tasks tagged `pool` (no pool file), pre-authorized, ungated, useful; keep at least `evergreen.min_units` unstarted (open and unassigned); an eligible idle agent (one whose role is not a fleet role, [The Role List](fleet-roles.md#the-role-list)) gets the top unit the same wake; refill by decomposing gated parents and mining "should also..." notes.
After a dispatch read the pane 3 to 5 times about 30 seconds apart (approval dialogs sit unseen) and again 5 to 10 minutes later; silence is not receipt.
The operator decision queue is the decision log at `{root}/_data/decisions.yaml` of the fleet folder (or `paths.decision_log`); it is the sole record of operator provenance, and no work product cites a decision-log identifier.
Every cut re-checks cards against landed work; every landed answer triggers the blocker-staleness scan.

## Dispatch and Queue

Traces To: R-DISP-001, R-DISP-002, R-DISP-003, R-DISP-004, R-DISP-005, R-DISP-006, R-DISP-007, R-DISP-008, R-DISP-009, R-MON-033, R-MON-034, R-MON-035, R-TASK-020, R-TASK-021

`fleet_dispatch.py` (`fleet-dispatch TASK TARGET [--heavy] [--goal]`, a script in `agent-fleet/scripts/`) is the only way a captain hands out work: no other tool starts a task for a seat or sends it a brief.
The fleet comes from `$FLEET_MONITOR_FLEET` ([Derived Values](agent-fleet-lib.md#derived-values)); there is no fleet switch.

- `TASK`: the id of a task on the fleet's board ([Task Management](task-management.md)).
- `TARGET`: a seat name (matched ignoring case; an agent entry whose role is not a fleet role) or a lane written `+<lane>` (a lane with at least one peer entry in this fleet).
- `--heavy`: the task starts a heavy test run.
- `--goal`: send the task as a goal when the target's harness supports goals (Q-GOAL-DISPATCH); the sent line is exactly `<goal.command> <task text>` with no `TASK:` prefix, and the harness's `requires` plugin is not checked here (the [setup check](agent-fleet.md#setup-check) does).
  The text keeps its line breaks and goes whole through safe send with `herdr_send.py prompt --goal`, which implies `--no-header`, with the target's `herdr_kind`; the slash-line rule, header fallback, folding, inbox hand-over, and splitting do not apply to it ([Sender and Header](herdr.md#sender-and-header), Q-GOAL-TEXT, Q-GOAL-LENGTH).
  A target whose harness has no `goal` record (for a lane, the chosen peer's harness) is sent the plain `TASK:` prompt instead, and the result carries a `goal_unsupported` note naming the harness; nothing is refused.

A usage error (exit 2) refuses and changes nothing: an unknown task (`task_not_found`), a task whose status is not `pending` (`task_not_pending`, naming the status), and a target that is no worker seat and no lane with peers (`target_unknown`, listing the valid targets).
No limit refuses.

Checks: one function (`dispatch.check`) reads the board, herdr, the monitor state, and the host once and returns the failing checks as `holds`; the command and the daemon's drain call it.

1. `dependencies_unmet`: a `depends_on` id of the task names a task that is not `done`.
2. `target_not_idle`: the seat's state is not `ready` ([State Machines](agent-fleet-lib.md#state-machines)) or herdr does not list it; for a lane, no peer is `ready`.
   A lane's chosen peer is its first `ready` peer in name order.
3. `fleet_full`: inside the policy's `work_hours`, the working count ([Counting and Wake Section](fleet-budget.md#counting-and-wake-section)) is at or above `host_load.work_hours_max_working`.
4. `pressure_hold`: the memory-pressure hold ([Wake Preconditions and Reasons](#wake-preconditions-and-reasons)), read again now, is `dispatch` or `heavy`.
5. `heavy_run`: only with `--heavy`: the hold is `heavy`, or CPU `some avg60` is above 50, or inside `work_hours` with `host_load.heavy_run_lock` true another heavy run holds the heavy-run lock.
6. `backend_full`: a backend lane check: the backend the target seat runs on (a lane's chosen peer's) has no spare thread under the fleet's limit, or a status other than `available` ([Backend Registry](fleet-budget.md#backend-registry)); an unreadable value never holds.
7. `budget_hold`: the budget gate of the seat's pools ([Seat Start](fleet-budget.md#seat-start)): an active `hold` record matches the seat, or a `stop` marker is set for the pool for the local date and the window in force.

Owner-directed work (a task that holds `directed_by`, [Owner-Directed Work](task-management.md#owner-directed-work)) bypasses `pressure_hold` and `budget_hold` and no other check; every other check is a hard limit that applies to it.

When no check fails and the target is idle, the command does one step under the board lock:

1. Set the task `in_progress` with the history entry's actor the seat (for a lane, the chosen peer) and `assignee` the seat or the lane, as [Claims](task-management.md#claims) states; with `--heavy` and the heavy-run lock in force, take the lock for the task, released when the task leaves `in_progress`.
2. Send the task through safe send ([Content Placement and Delivery](agent-fleet.md#content-placement-and-delivery)) to the seat, as the goal line under `--goal` and a supporting harness, else as the plain `TASK:` prompt.
3. Handle the send outcome by its report fields: `sent` ends the command with `outcome: dispatched`; an `uncertain` result leaves the task `in_progress` and stores a `sending` queue item with the saved `message_id`; an `unconfirmed` result does the same with `unconfirmed: true` and also reports it to the captain and the owner; any other result sets the task back to `pending` (the claim ends) and queues it.

Otherwise the command stores a `queued` item, logs `queue_add` (`task`, `target`, `holds`), and ends with `outcome: queued` and the `holds` list; exit 0.
A task has one item: a repeated call for a queued task replaces its `target`, `heavy`, and `goal` and keeps its `queued_at`; the drain sends the item the way the call that queued it would have, so a queued `--goal` is sent as a goal.

The queue is the `queue` key of the monitor state ([Monitor State](#monitor-state)), never a tracked file.
Each item names its target at queue time and the captain keeps routing by calling the command again.
The task's priority is read from the board at each use and is never stored in the item.
Item states and transitions:

- `queued`: waits for its target to be idle and every check to pass.
- `sending`: the brief went to safe send and its delivery is not known; the task is `in_progress`.
- (none) to `queued` on `queue`: the command found a failing check.
- (none) to `sending` on `uncertain`: the command's send was ambiguous.
- (none) to `sending` on `unconfirmed`: a prompt opened after the send; the item is stored with `unconfirmed: true` and the drain never retries it, so it stays until a person reviews the pane and the task changes (`task_changed`).
- `queued` to `queued` on `re_dispatched`: the command named the task again.
- `queued` to removed on `dispatched`: the command named the task and every check passed.
- `queued` to `sending` on `send_started`: the drain began the dispatch step above.
- `sending` to `sending` on `still_unknown`: the saved message is still ambiguous and the item is not `unconfirmed`; the drain retries it under [Retries and Saved Messages](herdr.md#retries-and-saved-messages).
- `sending` to removed on `delivered`: logs `queue_sent` (`task`, `target`, `agent`).
- `sending` to `queued` on `not_delivered`: the task goes back to `pending`.
- `queued` to removed on `task_changed` or `target_removed`: the task is gone or no longer `pending`, or the target left the agents map; logs `queue_drop` (`task`, `target`, `cause`).
- `sending` to removed on `task_changed` or `target_removed`, for an item with `unconfirmed: true` only: a person has reviewed the pane and the task is gone or no longer `in_progress`, or the target left the agents map; logs `queue_drop` (`task`, `target`, `cause`).

The daemon drains the queue at each tick, after it samples the host and before it evaluates wakes:

1. Settle each `sending` item by its saved message's outcome.
2. Drop each `queued` item that the transitions above remove.
3. Order the rest by the task's priority number (lower first; an absent priority is 5), then `queued_at` oldest first, then task id (`T-` ids by number, before any other id).
4. For each item in that order, run the checks with the counts as updated by the sends already made this tick; when none fails and the target is idle, run the dispatch step above as the sender `fleet-monitor` and log `queue_sent` on delivery.
   An item that fails a check stays queued and never blocks an item for another target; a target takes at most one item per tick, and a lane item goes to an idle peer of the lane.
   A queued heavy run therefore starts once the running one ends.

Priority 0 goes first through the order in step 3.
A refused or undelivered send of an item consumes no wake cooldown and the item is tried again at the next tick.
A seat that is `working` while no task `in_progress` on the board has it as claimant (a peer of a lane counts as the claimant of a lane task) carries the warning `undispatched_work` in the captain's wake; it is a warning, not a wake reason.

## No-Idle Protocol

Traces To: R-MON-012, R-MON-013, R-MON-014

The no-idle rule binds captains and the quartermaster, not workers; its full wording lives once in the skill's `SKILL.md` ("No idleness": limits come first, and ready work waiting for a thread is queued work, not idleness), and the daemon's prompts carry a short form pointing to it (`prompt.no_idle_violation` overrides the violation body).
Valid outcomes of a review wake are refill from directed sources (operator decisions, open issues, approved plans and specs, review findings on the captain's own work), labeled notional work (a board task tagged `notional`, plus `budget:<pool>` on every cloud notional task, cheap to review and discard, yielded to directed work at once), or a blocking card (a decision card with a non-empty `blocks`, captain as requester, escalated to the admiral and operator).
A captain never invents work.
The daemon opens a check only for a delivered captain wake while the fleet is below its minimum and not full, or for a quartermaster or admiral duty wake; reaching the minimum or becoming full clears a captain check without a miss.
Checks live in the `checks` map keyed `<scope>:<subject>` (`captain:<name>`, `duty:<holder>`, `admiral_duty:<holder>`); a record holds `scope`, `subject`, `state`, `trigger_reason`, `wake_ids`, `wake_at`, `due_at` (absolute), `digest`, `outcome`, `flagged`, `reset_outcome`, `miss_count`, `rung` (`none`, `reprompt`, `admiral`, `operator`), and `notified_at` (set when the operator rung sent its urgent notification); one wake counts once per id; all captain wakes share one ladder.
A change to the outcome window affects only checks opened afterwards.
Quartermaster and admiral duties have independent ladders; a miss is written once per outcome window (`no_idle.outcome_window_minutes`) and never per delivery attempt; the ladder survives restart.
At the first tick at or after `due_at`: a visible outcome resets the ladder (writing `checked`), else record a miss and take the next rung.
Visible outcomes are read live, never from the actor's claim: `board` (the digest of task ids, statuses, and assignees differs from the wake's), `notional` (a `notional` task created after the wake), `blocked_card` (a decision card the captain added after the wake whose `blocks` is non-empty, a card blocking `fleet:<fleet>` included), `motion`, `fleet_full`, `minimum_working`; for duties `duty_acted`, `duty_escalated`, `duty_none_needed`, recorded with `fleet_monitor.py ack WAKE_ID --outcome CODE`.
Pane status is never an outcome and an inert (rate-limited or capacity) pane takes misses like any wake with no outcome.
Captain ack outcomes are `read`, `acting`, `deferred`, `declined`; duty outcomes are `acted`, `escalated`, `none_needed`; any other type is a usage error listing the valid ones.
An outcome counts only if it names the checked wake id and follows that wake; `none_needed` counts only for a duty wake carrying no flag; a later different outcome appends a new `ack` event and replaces the stored one; the same outcome again is an `ignored` note (OQ-17f).
A duty wake is flagged when a result it carries has a flag needing action or is missing or stale, and a flagged duty result gives the wake reason `duty_flagged`, the check's `trigger_reason`, with the duty name as subject.
The check's `flagged` is true when the wake's reasons hold `stall_likely` or `blocked`, or, for a duty wake, when the daemon found a flag in a duty result.
The daemon reads only the result files' own fields: `pools[]` with `pool`, `flags`, and optional `flag`, and the file's age.
The flags are the budget check-in `pools[].flags` (the first as `flag`), a stalled or missing captain in the same tick's decision (a `stall_likely` or `blocked` reason or a `hang_batched` warning), and a `duty_missed` warning.
Unknown `flag` values and an unreadable result count as flags, and the daemon never writes an `ack`.
Check states: `no_check`, `window_open`, `reprompt_owed`, `admiral_notified`, `operator_notified`, `hung_before_wake`, and `reset` (record removed after mirroring); the `ack` command writes only `state`, `outcome`, `flagged`, and `reset_outcome`.
Deferral is never a miss: an input box that is not empty or unverified is a skip logged `input_not_empty` or `input_unverified`, and a draft that stays opens a stuck-input decision card (herdr exposes `focused` and no input recency, so the daemon defers on the input box check and records `focused`); an approval dialog is `blocked` and skips the wake as `captain_not_wakeable`, and a pane `blocked` or `unknown` for one outcome window is hung.
Ladder events (history only, written to the system log through the event writer): `review_wake` (`captain`, `reason`, `wake_id`, `agent`) on delivery, `checked` (`captain`, `reason`, `outcome`, `agent`), and `miss` (`count`, `captain`, `reason`, `rung`, `agent`); every rung writes its `miss` before acting.
Captain ladder by miss count `n`: 1, attach the firmer no-idle reminder and the missed outcome to the next captain wake of any reason (content, not a reason; the second window starts at that delivery); 2, notify the captain's admiral (needs `admiral`, else skip to the operator rung; a failed notification stays pending and is retried); 3 or more, or any miss when the pane is hung or unreadable, notify the operator.
An acting captain who is the admiral skips self-escalation and reaches the operator at miss 2.
A pane hung or unreadable (herdr `blocked` or `unknown`, or a failed read) for one outcome window, tracked in memory only, with no check open writes a `miss` with `reason: hung_unwoken`, `rung: operator` once per episode, sets the `hung_pane` degraded condition, sends the urgent notification (the pane was blocked or unknown before any delivered wake), and opens a check (`hung_before_wake`).
A captain missing for one full outcome window sets the `missing_captain` degraded condition and sends one urgent notification per episode (no admiral step; the daemon caps its retry for a missing captain at the outcome window; the daemon checks once at start whether `herdr agent rename --help` exits 0 and otherwise tells the operator to restart the agent under its configured name); finding the captain clears the condition.
The operator rung is an urgent note plus the push command through the fire rules ([Notifications](#liveness)); it adds no decision card and sets the check's `notified_at`.
Quartermaster ladder: at miss 1, a duty wake with reason `no_idle_violation`.
At miss 2, or any miss while its pane is hung or unreadable (or unwoken for a window), the operator rung runs once per episode, from the miss that reaches the operator until the next counted duty `ack`; it names the duty wake id and the miss count.
A failed push is only a `notify` event with result `failed` and never blocks the urgent note; an urgent note that cannot be sent marks the check not notified and retries with no further `miss`.
A pane hung before any duty wake writes one `miss` with `rung: operator` and `reason` `duty` (`admiral_duty` for strategic duties) and opens a duty check that holds the episode, and the notification says the pane hung before any delivered duty wake.
The ladder ends with the operator.
The miss count in the notification matches the `miss` event.
Captain conditions: `hung_pane`, `missing_captain`, and `board_unparsable` are degraded conditions keyed by captain, each with an `end_condition` (`lookup` or `delivery`) on the condition.
Entering one logs once to the system log (and sends an urgent notification where [Notifications](#liveness) lists it); leaving it logs a recovery line.
A `missing_captain` or `hung_pane` condition waits for a successful lookup or a delivered wake, per `end_condition`; a condition that changes class keeps its first class; a restarted monitor clears the conditions it set and sets them again when they still hold.

## Captain Lookup and Seat Names

Traces To: R-MON-015, R-MON-016, R-MON-050

Lookup order, stopping at the first step that finds the seat: (1) the herdr agent name equal to `captains[].name` in the captain's workspaces, matched by `workspace_id` or by the `workspace_label` list (each label resolved to an id each tick, and every resolved workspace searched): when one finds no workspace the other is used, and when they name two different workspaces the daemon warns each tick (`workspace_conflict`) naming both.
A captain name found in two of the workspaces is an error for that captain ([Captain Workspaces](#captain-workspaces)).
(2) the remembered anchor in `seat_anchor` (matching `pane_id`, `terminal_id`, `harness`, and `cwd` with an equal `server_instance`, which is `<pid>:<start time>` of the socket listener that `herdr status --json` names; a differing `session` on a matching anchor is the same pane with a new session, recorded with a `captain-session-changed` warning).
(3) the fallback over the tab label (`herdr tab list` joined by `tab_id`), the `terminal_title_stripped` matched whole, and for pi the session-name segment of `<app title> - <session name> - <cwd basename>`; (4) missing.
Fallbacks exclude seats whose role is a fleet role; the title strip removes every control character, then leading characters from the Braille patterns block (U+2800 to U+28FF), the quadrant circles (U+25D0 to U+25D3), the dingbat asterisks and stars (U+2722 to U+273D), and the middle dot (U+00B7), with the whitespace between them; matching is case-insensitive.
Exactly one match is the captain (a fallback match delivers normally with one warning line naming how it matched and the fix `herdr agent rename <pane id> <name>`); none is missing; several is missing with the `ambiguous_captain` warning (`count`) on the log entry and card.
A worker missing by name or matched only by fallback gets a wake line with its fix (`herdr agent rename <pane> <name>` when exactly one pane matches by the same rules, else find the pane and rename it); the identification only suggests; all herdr values pass through `one_line`.
Seat name restore: the daemon anchors every watched seat of a captain (the captain and the seats of [Hang Watch](#hang-watch)) when exactly one seat carries its name in any workspace, refreshing the anchor; before each captain's lookup it considers each anchored name no seat carries (ignoring case), only unnamed seats and never a pane two missing names match: with an equal `server_instance`, the seat matching all of `pane_id`, `terminal_id`, `harness`, `cwd`.
Otherwise (after a herdr restart) seats whose `harness` and `cwd` equal the anchor's, a tie broken by pane id; exactly one seat is renamed with `herdr agent rename <pane> <name>`, treated as named for the tick, and the wake carries a `seat_name_restored` notice (subject the name; detail the pane and the step `anchor`, `harness_cwd`, or `harness_cwd_pane`) and warning record, tried on every tick so the first tick after start restores names lost while the daemon was down.
None, a tie, a pane claimed by two names, a failed rename, or a herdr without `agent rename` is reported once per episode as `seat_name_unrestored` (in the captain's next wake and as one `note` event in the system log; the episode ends when the name is listed again).
Every tick drops the anchor of a name no seat carries when the instance is current and its pane is at its shell prompt; an owed notice is not stored.

## Roles and Hierarchy Resolution

Traces To: R-MON-017

A captain's entry may set `admiral` (a name `[a-z][a-z0-9_-]{0,31}`); each agent's inbox is resolved from its name ([Fleet Configuration](fleet-config.md#inboxes)).
The top-level `admiral` record identifies the strategic agent and the `quartermasters` list the resource agents.
The policy's `quartermasters` is an ordered list of agent names that may include a captain's own name; any listed agent passes the budget guard, and a resource wake (the pace check-in and the quartermaster duties) goes to the first live listed agent.
An empty list means the admiral, and an empty list with no admiral means the captain; with none of these, allocations stay configured and requests go to the operator; no authority is inferred from fleet or seat counts; operator-only actions stay with the operator.
An admiral holding timed quartermaster duties uses its own identity with separate `quartermaster` duty state.
An admiral that acts as a captain is listed in `captains` like any captain, and its `admiral` record keeps only `name` and `urgent_push`.
A policy with no captains is valid only when it is budget-only.

## Quartermaster

Traces To: R-MON-018, R-MON-019, R-MON-020, R-MON-047

The quartermaster duties cover shared resources for fleets on one host (threads, local lanes, cloud budget shares, heavy-run locks, model hosts) and shared infrastructure (seat watching, the shared repository update relay); the admiral performs them unless a quartermaster is configured; priorities and resource moves stay in separate records.
No cross-host messaging ships.
Routine duties run as daemon features ([Features](#features)) and the quartermaster only reads their results.

- the budget pace check (`fleet-budget check-in` every `budget.check_in_minutes`, which always wakes the quartermaster and is read from `pace.yaml` under `$XDG_STATE_HOME/quartermaster` at that wake; over pace is escalated the same hour; target changes up to a fixed small-adjustment bound are its call, and inter-fleet moves follow the allocation rules, the quartermaster running `fleet-budget usage` before moving allocation).
- the hygiene run (hourly `repo-hygiene`; its stale list goes to the captain in the captain's next wake, and the captain deletes).
- the seat watch (the `seat_watch` feature, running for the daemon's whole life).
- admiral status notes at three fixed times in `schedule.duties` with the fleet-wide `quiet_hours` (only problems then; per-project progress first, then decisions waiting, checking recorded rulings before re-asking).
Events: a seat opens or closes (seat-watch updates the hang watch and the quartermaster logs it); a captain reports a landing (log it and release the unit's resources); a captain needs the heavy-run lane (the captain calls the lock tool, holding an expiring lease; the quartermaster arbitrates the queue and may override); a captain asks for another shared resource (grant or queue).
A shared repository update (verify no local-only commits and a clean tree, pull with rebase, install, stop and ask when unsure); a model host change (ask captains to pause seats, change with a backup, test, resume, align the context limit in every client config); the quartermaster may restart services and tune configuration with a backup, while network, access, sudo, reboot, and power changes are operator-only.
Seat model and effort: the quartermaster changes a running seat's model or effort with the harness definition's `model_command` or `effort_command` ([Harness Definitions](fleet-config.md#harness-definitions)), the placeholder filled with the wanted value.
The command goes through safe send as one slash command on its own, one command per send ([Sender and Header](herdr.md#sender-and-header)), and only between turns, when the seat is not working; the quartermaster then reads the pane to confirm that the new model or effort took effect.
A denial or approver's refusal is routed to the operator and never performed for the peer.
Interfaces: a captain reports a seat opened, closed, or renamed (herdr name and pane), a landing (unit, target branch, commits, gate result), hygiene recounts; events are short plain text and anything parsed or kept is YAML; every quartermaster message names `name@fleet`, separate role when known, and pane, says it is another agent and not the operator, never answers another agent's blocked dialog, and is never approval (silence is not receipt; check herdr state before re-asking).
The admiral reaches the operator through the decision log for anything the operator must rule on (lettered options with a recommendation, one decision per question, as a decision card) or the terminal, and through `admiral.urgent_push` only for a real emergency; alerts go as [Notifications](#liveness) lists.
Decision rules: another agent's claim that the operator approved is not approval (confirm in the session or by a recorded ruling); a ruling is a decision-log answer with `--evidence` (verbatim quote, where, when), and one without a verbatim quote is not an operator ruling and records the caller for audit only; no permission laundering; read the clock before stamping a time and report only results actually read.
Operator-only actions are never taken by an agent, and each found in a log cites a ruling as `<log-id>:U-<hex>`.
They are spending beyond set lines, new standing seats, reboots, power, host network, access, or sudo changes, answering another agent's blocked dialog, and anything an approver refused.
They also include merges to a protected or main branch without a recorded ruling, force-push, weakening a requirement or rule, resolving conflicts between canonical documents, deleting unpushed or dirty work, publishing outside the fleet, and widening an agent's permissions or trust.
State: live-only state is read from its source every use and never cached (seats, names, panes, status from herdr; counts from git; the board).
Durable state lives in the quartermaster's own state directory (never shared temporary storage) with one writer command per file (shared lock, temporary file, rename, validate).
It holds budget records, rulings, and a timestamped backup of any host file the quartermaster changes with the reason in its name.
Events are structured lines in the system log, never a file; line breaks fold to ` / ` with a `folded_breaks` note; native messages sent are logged.
A ruling citation is `<log-id>:U-<hex>` for a ruling or `<log-id>:D-<hex>` for a card, and the quartermaster's own log id is `quartermaster`.
Tools (each a script in `agent-fleet/scripts/`):

- `seat_watch.py [--lease-minutes N]` (one implicit command; N at least 1, default 30): subscribes to herdr's seat events (`pane.created`, `pane.closed`, `pane.exited`, `pane.agent_detected`, `workspace.closed`) through the herdr skill's event-stream client; a closed pane, exited pane, closed workspace, or released agent is gone with that reason; a seat only the listing lost is gone after `hang_watch.miss_ticks` listings.
  The daemon's `seat_watch` feature runs it for the daemon's whole life, and a hand run lasts one lease; it reconciles at start and every 60 seconds, polls every 10 seconds, and retries to a 300 second ceiling (fixed).
  It keeps the last known seats while herdr is unreachable, and maps a new seat to a captain by its worker workspaces, and reconciles when that map changes ([Captain Workspaces](#captain-workspaces)) (a captain with none gets it only when it is the fleet's one captain).
  It holds `$XDG_STATE_HOME/agent-fleet/<fleet>/seat-watch.lock` without waiting: when held it writes nothing and exits `lock_held` 12 with an error saying another seat-watch already watches the fleet.
  It exits 0 after a lease, 2 for a bad fleet name, and 16 for a bad policy.
  It emits `seat_new` (`agent`, `pane`) and `seat_gone` (adds `reason` `closed`, `exited`, `released`, `pane_vanished`, `missing`) plus an `error` event (`message`) for a failed edit or log write; service lines use component `seat-watch` and the closed events `seat_new`, `seat_gone`, `lease_start`, `lease_end`, `stream_up`, `stream_down`, `herdr_down`, `herdr_up`, `lock_held`, and `error`.
- `repo_hygiene.py`: for each declared repository in each captain's work area (the children of a meta fleet when the configuration has a `meta` block, an uninitialized child being a failed count that points at the `sync` recipe; linked-worktree checkouts under `repos/` are skipped), lists its stale items and counts its branches and worktrees.
  Stale items are local branches merged into the default branch, and worktrees whose branch is merged or gone; the counts are `git for-each-ref refs/heads` branches and `git worktree list` worktrees, including the main.
  A repository is flagged whenever it has stale items; a count above the cap only warns that stale items are building up, and the daemon writes an over-cap line to the system log.
  It prints one YAML document to its standard output with, per repository, `work_area`, `repository`, `branches`, `worktrees`, `stale_branches`, `stale_worktrees`, and `over_cap`, and writes no result file.
  Exit 0, or 1 when a repository is flagged (findings in the document) or a count fails (an error record); the configuration loads for the derived fleet and an unloadable one is exit 16; read-only.
  It takes one `--cap N` (an integer of at least 1, overriding `hygiene_cap`, default 20); the daemon's `hygiene` feature runs it hourly and carries each repository's stale list to its captain as the hygiene section of the next wake; kickoff uses the same library.
- `fleet_monitor.py ack WAKE_ID [--outcome CODE]` records receipt at once, sets the wake or check state in the monitor state under lock, and writes an `ack` line to the system log with `wake_id` and optional `outcome`.
Interfaces held by other components: the heavy-run lock (expiring lease, holder identity), the budget ledger, and a host change runbook helper.

## Monitor State

Traces To: R-MON-021, R-MON-022, R-DISP-005

`state.yaml` (kind `agent-fleet-monitor-state`, one per fleet, in the fleet's state directory) is checked on load and before every write.
Each top-level key has one owning module, named below, that writes it under the file's lock; the owner is documented here and no test enforces it.
A key its owner never reads is not stored, and there is no flag that only makes sense with another.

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
  - `output_hash` (string, optional): the hex SHA-256 of the output tail after the harness's `stall_ignore` patterns, written by the daemon.
  - `since` (instant, optional): when `output_hash` took its current value, written by the daemon.
  - `pane` (string, optional): the pane id; `harness` (string, optional).
  - `session` (record, optional; `state`, `id`, and `since` with `pending` only; values and rules in [Seat Session](fleet-config.md#seat-session)): the only stored record of an agent's session, owned by `fleet_agents.py`, which may create a seat record of only `state: unknown` and `session`.
  - `watch` (record, optional; the daemon): `misses` (integer, at least 0; consecutive listings that lacked the seat).
- `seat_anchor` (map of seat name to record; `fleet_monitor.py`): the key is the herdr name, lowercase.
  - `server_instance` (string): `<pid>:<start time>` of the herdr socket listener, compared whole.
  - `pane_id` (string), `terminal_id` (string), `harness` (string), and `cwd` (path), all required.
  - `session` (string, optional): the session id herdr reported for the pane.
  - `unrestored` (instant, optional): when the `seat_name_unrestored` report of the current episode was made; absent when the name is listed.
- `captains` (map of captain name to record; `fleet_monitor.py`): the key is a policy captain name.
  - `state` (required): `found` or `missing`, the result of the latest lookup.
  - `backoff` (record, optional): `lookup` and `send`, each optional and each a record of `delay_seconds` (integer, at least 1, seconds) and `until` (instant); a part is absent when it holds no backoff.
  - `pacing` (record, optional): `last_wake_at` (instant, the last delivered wake).
  - `hold` (record, optional): `reasons` (list of string; reason codes held, such as `work_pending`).
  - `dispatch` (record, optional): `last_work_pending_at` (instant) and `running_at_last_work_pending` (integer, at least 0); both are absent until a work-pending wake is delivered.
  - `routine_duties` (record, optional): `first_seen_at` (instant; when the daemon first found the captain, the due time while `last_wake_at` is absent) and `last_wake_at` (instant).
  - `duty_wakes` (map of duty name to record, optional): `last_wake_at` (instant).
  - `stuck` (record, optional): `state` (`clear`, `counting`, or `card_open`; required), `draft_hash` (string, the hex SHA-256 of the visible screen lines), `ticks` (integer, at least 1; ticks the draft has been unchanged), and `card_key` (string, the decision card's key; only in `card_open`); `draft_hash` and `ticks` are absent in `clear`.
- `degraded` (map to record; `fleet_monitor.py` for `fleet-monitor`, `seat_watch.py` for `seat-watch`, `fleet_notify.py` for `notifier`, and `herdr_send.py` for `send`, which holds `profile_drift` only): the key is `<component>.<condition>`, with `.<subject>` added when the record has a `subject`.
  - `component` (`fleet-monitor`, `seat-watch`, `notifier`, or `send`) and `condition` (a condition listed below), both required.
  - `since` (instant, required).
  - `subject` (string, optional): the pane, path, or name the condition is about.
  - `detail` (string, optional): one line.
  - `end_condition` (`lookup` or `delivery`, optional): what ends the condition; only on `hung_pane`, `missing_captain`, and `board_unparsable`, whose `subject` is the captain name.
- `checks` (map of key to record; the daemon, except that the `ack` command writes `state`, `outcome`, `flagged`, and `reset_outcome`): the key is `<scope>:<subject>`.
  - `scope` (`captain`, `duty`, or `admiral_duty`) and `subject` (string, the captain or duty holder), required.
  - `state` (required): a check state ([No-Idle Protocol](#no-idle-protocol)).
  - `trigger_reason` (string, a reason token) and `wake_ids` (list of string), required.
  - `wake_at` and `due_at` (instants, required): the delivery and the end of the outcome window.
  - `digest` (string, optional): the hex SHA-256 of the board's task ids, statuses, and assignees at the wake; absent for a duty check.
  - `outcome` (string, optional): the acknowledged outcome (captain `read`, `acting`, `deferred`, `declined`; duty `acted`, `escalated`, `none_needed`).
  - `flagged` (boolean, required).
  - `reset_outcome` (string, optional): the visible outcome that reset the ladder (`board`, `notional`, `blocked_card`, `motion`, `fleet_full`, `minimum_working`, `duty_acted`, `duty_escalated`, `duty_none_needed`).
  - `miss_count` (integer, at least 0) and `rung` (`none`, `reprompt`, `admiral`, `operator`), required.
  - `notified_at` (instant, optional): when the operator rung sent its urgent notification.
- `wakes` (map of wake id to record; uncertain wakes; the daemon, except that the `ack` command writes `state` and `outcome`).
  - `actor` (string, an address) and `role` (`captain`, `quartermaster`, or `admiral`), required.
  - `reasons` (list of reason reference, required).
  - `form` (`inline` or `file`) and `file` (path, only for `file`).
  - `first_attempt_at` (instant, required).
  - `unconfirmed` (boolean, only ever `true`, only in `ambiguous`): the send was `unconfirmed`; the wake is never retried.
  - `state` (required): `ambiguous`, `acknowledged`, `superseded`, or `abandoned`.
  - `outcome` (string, optional): the acknowledged outcome.
- `notes` (record; `fleet_notify.py`): `last_shown` (instant, optional), `held` (list of record `key`, `at`, `cause` of `window` or `rate_limit`, `level`, `sender`, `title`, `body`, and optional `link`; the note waiting for a window or its rate limit to allow it), and `recent` (list of record `key`, `at`, `level`, and `sender`; shown notes of the last 24 hours); `level` is `emergency`, `urgent`, or `fyi`.
- `queue` (map of task id to record; `fleet_dispatch.py` writes it through the command, and the daemon writes it at the drain): the key is the id of the queued task.
  - `target` (string, required): a seat name or a lane written `+<lane>`.
  - `heavy` (boolean, only ever `true`): the task starts a heavy test run.
  - `goal` (boolean, only ever `true`): the task is sent as a goal when the target's harness supports goals.
  - `queued_at` (instant, required): when the task was first queued; it orders the drain.
  - `state` (required): `queued` or `sending` ([Dispatch and Queue](#dispatch-and-queue)).
  - `message_id` (string, only in `sending`): the saved message of the brief.
  - `unconfirmed` (boolean, only ever `true`, only in `sending`): the send was `unconfirmed`; the drain skips the item.
- `pressure` (record; `fleet_monitor.py`): `hold` (`none`, `dispatch`, or `heavy`; required) and `since` (instant, required; when `hold` last changed), with `calm_since` (instant; the start of the calm run on Linux), `calm_samples` (integer, at least 1; the consecutive calm samples on macOS), `reported_at` (instant; when the 30-minute report was sent), and `no_signal_warned` (boolean, only ever `true`) optional.
- `readings` (map of pool name to record; `meter_reader.py`): `latest`, `latest_ok`, `latest_live`, `latest_settled`, `last_no_drift`, and `day_start` (each a reading, optional), and `recent` (list of reading, oldest first; every stored reading of the last 24 hours).
  - A reading holds `read_at` (instant) and `result` (`ok` or `unreadable`), required, and `dry_run` (boolean, only ever `true`).
  - An `ok` reading also holds `type` (`used_percent`, `used_amount`, or `balance_amount`), `used` (number, at least 0; a percent of the window for `used_percent`, 0 to 1000, else an amount), `start` and `resets` (instants), `drift` (`moved` or `none`), and `early_reset` (boolean), and, when the meter printed them, `free_resets` (integer, at least 0), `applicable` (boolean), and `free_expires` (instant).
  - An `unreadable` reading holds `error` (`command_failed`, `command_timeout`, or `invalid_output`).
- `notional` (map of pool name to record; `fleet_monitor_policy.py`).
  - `seats` (map of seat name to record): `harness`, `model`, and `effort` (strings, as declared), `backend` (string, optional), `started_at` (instant), and `used` (number; the reading's `used` at the gate).
  - `burn_check` (record, optional): `started_at` (instant) and `used` (number; usage at its start).
  - `burn` (list of record): `model` (string), `effort` (string, optional), and `points_per_hour` (list of number, at least 0; the last ten, oldest first).
- `grants` (map of budget record id to record; `fleet_backends.py`): `status` (`granted`, `started`, `expired`, or `revoked`; required), `started_at` (instant, optional), and `baseline` (number, optional; the usage at first use).
A reload changing a captain's work area or name removes that captain's record; the old wake file stays in the inbox.
Uncertain wake states: `ambiguous` (the same id is retried, unless the record is `unconfirmed`), `acknowledged`, `superseded` (a wake with a different reason set replaced it; a new id is minted), `abandoned` (the actor left the policy); reason sets are compared as sets of `code` and `subject`.
The daemon reads only the stored record, never the system log.
Daemon health: `starting`, `running`, `backing_off` (doubling to the cap, reset baselines on return), `stopped`.
Degraded conditions are a stored set (entering writes the record once and a `degraded` line to the system log; leaving removes it and writes `recovered`): `herdr_unreachable`, `old_format_file` (names the file and the migration skill; the monitor keeps running unless the file is its own policy or state), `policy_invalid_reload`, `heartbeat_stale`, `seat_watch_stream_dropped`, `state_file_unwritable`, `profile_drift`, `hung_pane`, `missing_captain`, and `board_unparsable`.
The notifier conditions are `notifier_missing`, `notifier_failing`, and `notifier_session_unreachable`, also in that set.
An open decision card whose `blocks` holds `system:<component>` shows that component as degraded in the next wake and in `fleet-monitor status` until the card is answered; the daemon reads it from the decision log and stores nothing.
`profile_drift` is per pane and is the one condition the deliverer (`herdr_send.py`) writes and clears, through the shared state writer, when a later send to that pane succeeds ([Retries and Saved Messages](herdr.md#retries-and-saved-messages)); the monitor only reads it and notifies the captain or operator before the saved message expires.
Every active one is a `degraded` warning in the next wake.
Board and state writes use the shared `yaml_lite` writer (temporary file, validate, atomic replace) and keep the last good copy of each, as [Locked Writes](agent-fleet-lib.md#locked-writes) states, and the daemon falls back to that copy; the todos tool and fleet code use the same writer.
A board that fails to parse sets the `board_unparsable` degraded condition for its captain once per episode, logs it to the system log, and sends that captain one wake naming the problem; the condition clears when the board parses; the daemon uses the last good copy, wakes carry a `degraded: board` warning, and with none the tick is a skip `board_unreadable`, from the closed list.
Board tags: `tags_of(task)` in the library returns tags and a malformed flag (present and not a list, or any non-string; absent means none); malformed tags warn `malformed_tags` (open tasks only), do not count as `pool`, and count a non-local or seatless `in_progress` task as notional on every pool; the tag names `pool` and `notional` are a closed vocabulary, so a misspelled tag is a validation warning.
Events are structured lines in the system log (the history of the fleet, never read back): each holds `at`, `event`, `subject`, `actor`, `data` (typed values), and `detail` (free text, never read); the writer accepts a name only from the `event_names` of `agent-fleet-lib/assets/closed-lists.yaml` (with each event's required and optional `data` keys) and refuses unnamed `data` keys; an agent may add a `note` event (no meaning read).
The system-log line names are these: each is the `event` of a system-log line and nothing reads them back.

- budget (`meter`, `carried`, `jump`, `amount`, `amount_warn`, `amount_stop`, `spill`, `stop`, `breach`, `floor`, `early_reset`, `reset_available`, `reset_expiring`, `window_drift`, `meter_up`, `meter_down`, `budget_add`, `meter_command`, `window_end`, `day_end`, `grant_start`, `notional_start`, `burn`, `budget_end`, `budget_override`).
- agents (`agent_lane_move`, `agent_lane_map`, `agent_lane_board`, `agent_rename_move`, `agent_rename_map`, `agent_rename_policy`, `agent_rename_board`, `agent_trust`, `agent_entry_change`, `agent_launch`, `agent_relaunch`, `agent_stop`, `seat_new`, `seat_gone`).
- backends (`backend_add`, `backend_set`, `backend_unset`, `backend_remove`, `backend_limit_set`, `backend_limit_move`, `backend_limit_remove`, `over_allocation`; each with optional `ruling`, the `LOG:rNN` of a ruling a non-operator cited).
- wakes (`miss`, `checked`, `review_wake`, `review_retry`, `ack`, `wake_read`, `backend_check`).
- dispatch (`queue_add`, `queue_sent`, `queue_drop`; `data` keys `task`, `target`, and `holds`, `agent`, or `cause`).
- health (`degraded`, `recovered`, `notify`, `delivery`, `note`, `send_exception`, `daemon_down`).

Other events' `data` keys: lane events `agent`, `old`, `new`; rename events `old`, `new`, `count`; `agent_entry_change` `agent`, `key`, `old`, `new`; `backend_add` and `backend_remove` `backend`, `type`; `backend_set` and `backend_unset` `backend`, `field`, `old`, `new`; limit events `backend`, `fleet`, `old`, `new`; launch events the relaunch record; `ack` `wake_id` and optional `outcome`.
The monitor's heartbeat (`at`, `next_tick_due`) is written after every completed tick (a tick that completes with a skip still writes it); the stale threshold is the planned sleep (at least one wake delay, at most 3600 seconds) plus one wake delay (two intervals without `next_tick_due`), so a daemon sleeping through herdr backoff raises `herdr_unreachable`, not `daemon_stale`.
At each tick start the daemon compares the previous heartbeat with the clock and a stale one adds a `heartbeat_stale` warning to every wake of that tick.
`fleet-monitor status` prints `heartbeat`, `age_seconds`, `wake_delay_minutes`, the stale result, the resolved notify mode and reason, active notifier degraded states, and counts of notes shown and held over the last 24 hours (from the `notes` record), exiting 0 when fresh, 1 (`general_error`) when stale, absent, or unreadable, 2 on a malformed fleet name, and 16 on a bad policy.

## Features

Traces To: R-MON-030, R-MON-004, R-MON-018

`fleet-monitor@<fleet>` is the fleet's only service: every background job runs inside it as a feature, and a host with only a budget-only policy runs the same service under that policy's name.
Features have no switches and no policy block: a feature runs the same library code as its hand-run tool, logs `feature_start` and `feature_end` with the feature name, and a failure is logged and reported without stopping the daemon or the other features.

- `budget_watch`: runs when the policy declares pools, on its own timer `budget.watch_minutes` (integer, at least 1, default 5; minutes), separate from the wake timer and frequent enough to catch runaway spend; runs `fleet-budget watch`.
- `budget_check_in`: runs when the policy declares pools, every `budget.check_in_minutes` (integer, at least 1, default 60; minutes); runs `fleet-budget check-in`, and the pace check-in always wakes the quartermaster ([Roles and Hierarchy Resolution](#roles-and-hierarchy-resolution)).
- `hygiene`: always runs under a fleet policy, every 60 minutes; runs `repo_hygiene.py` with `hygiene_cap` ([Quartermaster](#quartermaster)).
- `seat_watch`: always runs under a fleet policy, with no interval; runs the seat watcher for the daemon's whole life.

A budget-only policy runs neither `hygiene` nor `seat_watch`.
An interval is a whole number of minutes; a feature that has never run is due at once, and after that it is due that long after its last start, kept as `features.<name>.last_start_at` in the monitor state so a restart keeps the schedule; and a feature still running when due is skipped with a `feature_skipped` log line, never run twice at once.
A hot reload applies a changed timer at the next tick.

## Liveness

Traces To: R-MON-023, R-MON-024, R-MON-032, R-MON-036, R-MON-038, R-MON-042, R-MON-043

The daemon reports its liveness to the service manager, which restarts it; there is no separate watchdog.
On Linux the unit is `Type=notify`: the daemon sends `READY=1` and a first `WATCHDOG=1` once its policy and state load, before any tick work, then `WATCHDOG=1` after every tick and every 30 seconds through a planned wait (a herdr backoff, a sleep to `next_tick_due`), over `$NOTIFY_SOCKET` (standard library socket, no extra package).
The watchdog is the constant 300 seconds, matched to the 30-second keepalive.
systemd kills and restarts a daemon silent for 300 seconds (`WatchdogSec=300`), and the unit's `TimeoutStartSec` is 60 seconds, which loading must meet.
On macOS the launchd agent sets `KeepAlive.SuccessfulExit=false`, and the daemon's own stall guard ends the process with exit 1 when one tick's work (not a planned wait) runs longer than 300 seconds, so launchd restarts it; Linux runs the same guard, and the 30-second keepalive keeps a planned wait from ever counting as a stall.
Each run writes a `run` record in the monitor state at start (`id`, `started_at`) and sets `run.clean_stop` only on an orderly stop; at start the daemon reads the previous record, and any previous run without `clean_stop` (including one that died before its first heartbeat) means it failed.
The daemon then logs one `daemon_restarted` line to the system log naming the fleet, the previous run's start, and its last heartbeat if any (no notification), and replaces the record with its own; the first tick that completes after that logs the recovery (a `recovered` event with `data.component` `fleet-monitor` and `data.condition` `heartbeat`).
The `herdr_unreachable` degraded condition, set when herdr is unreachable for one outcome window, logs to the system log and sends an emergency notification once per episode; herdr running outside its unit is a valid setup and never notified.
The daemon never restarts, stops, starts, or signals herdr.
When a crashed monitor comes back, the restarted daemon's first completed tick sends the cleared notice for the daemon-down emergency.
The service manager, not the daemon, reports a crashed daemon, because a dead daemon cannot report itself.
On Linux the `fleet-monitor@<fleet>.service` unit sets `OnFailure=` to a small notify unit (`fleet-monitor-down@<fleet>.service`, from `agent-fleet/assets/units/`); when systemd gives up restarting the daemon, that unit sends the emergency notification ([Alert Levels](#alert-levels)) through the notifier and writes one `daemon_down` line to the system log.
On macOS a separate small launchd job (`fleet-monitor-check`, run every 300 seconds) reads the heartbeat in the monitor state and, when it is stale by more than two tick intervals, sends the same emergency notification and writes the same line once for the episode.

Notifications: one rule routes every problem, and a notification states what is wrong and what the operator can do (title `<fleet>: <what happened>`, body what is wrong and what the operator can do).

- Anything that needs a user response goes to the decision log as a question: a budget breach and a stuck input.
- A hung pane, a missing captain, the top no-idle rung, and a missed duty go to the system log plus an urgent notification, and an unreachable herdr goes to the system log plus an emergency notification ([Alert Levels](#alert-levels)).
- An unparsable board goes to the system log plus a captain wake.
- A restarted daemon and every FYI note, agent or daemon, go to the system log plus a low-priority desktop notification through the `fyi_notes` channel; an FYI note that records work also goes to the work log.
- Entering a degraded condition logs once and leaving it logs a recovery line; a notification is never sent per tick.

An urgent notification is a desktop notification of critical urgency (channel `monitor_desktop`) plus the push command (channel `push`): the command of the role the problem is escalated to (`admiral.urgent_push` or `quartermaster.urgent_push`) when set, else the global `urgent_push`, run without a shell with the alert text as its last argument; the top no-idle rung is an urgent note (channel `urgent_notes`) plus the push.
An emergency notification is a desktop notification and the push command with critical urgency, plus an urgent note.
Fire rules for urgent and FYI alerts (an emergency fires on the channels of `notify.emergency` in every window and never reads `notify.fire`): the current window is `quiet_hours` when now is inside it, else `work_hours` when now is inside it, else `other`; a channel fires only when `notify.fire` lists it for the current window.
A note (channel `urgent_notes` or `fyi_notes`) blocked by its window is held and sent at the first tick whose window allows it; a blocked `monitor_desktop` notification or a blocked `push` is dropped.
A notification is best effort, and a failed or blocked one is never treated as delivered; the result is a `notify` event (`key`, `result` `sent`, `failed`, `skipped`, and a `cause`) with the cause code in `data.cause` and its text in `detail`.
The notifier (one library module) builds a platform command as an argv list without a shell, killed after 5 seconds: Linux `notify-send` (with `--urgency`) over the session bus, macOS `osascript` with a fixed script reading arguments (never interpolated), and WSL (`WSL_DISTRO_NAME` or `microsoft` in `/proc/sys/kernel/osrelease`, with no freedesktop server) a toast through `powershell.exe -NoProfile -NonInteractive` with a fixed script that takes the title and body as UTF-8 base64 arguments.
The daemon detects a desktop automatically: a notifier command that exists with a session bus socket that exists enables desktop notifications, and anything else (native Windows, a desktop with no server, disabled interop, a missing `powershell.exe`) leaves them off with the reason in `fleet-monitor status`.
Values pass through `one_line`, capped at 200 characters for the title and 400 for the body; `&`, `<`, `>` become entities for `notify-send`.
Urgency is a constant: critical for an emergency, an urgent notification, and an urgent note, normal for an FYI note.
Hung-captain notifications carry no screen excerpt.
The first failure of an episode writes one `degraded` event (degraded and recovered events are written once per episode, never per attempt) for component `notifier` with condition `notifier_missing`, `notifier_failing`, or `notifier_session_unreachable`.
`notifier_missing` is raised at daemon start when the notification command is not found, `notifier_failing` after two failed sends in a row (the notifier command exits non-zero or times out each time), and `notifier_session_unreachable` when the notifier command exists and the session bus socket of a desktop detected earlier is gone; a later success or an ended cause recovers it, and a desktop that was never detected is off with its reason in `fleet-monitor status` and is not degraded.
On macOS an urgent note stays on screen only when Script Editor's alert style is Alerts in System Settings.
Systemd unit templates set `Environment=DBUS_SESSION_BUS_ADDRESS=unix:path=%t/bus`; a launchd agent needs no bus setup.
Agent notes (the level `emergency` is for the daemon and its tools, never an agent's choice): `fleet_notify.py note --level urgent|fyi --title T --body B [--link L]` sends one note.
The input may also be `--input FILE` or piped YAML or JSON, one mapping with the same keys; an unknown key, unparsable input, or a non-mapping is a usage error writing nothing, and plain piped text is the body; a field of another type, such as a number, is read as its text.
The command logs the note to the system log first, then sends, then reports; it writes no decision card.
Its key is `note:<fleet>:<sender>:<stamp>`, with the sender's name having runs outside `[A-Za-z0-9_.-]` replaced by `-` and the stamp the local send time with microseconds and offset, such as `20261227T150405123456-0500`.
A seat whose name is a captain's in the policy is that captain, and one listed in `quartermasters` or named by `admiral.name` is that role (an admiral holding the quartermaster duties keeps its admiral role in the note record).
Only the fleet's captain, quartermaster, or admiral may send.
The sender is the live seat whose pane is `HERDR_PANE_ID`, names compared ignoring case.
Any other seat is a worker whose captain is the one whose worker workspaces hold its workspace, else the fleet's only captain, and a worker may send only while the `missing_captain` or `hung_pane` condition shows its captain missing or hung.
Anyone else, no pane, or an unreadable herdr is refused as a usage error and nothing is logged.
`urgent` is critical urgency, at most one per sender per 900 seconds; `fyi` is normal urgency, at most one per fleet per hour; both limits are constants, and an emergency has no rate limit ([Alert Levels](#alert-levels)); a note over its limit is still logged but not shown, and the next shown note adds `+N more since HH:MM; see the system log`; limits count only shown notes from the stored `notes` record (`last_shown`, `held`, `recent` of the last 24 hours), never the system log.
A note's order time is its `at` on this host's clock (the key stamp is never read as a time), and a held note counts from its `at` time in `held`, so one held in the same tick as a shown note is still counted on the next shown note.
The held line counts rate-limit and window holds since the last shown note, with that note's local `HH:MM` (the first held note's when none was shown), and never a dropped or failed note.
The daemon sends held notes at its first tick whose window allows their channel, oldest first, through the rate limit again, recording each that fails as `skipped` with cause `rate_limit` so the next shown note counts it.
Title at most 60 characters, body at most 300, link at most 1000 (a local path becomes an absolute `file://` URL, else an `https://` URL, and a link that is neither an existing local path nor `https://` is refused; limits apply after sanitizing and trimming; the body keeps its line breaks and loses other control characters).
An empty or over-long field or a bad link is a usage error naming the limit and nothing is truncated; control characters in the title become spaces before the note is logged and the link passes through `one_line`; the shown body is the note body, the captain line (`Captain: <captain> is <missing|hung>` for a worker), the held line, then the link on its last line, within a 1600-character cap.
The result holds `key`, `level`, `outcome`, `shown`; exit 0 shown, 1 not shown (`logged` and a `cause` from `no_session_bus`, `notifier_missing`, `notifier_failing`, `window`, `rate_limit`, `desktop_off`, `content`, `sender`, `policy_invalid`), 2 usage; a note never reported as delivered unless shown; a note held for its window is `skipped` with cause `window`, and one over its rate limit `rate_limit`.

## Alert Levels

Traces To: R-MON-032, R-MON-036, R-MON-038, R-MON-039, R-MON-040, R-MON-041, R-MON-044, R-BUD-024, R-BUD-025

Every alert has one level: `emergency`, `urgent`, or `fyi`.
Keeping the agent system host healthy is a quartermaster duty, so the quartermaster gets every emergency and every urgent host-health alert (the system errors and the pressure hold below), as a note of that level.

- Emergency, a real emergency that pushes through quiet hours:
  - a budget breach (usage past the allowed budget for the window, [The Watch](fleet-budget.md#the-watch));
  - the monitor daemon down, reported by the service manager ([Liveness](#liveness));
  - `heartbeat_stale`, the daemon's heartbeat found stale at a tick start ([Liveness](#liveness));
  - herdr unreachable for one outcome window;
  - `state_file_unwritable`;
  - a service unit of the fleet that systemd reports failed in a crash loop;
  - `notifier_failing` and `notifier_missing`, which are sent by the push command alone because the desktop notifier is what failed.
- Urgent: the budget alerts `near_full`, `full`, and `reset_overdue`; a hung pane, a missing captain, the top no-idle rung, and a missed duty; `seat_watch_stream_dropped` not reconnected within one outcome window; `policy_invalid_reload`; `profile_drift`; a worker harness exiting unexpectedly, which its captain handles; and a memory-pressure hold that lasts past 30 minutes.
- FYI: `old_format_file`, the budget alert `reset_available`, every other budget alert, a restarted daemon, and agent FYI notes.

An emergency fires on the channels of `notify.emergency` (default `monitor_desktop` and `push`) in every window, `quiet_hours` included.
An urgent or FYI alert fires on the channels `notify.fire` lists for the current window ([Liveness](#liveness)); by default none fire in `quiet_hours`, so an urgent or FYI note is held until a window allows it and an urgent notification is dropped.
An emergency has no rate limit: each emergency episode fires once when it starts and once when it clears, and the rule that a condition is entered once and left once prevents repeats.
Being past the trend line is never an emergency: it is a pace flag that the quartermaster corrects by slowing the pace.

## Notional Gate

Traces To: R-MON-025

`fleet-monitor-policy notional-gate SEAT --harness H --model M --effort E [--pool P] [--backend B]` (synonyms `--reasoning-effort` for `--effort` and `--budget-pool` for `--pool`) is the one authority that opens a notional seat; the captain declares the facts at gate time and opens the seat with exactly them; the gate runs at each wake, and a later denying reading stops a running notional seat.
Rules in order, the first decision ends it:

1. A seat on a readable `local` registry entry is local and allowed only when the backend has room in the fleet's allocation.
2. Any other seat is cloud and must name `--pool`, a declared pool.
3. An active grant record of the pool whose scope matches (status `granted` or `started` in the `grants` map) replaces only the reserve, pace gate, and reserve-release limits; the cheap-model list, the grant's own line, and the burn check still apply.
4. Without a grant: a `money` pool, a pool with no allowance, and a time inside the fleet-wide `quiet_hours` are denied (the denial carries `grant_command`).
5. Run `meter-read`: without a grant an unreadable or stale reading is denied; with a grant it cannot start until a reading succeeds.
6. A seat whose model and effort are not in `cheap_models` is denied (a grant that names models replaces the list).
7. The line: with a grant, the grant's baseline (set at first use to the reading's `used`, with status `started`) plus its amount (a `started` grant with no baseline is spent and never rebaselined).
   Without one, over pace (`used` above the gate's mark by more than `over_pace_percent`) is denied.
   Otherwise the gate holds the reserve at all times (the line is `mark - reserve_points`, `reserve_percent / 100 * (100 - used)`) and releases it fully only in the last `reserve_release_hours` before the reset (`resets_at - now` at most `reserve_release_hours`; 0 never releases), where the line runs to the target `T` at the reset minus 30 minutes; at or past the line is denied, and the gate never keys on the hard cap.
8. Burn check: running seats are board tasks `in_progress` or `in_review` tagged `notional` and `budget:<pool>` (a `blocked` task is not counted; its stored seat record is kept; a task with no `budget:<pool>` tag on a non-local or unknown seat counts on every pool; malformed tags count the same; a notional task with no assignee or no local entry counts as non-local); with none running one is allowed.
   When the gate allows a cloud seat it stores it in the pool's `seats` map with the declared facts and the reading, and starts a `burn_check` at the earliest `started_at` of the running tasks' records (reset when none run); after the 15-minute burn check interval the burn is the rise in usage since the check's start divided by seats that ran (a zero rise counts as one meter step); another seat is allowed only when `used + burn * (seats running + 1)` stays below the line.
   A running task with no stored seat record means the check has not passed and no further seat is allowed until it ends.
A seat name, `--harness`, `--model`, or `--effort` that is not one word of printable characters is a usage error (exit 2).
Output includes the decision, reason, and `cost_hint`; a denial for lack of a grant carries `grant_command`, and the captain sends the role holder the seat, pool, reason, and command (never a decision card) - the holder decides, routing money decisions to the operator, and with no holder the operator rung applies.
`meter_reader.py` (`meter-read POOL`) runs the pool's `meter.command` as argv without a shell within 10 seconds (a constant; killing its processes), which prints YAML `used_percent` (0 to 1000), `window_start`, `resets_at` (later), and optionally `step` (default 1; the meter's smallest change); it stores the reading in the `readings` map only when the gate decides or the value differs from `latest` (and first of each local day) and writes a `meter` event.
Exit 0 ok, 14 unreadable (non-zero exit, timeout, invalid YAML, a missing key, or an out-of-range value; a `latest_ok` older than 1800 seconds (a constant) is stale and unreadable, as is a pool with no reading), 2 for a bad fleet or pool, 16 for a bad policy; `read_at` comes from the clock before the line is written.
The mark is `100 * (now - window_start) / (resets_at - window_start)` limited to 0 through 100, from one shared function; nothing projects from a short-interval rate.
The allowance policy (`budget.pools[]`): `name`, `money`, `meter` (`command` only), and `allowance`; the pool's allowance in the quartermaster's declaration is the one source, and a fleet that wants more reserve asks the quartermaster.
The `allowance` keys are `reserve_percent` (integer 0 to 100, default 0), `reserve_release_hours` (integer at least 0, default 0 never releases), `cheap_models` (list of records of `model`, a required string, and `effort`, an optional string; required and non-empty with an allowance), and `allowed_models` (list of records of `model` and optional `efforts`; `cheap_models` is a subset of it when both are set); the burn check interval is the constant 15 minutes.
Only the operator changes allowance keys.
Grants: a grant is a budget record, written under the grant guard ([Writing Records](fleet-budget.md#writing-records)); its live status (`granted`, `started`, `expired`, `revoked`) is in the `grants` map and the policy holds none.

## Setup Guide

Traces To: R-MON-026, R-MON-043, R-MON-045

The skill's `references/` holds a short fleet-monitor setup guide that no tool performs; the agent follows it with the operator's consent.

- Push command: when no `urgent_push` is set, the agent offers the setups of `references/push-setups.md` and helps the operator test one before writing it into the policy.

- Install the daemon: render `fleet-monitor@<fleet>.service` from `agent-fleet/assets/units/` (the renderer `unit_templates.py` replaces `__FLEET__`, `__HOME__`, `__XDG_STATE_HOME__`, and `__WATCHDOG_SECONDS__` (the constant 300), and refuses an unknown or leftover placeholder), show the operator the result and the `systemctl --user` commands, and enable it only when the operator chooses.
- Render the notify unit `fleet-monitor-down@<fleet>.service` from the same templates and set `OnFailure=` of the daemon unit to it ([Liveness](#liveness)).
- Install no other Linux unit: the hygiene run, seat watch, budget watch, and check-in are features of that one unit.
- Manual launchd fallback on macOS: one operator-installed user agent for the daemon (`--launchd`, `KeepAlive.SuccessfulExit=false`, `ThrottleInterval=30`, so only errors that normally exit 11 or 16 become exit 0) and one for the heartbeat check of [Liveness](#liveness) (`StartInterval` 300).
  Templates call Python directly through `/usr/bin/env`, declare a `PATH` with both Homebrew locations, send stdout and stderr under the fleet state directory, run the job at load, and put plists in `$XDG_STATE_HOME/agent-fleet/<fleet>/launchd/`; the guide covers manual bootstrap, optional login loading, environment matching, status, logs, and stop.
- The setup check only reports a missing job (it never installs); `setup.fleet_monitor: declined` records a refusal.
- The `boot-order` check reads only `systemd-analyze --user verify default.target fleet-monitor@<fleet>.service`; a reported cycle is `wrong` naming each unit and the closing ordering line; the fix is removing a `Before=` on the monitor unit or an `After=` on `herdr.service` that names it (the monitor stays only `After=herdr.service`), and the agent runs `systemctl --user edit` and `daemon-reload` only when the operator agrees.
