# Agent Fleet State Machines

## Overview

This document specifies the state machines owned by the `agent-fleet` skill.
It applies the rules of [State Machines](state-machines.md) and meets the [State Machine Requirements](../requirements/state-machine-requirements.md).
The monitor's state file keeps the state of most of these machines, and its keys are in the [monitor state file](file-formats-agent-fleet.md#monitor-state-file).
A machine's state is stored, and the event log only mirrors a change as an audit entry.

## Agent Life Cycle

Traces To: R-STATE-001, R-STATE-002, R-STATE-003, R-STATE-015, R-STATE-016, R-STATE-036

Machine: `agent_lifecycle.LIFECYCLE`.
Inventory machine 2.
The life cycle covers one launch, relaunch, or stop of one named agent.
The module holds the state names, the step names, and the transition table, and the record writer holds only the record format.
A command observes the current state from herdr, the pane's foreground process, and the seat record, then moves through the table and reports the states it passed.

The states are:

- `starting`: the tab or pane is starting the agent.
  Waits: the start wait limit of the command, after which the transition `timeout` applies.
- `awaiting_trust`: the agent's tool shows a trust dialog and the agent is left running.
  Waits: an operator grants trust and relaunches, or the operator's trust switch is used.
- `ready`: the input box was verified empty.
- `running`: the agent is up; its detail is the [seat state](state-machines.md#seat-state).
- `exiting`: the exit line was sent.
  Waits: the exit wait limit of the command, after which `exit_not_confirmed` applies.
- `offline`: the pane is at its shell and the agent's name is gone.
- `failed`: the start timed out or the naming step was not taken.

The transitions are:

- `absent` or `offline` to `starting` on `launch_or_relaunch_down`: record the launch with the session as pending or unknown.
- `starting` to `ready` on `input_box_verified`: the naming send was confirmed.
- `starting` to `awaiting_trust` on `trust_dialog`: the dialog showed and no trust record exists; the command exits with `needs_trust`.
- `starting` to `failed` on `timeout` or `naming_failed`: record the failure.
- `ready` to `running` on `command_done`.
- `running` to `exiting` on `exit_sent`: the turn check passed and the exit line was sent.
- `exiting` to `offline` on `shell_foreground_and_name_gone`.
- `exiting` to `running` on `prompt_open_or_not_typed`: the exit opened a prompt or was not typed.
- `exiting` to `running` on `exit_not_confirmed`: the wait limit passed.
- `failed` or `awaiting_trust` to `starting` on `operator_fix_then_relaunch`.

A session is stored as a record of `state` and `id` in the seat record, where `state` is `known`, `pending`, or `unknown` and `id` is the session id or null.
The sentinel text `from the exit line` is a display form only and is never stored.
A failed relaunch carries the same record shape with its outcome set to `failed`, so a reader never has to skip a record of another shape.
The agent check reports a configured agent that is down as the row `not_running`, which is a row and not a fault.
A preview run and a real run are chosen by the `--dry-run` switch alone, and no kind setting turns a real run into a preview.

The relaunch event record has the fields `action` (`launch`, `relaunch`, or `stop`), `outcome` (`ok`, `failed`, or `pending`), `session_kind` (`resumed` or `clean`, for a relaunch), `old_session`, `new_session`, `pane`, and `step`, the last step that worked, from a closed list of step names: `start`, `stop`, `exit_sent`, `recorded`, `checked`.
A raw command text is never a step name.

## Relaunch and Session Continuity

Traces To: R-STATE-057, R-STATE-058, R-STATE-059, R-STATE-073, R-STATE-074, R-KEEP-006

The seat record in the monitor state file holds each agent's last session id and is the only stored record of an agent's session.
A relaunch reads the id from there and no other place.

- A resume relaunch passes the stored session to the agent's tool and keeps its session continuity, its checks before the exit, and its move to the configured home, as [Kept Behaviors](kept-behaviors.md) lists.
- A relaunch resumes only a stored session of state `known` (R-STATE-073).
- A relaunch asked for with clean context (the `--clean` switch, the only switch for it) starts a new session whatever state is stored, never passes the stored id, and replaces the stored id with the new session's id only after the new session is confirmed by the verified input box and the session read.
  Until then the record holds the old id, and a failed clean relaunch leaves it unchanged.
- A relaunch without `--clean` whose stored session is `unknown` starts clean, and prints the note `clean_fallback` that says so; its `session_kind` is `clean` (R-STATE-074).
- A relaunch whose stored session is `pending` is refused before anything is closed, with the error code `session_pending`, retryable, exit reason `refused_retryable` (10), and writes no relaunch event record.
  A stored `pending` is a launch or relaunch that began and has not recorded its id, so it clears when that start succeeds or fails.
- Every relaunch writes one event record with `session_kind`, `old_session`, and `new_session`, and prints the same three fields in its result record.
  A resume relaunch has `new_session` equal to `old_session` when the tool keeps the id, and the new id when the tool issues one.

The relaunch commands update the seat record under the monitor state file's lock, and the daemon reads the file again on each tick.

## Captain Wake Cycle

Traces To: R-STATE-001, R-STATE-002, R-STATE-003, R-STATE-015, R-FMT-005, R-FMT-006, R-OUT-009, R-OUT-013

Machine: `wake_cycle.WAKE_TICK`.
Inventory machine 3.
Each tick, for each captain, ends in exactly one result.
The result and its skip code go in the wake log entry (see [Wake Log](file-formats-agent-fleet.md#wake-log)), and no later tool reads the wording of any message to learn them.

The states are the start and the results of one tick:

- `tick_start`: the captain is about to be assessed.
- `captain_missing`: the captain lookup found no seat.
  Final.
- `captain_missing_backoff`: the lookup is inside its backoff window, so no lookup ran.
  Final.
- `send_backoff`: the previous send found the captain missing and the send backoff has not passed.
  Final.
- `board_unreadable`: the captain's task file could not be read.
  Final.
- `skipped`: a precondition failed, with a skip code.
  Final.
- `delivered`: the wake send ended `sent`.
  Final.
- `not_delivered`: the send was refused, was ambiguous, or the captain was missing.
  Final.
- `error`: the tick failed with an error record.
  Final.

The transitions are:

- `tick_start` to `captain_missing` on `lookup_found_no_seat`: back off the next lookup.
- `tick_start` to `captain_missing_backoff` on `lookup_backing_off`.
- `tick_start` to `send_backoff` on `send_backing_off`.
- `tick_start` to `board_unreadable` on `board_read_failed`.
- `tick_start` to `skipped` on `precondition_failed`.
- `tick_start` to `delivered` on `send_sent`.
- `tick_start` to `not_delivered` on `send_not_sent`.
- `tick_start` to `error` on `tick_error`.

The preconditions run in this fixed order, and the first one that fails gives the skip code: captain state, input box, compacting, reasons present, cooldown, rate limit.
The next sections give the codes.

### Skip Codes

Traces To: R-FMT-005, R-FMT-006, R-OUT-009, R-STATE-018

A skip or an error in a wake log entry holds a `reason` record: `code` from the closed list below, `subject` (an address or a path), and `detail`, a mapping of typed values whose keys are from the closed list `state`, `cause`, `why`, `path`, `exit_code`, `send_outcome`, and `workspace`.
A remedy is a separate `remedy` record with a `code` from the closed list `rename_pane`, `restart_agent`, `update_captain_name`, `trust_agent`, and `fix_policy`, and `command` as an argument list (see [Output Contracts](output-contracts.md#error-records)).
Display text for a remedy is made from its code and is not stored.

The skip codes are:

- `captain_not_wakeable`: the captain's seat state is neither `ready` nor `working`; `detail.state` names it.
- `input_not_empty`: the input box holds a draft.
- `input_unverified`: the input box could not be verified; `detail.cause` is `no_profile`, `no_frame`, or `reflowing`.
- `compacting`: the captain is compacting its context.
- `board_unreadable`: the captain's task file could not be read; `detail.path` names it.
- `no_reason`: no wake reason applies this tick.
- `role_missing`: a duty's assigned role, `quartermaster` or `admiral`, is not configured; the subject is the role name.
- `cooldown`: the minimum time between prompts has not passed.
- `rate_limit`: the prompts-per-hour limit is reached.
  A duty wake ignores both, since the duty's own cadence limits it.
- `captain_missing`, `captain_missing_backoff`, and `send_missing_backoff`: the lookup and send results above.
- `send_refused`: the send ended in a refusal; `detail.send_outcome` and `detail.exit_code` name it.
- `send_ambiguous`: the send's delivery is uncertain.
- `herdr_unreachable`: herdr could not be reached.
- `no_idle_miss_written`, `no_idle_operator_card_open`, and `no_idle_admiral_pinged`: the no-idle ladder already acted this window.
- `no_idle_cleared`: the no-idle operator card was cleared.
- `stopping`: the daemon is stopping, and `detail.why` names the cause.

The watchdog and every other reader match on `code`, never on a prefix or on wording.
The list is the specification's initial closed list, and [Open Questions](open-questions.md) records that the complete list must be checked against the code.

### Wake Log Warnings and Alarms

Traces To: R-FMT-005, R-FMT-006, R-OUT-009

The wake log entry's `reasons` is a list of records with `code` and `subject`, with codes `stall_likely`, `blocked`, `work_pending`, `routine_duties`, and `delay_bound`.
Its `warnings` is a list of records with `code`, `subject`, `count`, `limit`, `age_seconds`, and `message`, where only `code` is required, and with codes `watch_miss`, `watch_drop`, `tail_unreadable`, `hang_batched`, `compacting_unverified`, `heartbeat_stale`, `pool_low`, `seat_name_unrestored`, `seat_name_restored`, `seat_fix`, `duty_missed`, and `degraded`, which carries an active degraded condition into the next wake with the component as its `subject` and the condition as its `message`.
Its `alarm` is one record with `code` and `message`, where `code` is from the closed list `under_dispatch`, and `message` is plain text for people.

### Per-Captain Wake Record

Traces To: R-STATE-004, R-STATE-008, R-FMT-009

The captain's persisted fields are grouped in named sub-records of the captain's entry in the monitor state file.
Backoff has `backoff.lookup` and `backoff.send`, each with `delay_seconds` and `until`.
Pacing has `pacing.last_wake_at` and `pacing.wakes`, the delivery times used for the rate limit.
A held wake has `hold.reasons`, the reason codes whose wake is owed across ticks.
Dispatch has `dispatch.last_work_pending_at` and `dispatch.running_at_last_work_pending`, an integer.
Both are null until a work-pending wake is delivered, so "never woke" is told apart from "the last wake was not work-pending" by the time field.
Backoff doubling is capped by the tick length, one hour, and the outcome window, as it is today.

## Wake Cadence

Traces To: R-STATE-060, R-STATE-061, R-STATE-062, R-STATE-063, R-STATE-069, R-STATE-070, R-STATE-040

The fleet's wake cadence is the policy setting `prompting.duty_seconds`, in seconds, defaulting to 14400, and it is the one period of the routine-duties wake (R-STATE-063).
The policy has no separate check-in period, no separate backlog-review period, and no stored preset name.

Fleet setup asks the operator the cadence question with three presets and an other option.
Each option is a record of `id`, `text`, `seconds`, and `recommended`, in this order.

- `daily`: 86400 seconds, for a standalone captain that runs one system.
- `hourly`: 3600 seconds, for a captain managing an active fleet.
- `every-4-hours`: 14400 seconds, for other fleets, and the default, marked recommended.
- `other`: a number of seconds the operator gives.

Setup stores the seconds in the fleet's policy with the policy command.

The routine-duties wake is one combined wake per cadence period, and it carries the check-in and the routine duties together (R-STATE-060).
It is delayed, not skipped, while the captain is working.
The delay is a wake delay record in the `wake_delayed` event, with `data.wake` set to `routine_duties`, `data.reason` set to `captain_working`, and `data.due_at`.
The monitor sends the delayed wake on the first tick at which the captain is idle.
Once `prompting.check_in_delay_bound_seconds`, which defaults to the cadence, has passed since `data.due_at`, it sends the wake whatever the captain's state, and the wake's `reasons` hold the `delay_bound` code with the original due time as the subject.
The routine-duties wake is never skipped (R-STATE-070).
It still follows the checks that protect the captain's input box, which defer a send and do not skip the duty.

## Backlog Review

Traces To: R-STATE-060, R-STATE-063, R-STATE-070, R-STATE-040, R-STATE-001, R-STATE-002

Machine: `reasons.ROUTINE_DUTIES`.
Inventory machine 4.
The routine-duties wake carries the check-in and the routine duties, which include the backlog review, the backlog cleanup and the search for new work.
The state is stored in the captain's entry as `routine_duties.state`, with the time of the last delivered routine-duties wake as `routine_duties.last_wake_at`.
The `last_wake_at` field is read by this machine, so no unread field remains (R-STATE-040).
The time a routine-duties wake is due is not stored: it is derived as `last_wake_at` plus the cadence, or, when no wake was ever delivered, the time the captain was first seen, and the machine compares it with the clock on each tick.

The states are:

- `idle`: the cadence period has not passed since the last delivered wake.
- `due`: the cadence period has passed, or no wake was ever delivered, and a wake is owed.
  Waits: delivery.
- `delivered`: the wake was delivered, and the stamp holds its time.
  Waits: the cadence period.

The transitions are:

- `idle` to `due` on `cadence_period_passed`.
- `due` to `delivered` on `routine_duties_wake_delivered`: stamp `routine_duties.last_wake_at`.
- `delivered` to `idle` on `wake_stamped`.

The wake is delayed only while the captain works and only up to the bound, and it is never skipped (R-STATE-062, R-STATE-069, R-STATE-070), and there is one stamp and one gate.
The backlog review is carried by this wake alone, so no second source exists, and the code `backlog_review` does not exist.
The periodic clock `cadence.hang_at` stays as it is, `cadence.duty_at` is replaced by the per-duty `duty_wakes` map, and `clock.backlog` is removed.
Whether the hang window is open is derived each tick and is not stored.

## Uncertain Wake

Traces To: R-STATE-030, R-STATE-031, R-STATE-026, R-STATE-001, R-STATE-002, R-STATE-015, R-FMT-031

Machine: `wake_delivery.WAKE_RECORD`.
Inventory machine 5.
A wake whose delivery is uncertain has one record, under its wake id, in the `wakes` map of the monitor state file.
The record holds `actor`, `role`, `reasons` (a list of `code` and `subject` records), `form` (`inline` or `file`), `file`, `first_attempt_at`, `state`, and `outcome`.
The `outcome` is the code that the latest `ack` gave, or null before any, so an `ack` that repeats it is an `ignored` note and a different one replaces it (OQ-17f).
The old `pending_wake` maps, `pending_reasons`, `unresolved_wakes`, and `legacy_pending_wake` do not exist.

The states are:

- `ambiguous`: the send's outcome is unknown, and the same id will be retried.
  Waits: a retry delivers, an acknowledgement arrives, or a different reason set replaces it.
- `acknowledged`: the captain acknowledged the wake, or the retry was delivered.
  Final.
- `superseded`: a wake with a different reason set replaced it.
  Waits: an acknowledgement arrives, or the retention period ends and `abandoned` applies.
- `abandoned`: the actor left the policy, or the retention period ended.
  Final.

The transitions are:

- `absent` to `ambiguous` on `send_ambiguous`: create the record.
- `ambiguous` to `acknowledged` on `retry_delivered_same_reasons`.
- `ambiguous` to `superseded` on `different_reasons`: a new id is minted for the new wake.
- `ambiguous` or `superseded` to `acknowledged` on `ack`.
- `ambiguous` or `superseded` to `abandoned` on `actor_removed` or `retention_expired`.

An acknowledgement is made by the event-log tool's one `ack WAKE_ID [--outcome CODE]` command, which records receipt at once and takes the outcome with it or later by the same command, where a later different outcome replaces the stored one and appends a new audit event, and sets the record's state under the state file's lock and appends the audit event.
The daemon reads the stored state only, so a rotated or edited log changes nothing.
A retry reuses the id, and the retry matches the record's reason set, so a reordered or extended reason set supersedes it.
The reason sets are compared as sets of `code` and `subject`.
A reload that changes a captain's work area removes the record and leaves its old wake file protected until abandonment.
A wake file is protected from cleanup exactly when its record's state is `ambiguous` or `superseded`, and the protection is derived from the record, never stored as a second list.
A role's wakes are kept in the one map, and the `role` field separates a captain's from a quartermaster's or an admiral's.

## Wake File

Traces To: R-STATE-001, R-STATE-002, R-STATE-004, R-STATE-015, R-STATE-031, R-FMT-013

Machine: `mail.WAKE_FILE`.
Inventory machine 6.
A wake file is a front-matter file in the captain's inbox (see [Inbox Files](file-formats-agent-fleet.md#inbox-files)).
The file has no `state` field and is never rewritten (R-FMT-013), so the folder that holds it is the record of `unread` or not: a file at the top of the inbox is `unread`, and a file in `read/` is `read`, `superseded`, or `expired`.
Which of those three put it in `read/` is not in the file, and the daemon's wake record and the event log hold it.

The states are:

- `unread`: the wake file is at the top of the inbox.
  Waits: the captain reads it, the next delivery supersedes it, or its time limit passes.
- `read`: the captain read it with the mail tool.
- `expired`: it passed its time limit unread.
- `superseded`: a newer delivery replaced it.
- `deleted`: the file is gone.
  Final.

The transitions are:

- `absent` to `unread` on `written`: the body did not fit inline.
- `unread` to `read` on `captain_reads`.
- `unread` to `superseded` on `newer_delivery`.
- `unread` to `expired` on `ttl_passed`.
- `unread` to `deleted` on `undelivered_and_not_ambiguous`.
- `read` or `superseded` or `expired` to `deleted` on `retention_passed`: older than the retention days.

A tidy never moves or deletes a file whose wake record is protected (see [Uncertain Wake](#uncertain-wake)).
The folder move is the whole change to the file, and the reason for it is written to the event log in the same step as a `wake_read` event with `data.wake_id` and `data.reason`.

## Inbox Message

Traces To: R-STATE-001, R-STATE-002, R-FMT-013

Machine: `mail.INBOX_MESSAGE`.
Inventory machine 7.
A message's read state may stay recorded by its folder (R-FMT-013), so the state is `unread` in the inbox and `read` in `read/`, and the state type is an enumeration in the module, not a bare string.

The states are:

- `unread`: the file is directly in the inbox.
- `read`: the file is in `read/`.
- `removed`: the file was deleted with `--force`.
  Final.

The transitions are:

- `absent` to `unread` on `written`.
- `unread` to `read` on `read_command` or `delete_command`.
- `unread` or `read` to `removed` on `delete_force`.

A hand move cannot be told from a tool move, and the tools do not try.
The kind of a file comes from its front matter `kind` and is not decided by its name.

## Operator Alert

Traces To: R-STATE-001, R-STATE-002, R-STATE-004, R-STATE-015

Machine: `alerts.ALERT`.
Inventory machine 8.
An alert is one YAML file with a `state` field (see [Alert File](file-formats-agent-fleet.md#alert-file)), and the file name is the alert's inbox id.
The folder and the name carry no state.
A tool that moves an open alert to `read/` changes nothing about its state.

The states are:

- `open`: the episode is going on.
  Waits: the finding goes inactive, or an operator closes it.
- `closed`: the episode ended, with `closed_at` set.
  Final.
- `damaged`: the file fails its schema.
  Waits: an operator repairs or removes the file.

The transitions are:

- `absent` to `open` on `finding_active`.
- `open` to `closed` on `finding_inactive` or `operator_closes`.
- `open` to `damaged` on `schema_failed`: observed on read, nothing is written.
- `damaged` to `open` on `repaired`.

A damaged alert is reported as a degraded condition that names its path.
A closed alert is final, so a closed file that fails its schema is reported the same way as a damaged file but its state stays `closed`.
A quartermaster alert uses the episode's key, so the same finding finds the same alert, and an inactive finding closes it like any other.

## Captain No-Idle Check

Traces To: R-STATE-027, R-STATE-028, R-STATE-029, R-STATE-001, R-STATE-002, R-STATE-015, R-STATE-026, R-STATE-037, R-FMT-031

Machine: `noidle.CHECK`.
Inventory machines 9 and 10.
One record shape serves a captain check and a duty check, with a `scope` field.
The checks are in the `checks` map of the monitor state file, keyed by `<scope>:<subject>`.
The ladder state lives only there, and the event log only mirrors it.
The log's `MISS` and `CHECKED` lines are no longer read, so the miss count is a stored integer.

A check's key subject is the role holder's name, so the keys are `captain:<name>`, `duty:<holder>`, and `admiral_duty:<holder>`.
A flagged duty result gives the wake reason `duty_flagged`, which is the check's `trigger_reason`, with the duty name as the subject.

A check record holds `scope` (`captain`, `duty`, or `admiral_duty`), `subject`, `state`, `trigger_reason` (a wake reason code), `wake_ids` (a list of ids), `wake_at`, `due_at`, `digest`, `outcome`, `flagged`, `reset_outcome`, `miss_count`, `rung` (`none`, `reprompt`, `admiral`, or `operator`), `card` (`none`, `pending`, or `open`), and `card_key`.
The due time is stored as an absolute time, so a change to the outcome window affects only checks opened afterwards.
The `ack` command writes four fields.

- `state`: the check's state after the ack, as the transitions below set it.
- `outcome`: the latest outcome code that an ack gave for the check's wake, or null.
- `flagged`: whether that wake carried a flag needing action.
  It is true when the wake's reasons hold `stall_likely` or `blocked`, or, for a duty wake, when the daemon found a flag in a duty result and recorded it in the check's `trigger_reason`.
- `reset_outcome`: the reset outcome code of the list below when the outcome counts and so resets the ladder, else null.

The daemon writes every other field, and the field-level ownership is in [Monitor State File](file-formats-agent-fleet.md#monitor-state-file).
A reprompt owed is the state `reprompt_owed`, and there is no separate `violation` flag.

The states are:

- `no_check`: no check is open.
- `window_open`: a window is running until `due_at`.
  Waits: the window passes or an outcome is seen.
- `reprompt_owed`: the window passed with miss 1 and a firmer reminder rides on the next captain wake.
  Waits: a wake delivers the reminder.
- `admiral_notified`: miss 2 reached the admiral.
  Waits: the next window passes or an outcome is seen.
- `operator_card_open`: the ladder reached the operator and a card is open.
  Waits: an outcome is seen, or the operator answers the card.
- `hung_before_wake`: the pane was hung one window before any wake was delivered.
  Waits: the card opens or an outcome is seen.
- `reset`: an outcome ended the check; the record is removed after the reset is mirrored.
  Final.

The transitions are:

- `no_check` to `window_open` on `eligible_wake_delivered`: set `wake_at`, `due_at`, and `digest`.
- `window_open` to `reset` on `outcome_seen` or `fleet_full` or `minimum_working`.
- `window_open` to `reprompt_owed` on `window_passed_miss_1`: set `miss_count` to 1 and `rung` to `reprompt`.
- `reprompt_owed` to `window_open` on `violation_wake_delivered`: start the second window.
- `window_open` to `admiral_notified` on `window_passed_miss_2_with_admiral`: set `rung` to `admiral`.
- `window_open` or `admiral_notified` to `operator_card_open` on `window_passed_miss_3` or `window_passed_miss_2_without_admiral` or `pane_hung`: set `rung` to `operator`.
- `no_check` to `hung_before_wake` on `hung_one_window`.
- `hung_before_wake` to `operator_card_open` on `card_opened`.
- `operator_card_open` or `hung_before_wake` or `admiral_notified` or `reprompt_owed` to `reset` on `outcome_seen` or `fleet_full` or `minimum_working`: close the card, when one is open, with the closing reason `closed_by_outcome`.

An acting captain who is the admiral skips self-escalation and reaches the operator at miss 2.
A duty check has no `admiral_notified` state, and its operator rung is the state `operator_card_open` with a `card` of `pending` until the alert is written and `open` after.
Both scopes use the same table, and a duty check holds the ids of every wake it covers in `wake_ids`.
The miss count and rung survive a restart in the same record.
A miss is written once per outcome window and never per delivery attempt.

The reset outcome is a code from the closed list `board`, `notional`, `blocked_card`, `motion`, `fleet_full`, `minimum_working`, `duty_acted`, `duty_escalated`, and `duty_none_needed`.
A duty outcome is recorded by the same `ack WAKE_ID --outcome CODE` command with the code `acted`, `escalated`, or `none_needed`, which sets the check's state under the lock (OQ-17f).
Pane status is never an outcome.
`duty_none_needed` counts only for a duty wake that carried no flag needing action.

## Episodes

Traces To: R-STATE-037, R-STATE-001, R-STATE-002, R-STATE-015, R-STATE-004

Machine: `noidle.EPISODE`.
Inventory machine 11.
An episode that opened a card, an alert, or a file is stored in the `episodes` map of the monitor state file, in the groups `hung_pane`, `missing_captain`, and `board_unparsable`, keyed by name (the captain's name for `board_unparsable`).
A restarted monitor closes what it opened.

An episode record holds `state`, `since`, `last_card_at`, `cards` (a list of card keys), and `end_condition` (`lookup` or `delivery`).
A card key is an opaque idempotency key, and the parts that made it are stored as the episode's other fields, so no tool takes them apart.

The states are:

- `missing`: the pane or captain is bad or missing.
  Waits: the lookup succeeds or a wake is delivered, depending on `end_condition`.
- `found_closing`: the episode ended and its cards are being closed.
  Waits: every card closes, retried each tick.
- `closed`: every card is closed.
  Final.

The transitions are:

- `absent` to `missing` on `note_missing` or `pane_bad`.
- `missing` to `missing` on `refire_due`: a new card key is added after the re-fire hours.
- `missing` to `found_closing` on `lookup_succeeded` or `wake_delivered`.
- `found_closing` to `closed` on `all_cards_closed`.

## Stuck Input

Traces To: R-STATE-001, R-STATE-002, R-STATE-004, R-STATE-015, R-STATE-037

Machine: `captain_cards.STUCK_INPUT`.
Inventory machine 12.
The input box is read as a tagged value, not as flags.
The reading `state` is `empty`, `draft`, or `unverified`, and `unverified` carries a `cause` of `no_profile`, `no_frame`, or `reflowing`.
A `draft` carries the draft's hash.

The stuck state is stored in the captain's entry as `stuck.state`, with `stuck.draft_hash`, `stuck.ticks`, and `stuck.card_key` beside it.
The states are:

- `clear`: no draft is being counted.
- `counting`: the same draft has been seen for `stuck.ticks` ticks.
  Waits: the draft reaches the limit `prompting.stuck_input_ticks`, or the box becomes empty.
- `card_open`: a card is open for the draft.
  Waits: the box reads empty, or the draft changes.

The transitions are:

- `clear` to `counting` on `draft_seen`.
- `counting` to `card_open` on `same_draft_ticks_reached`.
- `counting` to `clear` on `box_empty`.
- `card_open` to `counting` on `draft_changed`: close the old card with the closing reason `draft_changed` first.
- `card_open` to `clear` on `box_empty`: close the card with the closing reason `box_empty`.

Only an empty box closes the card, so an unverified box or an unwakeable captain leaves it open.
The reason label `stuck_input` is used only for a stuck draft, and a decision-log initialization error uses its own code.

## Daemon Health

Traces To: R-STATE-001, R-STATE-002, R-STATE-015, R-STATE-026, R-COMPAT-006

Machine: `degraded.DAEMON`.
Inventory machine 16.
The daemon's health is stored in the monitor state file as `daemon.state` with `daemon.backoff_seconds`, so a restart keeps the herdr backoff.
The degraded conditions are a stored set, `degraded`, and are never rebuilt by replaying the event log.

The states are:

- `starting`: the process is loading its policy and state.
  Waits: the first tick completes.
- `running`: ticks complete.
- `backing_off`: herdr is unavailable.
  Waits: herdr answers again.
- `stopped`: the process ended.

The transitions are:

- `starting` to `running` on `first_tick_done`.
- `running` to `backing_off` on `herdr_unavailable`: double the backoff up to its cap.
- `backing_off` to `running` on `herdr_available`: reset baselines and the backoff.
- `starting` or `running` or `backing_off` to `stopped` on `exit`.
- `stopped` to `starting` on `start`.

A degraded condition has a `component` and a `condition` from one closed registry in the module, and its record in the `degraded` map holds `component`, `condition`, `since`, `subject`, and `detail`.
Entering writes the record once, and leaving removes it and appends an audit event.
The registry's conditions are `herdr_unreachable`, `old_format_file`, `policy_invalid_reload`, `heartbeat_stale`, `seat_watch_stream_dropped`, `state_file_unwritable`, and the notifier's `notifier_missing`, `notifier_failing`, and `notifier_session_unreachable`, an initial list that [Open Questions](open-questions.md) asks to be checked against the code.
The seat watcher uses the same stored set and has no private flag beside it.
An old-format file is a degraded condition that names the file and the migration skill, and the monitor keeps running unless the file is its own policy or state file (R-COMPAT-006).

The outside watchdog's episodes are alerts (see [Operator Alert](#operator-alert)), classed `daemon_down`, `stale_heartbeat`, or `herdr_unreachable` when opened, and the daemon's duty alerts are classed `duty_no_outcome` when the operator rung is reached by missed duty outcomes and `duty_pane_hung` when the duty holder's pane is hung or unreadable; an episode that changes class keeps its first class.

## Watch List Membership

Traces To: R-STATE-001, R-STATE-002, R-STATE-015, R-STATE-038

Machine: `watchlist.WATCH`.
Inventory machine 17.
Membership and the miss counter are stored once, in the seat record as `watch.state` and `watch.misses`.
Only the daemon writes `watch.state` and `watch.misses`, as the monitor state file says; the seat watcher keeps its own count of listings that lacked a seat in memory only, and reports through the seat's `state` and the `seat_gone` event, which the daemon reads.
A persistent watcher and an on-call agent are excluded from miss counting.

The states are:

- `watched`: the name is in the list.
- `missing`: the name was absent from the listing, with `watch.misses` consecutive misses.
  Waits: the name reappears or the misses reach `hang_watch.miss_ticks`.
- `dropped`: the name was removed after too many misses.
- `released`: the seat watcher released the seat, so the listing hides it.
  Waits: the pane vanishes.
- `forgotten`: the pane vanished and the name was removed from the list.
  Final.

The transitions are:

- `absent` to `watched` on `seat_new`.
- `watched` to `missing` on `name_absent`: set `watch.misses` to 1.
- `missing` to `missing` on `name_absent`: add one to `watch.misses`.
- `missing` to `watched` on `name_present`: set `watch.misses` to 0.
- `missing` to `dropped` on `miss_ticks_reached`: remove the name from the list.
- `dropped` to `watched` on `seat_new`.
- `watched` to `released` on `seat_released`: the daemon reads a `seat_gone` of reason `released`, or the seat record's `state` of `unknown` with cause `pane_without_agent` while the pane is live.
- `released` to `forgotten` on `pane_vanished`: remove the name from the list.

A failed drop leaves the count at the limit and retries on the next tick, with its warning written once for the episode.

## Notification Outcome

Traces To: R-STATE-001, R-STATE-002, R-STATE-015, R-OUT-012, R-OUT-009

Machine: `notify.NOTIFICATION`.
Inventory machine 21.
Each notification has one record in the `notifications` map of the monitor state file, keyed by the notification key, with `state`, `at`, and `detail`.
The held count is a count of records in the held states, so a wording change cannot stop it.

The states are:

- `sent`: the desktop notification was shown.
  Final.
- `failed`: the notifier returned an error.
  Final.
- `held_quiet_hours`: the quiet-hours gate holds it.
  Waits: the quiet hours end, or the hold ends in `dropped`.
  With `quiet_hours: drop` the note goes to `dropped` at once instead of waiting.
- `held_rate_limit`: the rate limit holds it.
  Waits: the rate limit window frees, or the hold ends in `dropped`.
- `dropped`: the gate dropped the held notification.
  Final.

The transitions are:

- `absent` to `sent` or `failed` or `held_quiet_hours` or `held_rate_limit` on `notify`.
- `held_quiet_hours` or `held_rate_limit` to `sent` on `gate_opened`.
- `held_quiet_hours` to `held_rate_limit` on `rate_limit_met`: the quiet hours ended and the released note meets the rate limit.
- `held_quiet_hours` or `held_rate_limit` to `failed` on `notifier_error`: the notifier returned an error when the hold was released.
- `held_quiet_hours` to `dropped` on `quiet_hours_drop`: the policy's `quiet_hours` is `drop`.
- `held_quiet_hours` or `held_rate_limit` to `dropped` on `hold_expired`.

The hold's expiry follows the existing notification rules, which are not moved by this change; see [Open Questions](open-questions.md).

## Backend Status

Traces To: R-STATE-044, R-STATE-045, R-STATE-046, R-STATE-047, R-STATE-067, R-STATE-068, R-STATE-001, R-STATE-002, R-STATE-015

Machine: `backends.BACKEND`.
Inventory machine 22.
Each backend entry of the host-wide registry has a `status`, and the machine's table is in the owning module.

The states are:

- `available`: a fleet with an allocation and room may start seats on it.
- `reserved`: only the fleet named in `reserved_for` may use it.
- `away`: no fleet may use it until `away_until`.
  Waits: the time `away_until` passes.
- `suspect`: no fleet may use it.
  Waits: a health check passes, or an operator acts.

The transitions are:

- `available` or `reserved` or `away` to `reserved` on `operator_reserves`: set `reserved_for` to a fleet name.
- `available` or `reserved` to `away` on `operator_reports_away`: set `away_until`.
- `away` to `away` on `reported_away_again`: replace `away_until`.
- `away` to `available` on `away_until_passed`: clear `away_until`.
- `available` or `reserved` or `away` to `suspect` on `marked_suspect`: set `suspect_since`.
- `suspect` to `available` on `health_check_passed`, set by the fleet monitor, with `consecutive_failures` reset to 0.
- `suspect` to `suspect` on `health_check_failed`: add 1 to `consecutive_failures`; at 3 the monitor alerts the quartermaster once.
- `reserved` or `away` to `available` on `operator_releases`.

A reader that finds an `away` entry past its return time treats it as `available` through one function, and the first command that holds the registry's lock writes the transition.
A `reserved` entry without `reserved_for` and an `away` entry without `away_until` fail the schema.
A reader that cannot read the registry reports the error record `registry_unreadable`, and `unknown` is not a status.
Each entry records `set_by`, an address, and `set_at`, a time, for every change (R-STATE-068).

The setters are:

- `available`: the quartermaster, the admiral, or the fleet monitor on `health_check_passed`.
- `reserved`: the quartermaster or the admiral only.
- `away`: the quartermaster, the admiral, or the fleet monitor on a detected usage cap with a known reset time.
  The monitor clears it when the return time passes.
- `suspect`: the fleet monitor on repeated errors, or a captain that flags what its seats see.

The operator may override any status, and no status waits on the operator (R-STATE-067).
A setter that is not listed for the status is refused with the error record `status_not_allowed`.

## Suspect Backend Check

Traces To: R-STATE-047, R-STATE-064, R-STATE-065, R-STATE-066

The fleet monitor checks each `suspect` backend every `backend_check.every_seconds`, 900 by default, and gives each check `backend_check.limit_seconds`, 60 by default.
Both are policy keys under `backend_check` and are configurable.

A check takes these steps in order.

1. When a seat on the backend completed a reply within the last 300 seconds, the check passes and no prompt is sent.
2. Otherwise, when any seat on the backend is working, the check is skipped and no prompt is sent.
3. Otherwise the monitor sends one test prompt through the backend's gateway at the lowest priority, and it asks for no queueing.
   When no slot is free, the send fails at once and the check is skipped.
4. A reply within the limit passes the check, and an error or no reply within the limit is a real failure.

Every check writes one `backend_check` event with `data.backend`, `data.result` (`passed`, `failed`, or `skipped`), and, for a skip, `data.cause` (the causes are `seat_working` and `no_slot`).
A skipped check is never a failure and does not change `consecutive_failures`.
Three real failures in a row alert the quartermaster once, and the backend stays `suspect`.
The check never sends a prompt to a seat that is working, so it cannot disturb a running seat.

## Pool Task

Traces To: R-STATE-001, R-STATE-002, R-STATE-003, R-STATE-043

Machine: `board.POOL_UNIT`.
Inventory machine 23.
A pool task's state is derived from its tag, assignee, and status by one function, and it is not stored.
The tag names `pool` and `notional` are constants of the task module and are checked as a closed vocabulary, so a misspelled tag is a validation warning.

The states are:

- `unstarted`: an open task with the `pool` tag, status `pending`, and no assignee.
- `assigned`: a `pool` task with an assignee and status `pending`.
- `started`: a `pool` task whose status is `in_progress` or `in_review`.
- `paused`: a `pool` task whose status is `blocked`, so it counts as started again once it leaves `blocked` (OQ-17g).
- `closed`: a `pool` task in a final status.
  Final.

The transitions are:

- `unstarted` to `assigned` on `captain_assigns`.
- `assigned` to `unstarted` on `assignee_removed`.
- `assigned` to `started` on `agent_starts`.
- `started` to `paused` on `task_blocked`.
- `paused` to `started` on `task_unblocked`.
- `started` or `paused` to `closed` on `task_finished`.
- `unstarted` or `assigned` to `closed` on `task_finished`.

The fleet warns that the pool is low when the count of `unstarted` tasks is below `evergreen.min_units`.

## Trust Record

Traces To: R-STATE-001, R-STATE-002, R-STATE-015, R-STATE-003

Machine: `trust.TRUST`.
Inventory machine 25.
Every record class returns one trust state, and the suite does not store it, because the record belongs to the agent's own tool.

The states are:

- `trusted`: the tool trusts the agent's folder.
- `untrusted`: no trust record covers it.
- `refused`: the tool refuses the folder.
- `unknown`: the record cannot be read.
- `unwritable`: the suite cannot write a record.
  Waits: an operator fixes the record's location or permission.

The transitions are:

- `untrusted` to `trusted` on `grant_applied`.
- `untrusted` to `unwritable` on `write_failed`.
- `unwritable` to `untrusted` on `writable`.
- `trusted` or `untrusted` or `refused` to `unknown` on `unreadable`.
- `unknown` to `trusted` or `untrusted` or `refused` on `readable`.

For a kind whose record only shows that a file exists, `trusted` means that the file exists.
A launch stopped at a trust dialog reports `needs_trust` and names the trust switch when it applies.

## Budget Reading and Alert

Traces To: R-STATE-001, R-STATE-002, R-STATE-015, R-OUT-012

Two machines serve the budget watch, and their state is in the budget-watch file (see [Budget Watch File](file-formats-agent-fleet.md#budget-watch-file)).

Machine: `budget_watch_state.READING`.
Inventory machine 26, the reading half.
Its states are:

- `ok`: the meter reading is fresh and valid.
- `stale`: the reading is older than the allowed age.
- `unknown`: the reading could not be taken or parsed.

Its transitions are:

- `ok` to `stale` on `age_exceeded`.
- `stale` to `ok` on `fresh_reading`.
- `ok` or `stale` to `unknown` on `unreadable`.
- `unknown` to `ok` on `fresh_reading`.

Machine: `budget_watch_state.ALERT`.
Inventory machine 26, the alert half.
Its states are:

- `pending`: no recipient has been reached.
  Waits: a delivery attempt, or `abandoned` after the alert's age limit.
- `partly_delivered`: some recipients were reached.
  Waits: the remaining recipients are retried, or `abandoned` after the alert's age limit.
- `delivered`: every recipient was reached and the log and inbox steps are done.
  Final.
- `abandoned`: the alert's age limit passed first.
  Final.

Its transitions are:

- `pending` to `partly_delivered` on `some_delivered`.
- `pending` or `partly_delivered` to `delivered` on `all_delivered_and_logged`.
- `pending` or `partly_delivered` to `abandoned` on `age_limit_passed`.

An alert record holds `state`, `recipients` (a list of `recipient`, `outcome`, and `exit_code`), and `steps_done`, a list from the closed list `logged` and `inbox`.
A recipient outcome is a code from the closed list `delivered`, `queued`, `missing`, `blocked`, and `error`.
It is made from the send outcome of the [send report](state-machines-herdr.md#send-outcomes): `sent` gives `delivered`, `queued` gives `queued`, `target_missing` and `target_invalid` give `missing`, every refusal gives `blocked`, and every other outcome gives `error`.
The age limit is the alert's window under the existing budget watch rules, which are not moved by this change.
The watch window and the degraded key are stored as two fields each (proposed change P-09).
