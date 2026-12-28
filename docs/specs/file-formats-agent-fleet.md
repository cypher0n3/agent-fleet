# Agent Fleet Files

## Overview

This document specifies the on-disk formats of the files that the `agent-fleet` skill maintains.
It applies the rules of [File Formats](file-formats.md) and meets the [On-Disk Format Requirements](../requirements/on-disk-format-requirements.md).
Each file begins with the `schema` and `kind` fields of the [header](file-formats.md#header), and every time is in the [stored time form](file-formats.md#time-forms).

## Monitor State File

Traces To: R-STATE-039, R-STATE-040, R-STATE-012, R-STATE-013, R-STATE-027, R-STATE-030, R-STATE-037, R-STATE-038, R-STATE-057, R-FMT-009, R-FMT-024

The fleet monitor's state file is `state.yaml`, kind `agent-fleet-monitor-state`, in the fleet's state folder.
Its schema lists every key, and the monitor checks the file against it on load and before every write.
There is one such file for each fleet, and every top-level key has one owning module, or a stated owner for each part of it, the module that writes it and reads it back, named in the list below (R-STATE-040).
No registry of readers is kept or tested, and a key that its owning module does not read is removed from the schema.
Only the owning modules write the file, and each write is under the file's lock.
The file holds explicit states and no flag that only makes sense with another flag.

The top-level keys are these.

- `meta`: `created` and `updated`.
  Owner: `fleet_monitor.py`.
- `heartbeat`: `at`, the time of the last completed tick, and `next_tick_due`.
  Owner: `fleet_monitor.py`.
- `daemon`: `state` (see [Daemon Health](state-machines-agent-fleet.md#daemon-health)), `backoff_seconds`, and `since`.
  Owner: `fleet_monitor.py`.
- `seats`: a map from `name@fleet` to the seat record below.
  Owner: `seat_watch.py`, except the seat record's `session`, which `fleet_agents.py` owns because the launch and relaunch commands write it, and which it may create as a record holding only `state: unknown` and `session` when no seat record exists yet, because a launch or a relaunch can come before `seat_watch.py` has seen the seat, and the fields `output_hash`, `since`, `pane`, and `watch`, which `fleet_monitor.py` owns because the daemon's stall hash and watch counter write them.
- `seat_anchor`: a map from an agent's name to its anchor, a record of `server_instance`, `pane_id`, `terminal_id`, `tui`, `cwd`, and `session`, the seat's identity for restoring its name, and an optional `unrestored` string holding the cause while the name is reported as not restored.
  Owner: `fleet_monitor.py`, which alone creates, refreshes, and drops the entries, because the anchor belongs to the daemon's lookup and no seat record holds it.
- `captains`: a map from a captain's name to the captain record below.
  Owner: `fleet_monitor.py`.
- `checks`: the no-idle checks, a map from `<scope>:<subject>` to the check record of [Captain No-Idle Check](state-machines-agent-fleet.md#captain-no-idle-check).
  Owner: `fleet_monitor.py`, except the four fields `state`, `outcome`, `flagged`, and `reset_outcome` of a check record, which `event_log.py` owns because its `ack` command writes them.
- `wakes`: the uncertain wakes, a map from wake id to the record of [Uncertain Wake](state-machines-agent-fleet.md#uncertain-wake).
  Owner: `fleet_monitor.py`, except the record's `state` and `outcome` fields, which `event_log.py` owns because its `ack` command writes them.
- `episodes`: the groups `hung_pane`, `missing_captain`, and `board_unparsable`, each a map from a name to the episode record of [Episodes](state-machines-agent-fleet.md#episodes).
  Owner: `fleet_monitor.py`.
- `degraded`: the active degraded conditions, a map from `<component>.<condition>` to its record.
  Owner: `fleet_monitor.py` for the conditions of the component `fleet-monitor`, `seat_watch.py` for those of the component `seat-watch`, and `fleet_notify.py` for those of the component `notifier`.
- `notifications`: a map from a notification key to its record.
  Owner: `fleet_notify.py`.
- `readings`: a map from a pool name to the pool's readings, as the reading record below.
  Owner: `meter_reader.py`.
- `notional`: a map from a pool name to the notional gate's record for it, as below.
  Owner: `fleet_monitor_policy.py`, whose `notional-gate` command is the gate.
- `notes`: the agent notes' counters, as below.
  Owner: `fleet_notify.py`.
- `send_exceptions`: a map from an exception id to its record of `target`, `wrapper_error`, `result`, and `at`.
  Owner: `event_log.py`, whose `exception` command writes it.
- `grants`: a map from a grant record id to the grant's `status`, `started_at`, and `baseline`, the pool's `used` value at the grant's first use, with the last two null until the status is `started`, per [Grants](state-machines.md#grants).
  Owner: `fleet_backends.py`.

The seat record holds the state of one watched seat (R-STATE-012) and the data that a state needs beside it (R-STATE-008).

- `state`, `blocked_cause`, and `unknown_cause`, per [Seat State](state-machines.md#seat-state).
- `herdr_status`: the raw herdr status string, kept only when it was outside the known list.
- `output_hash` and `since`: the hash of the seat's output and the time it was first seen.
- `pane` and `tui`: the seat's herdr pane id and its TUI.
  The stall hash fields `output_hash`, `since`, and `pane`, and the whole `watch` record, are written by the daemon.
- `session`: `state` (`known`, `pending`, or `unknown`) and `id`, the agent's last session id.
  This is the only stored record of an agent's session (R-STATE-057).
- `watch`: `state` and `misses`, the one stored miss counter of the name (R-STATE-038).

The captain record holds the state of one captain the monitor wakes (R-STATE-013).

- `state`: the result of the last tick, one of the [wake cycle](state-machines-agent-fleet.md#captain-wake-cycle) results.
- `backoff`, `pacing`, `hold`, and `dispatch`, as [Per-Captain Wake Record](state-machines-agent-fleet.md#per-captain-wake-record) lists.
- `routine_duties`: `state` and `last_wake_at`.
- `cadence`: `hang_at`, the time of the last delivered hang wake.
- `duty_wakes`: a map from a duty name to a record of `last_wake_at`, the time of the last delivered wake of that duty.
- `stuck`: `state`, `draft_hash`, `ticks`, and `card_key`.

The reading record of a pool holds `latest`, the newest reading, `latest_ok`, the newest readable reading, `latest_live`, the newest reading that was not a dry run, `latest_settled`, the newest readable reading of a window that was not pending, `last_no_drift`, the newest reading whose window drift was `none`, `day_start`, the first reading of the local day, and `recent`, a list of the readings whose value changed in the last 24 hours, oldest first.
A reading is a record of `read_at`, `result` (`ok` or `unreadable`), `dry_run`, and, for `ok`, `type`, the value type from the closed list `used_percent`, `used_amount`, and `balance_amount`, as [Windows and Readings](fleet-budget.md#windows-and-readings) defines, `used`, `start`, `resets`, `drift`, `early_reset`, and the optional `free_resets`, `applicable`, and `free_expires`.
An `unreadable` reading holds `error` in place of those, a code from the closed list of meter error codes (`command_failed`, `command_timeout`, and `invalid_output`).
Each field holds a reading or null, and nothing in the log is read to find any of them.

The notional gate's record of a pool holds `seats`, `burn_check`, and `burn`.
`seats` is a map from a seat name to `tui`, `model`, `effort`, `started_at`, `used`, and `resets`; a record is written when the gate allows the seat, kept while the seat's task is `blocked`, and removed when the task reaches a final status.
`burn_check` is null or a record of `started_at`, `used`, and `resets`.
`burn` is a map from a model to a map from an effort to a list of the last ten measured points per hour, oldest first.

The notes record holds `last_shown`, a map from a note level to the time of the last note shown at that level, `held`, a list of records of `key`, `at`, and `cause` (`rate_limit` or `quiet_hours`) for the notes held since the last note shown, and `recent`, a list of records of `at`, `level`, `result`, and optionally `sender` for the notes of the last 24 hours, where `sender` is the address that the per-sender urgent limit counts, oldest first.

A reload that changes a captain's work area or name removes that captain's record.
An example, shortened:

```yaml
schema: 1
kind: agent-fleet-monitor-state
meta:
  created: 2026-12-27T09:00:00-05:00
  updated: 2026-12-27T15:04:05-05:00
heartbeat:
  at: 2026-12-27T15:04:05-05:00
  next_tick_due: 2026-12-27T15:05:05-05:00
daemon:
  state: running
  backoff_seconds: 0
  since: 2026-12-27T09:00:00-05:00
seats:
  worker1@demo:
    state: working
    pane: w1:p2
    tui: claude
    session:
      state: known
      id: 0f3c9a52
    watch:
      state: watched
      misses: 0
captains:
  captain:
    state: delivered
    routine_duties:
      state: idle
      last_wake_at: 2026-12-27T11:04:05-05:00
checks: {}
wakes: {}
episodes:
  hung_pane: {}
  missing_captain: {}
  board_unparsable: {}
degraded: {}
notifications: {}
readings: {}
notional: {}
notes:
  last_shown: {}
  held: []
  recent: []
send_exceptions: {}
grants: {}
```

## Event Log

Traces To: R-FMT-002, R-FMT-003, R-FMT-004, R-FMT-030, R-FMT-031, R-OUT-013, R-STATE-026

The event log is an append-only YAML file, kind `agent-fleet-event-log`, with one `events` list.
Each entry is a record with these fields, in this order.

- `at`: the time of the event.
- `event`: the event name, from the closed list below.
- `subject`: what the event is about, an address, a pool name, a backend name, or a wake id, as one field in one form.
- `actor`: who caused it, an address, when a person or agent did.
- `data`: a mapping of typed values that belong to the event, such as `used`, `start`, `resets`, `pane`, `session`, `old`, and `new`.
- `detail`: optional free text for people.

The writer accepts an event name only when it is in the closed list, and it checks the `data` keys of the event against the list's entry (R-FMT-004).
The closed list is the key `event_names` of the data file `skills/agent-fleet-lib/assets/closed-lists.yaml`, the one file of every closed list, with each event's required and optional `data` keys and their types, and it is published here as the names below.

The event names are these.

- Budget: `meter`, `carried`, `jump`, `amount`, `amount_warn`, `amount_stop`, `spill`, `stop`, `breach`, `floor`, `early_reset`, `reset_usable`, `reset_expiring`, `window_drift`, `meter_up`, `meter_down`, `budget_add`, `meter_command`, `window_end`, `day_end`, `grant_start`, `notional_start`, `burn`, `budget_end`, and `budget_override`.
- Agents lane and rename changes: `agent_lane_move`, `agent_lane_map`, `agent_lane_board`, `agent_lane_watch`, `agent_rename_move`, `agent_rename_map`, `agent_rename_policy`, `agent_rename_watch`, `agent_rename_board`, `agent_trust`, and `agent_entry_change`.
- Backends: `backend_add`, `backend_set`, `backend_unset`, `backend_remove`, `backend_limit_set`, `backend_limit_move`, `backend_limit_remove`, and `over_allocation`.
- Agents and seats: `agent_launch`, `agent_relaunch`, `agent_stop`, `seat_new`, `seat_gone`, `watch_miss`, `watch_drop`, and `watch_drop_failed`.
- Wakes and checks: `miss`, `checked`, `review_wake`, `review_retry`, `ack`, `wake_read`, `wake_delayed`, and `backend_check`.
- Health and notices: `degraded`, `recovered`, `notify`, `delivery`, `alert_opened`, `alert_closed`, `note`, and `send_exception`.

The list is the initial closed list, and [Open Questions](open-questions.md) asks that it be checked against every line family that the code writes today.

The detail of an entry is free text and no tool reads a value from it.
A reader that needs a value reads `data`.

An agent may add a `note` event, whose only content is its `detail`, and no tool reads meaning from a note (R-FMT-030).
A captain's acknowledgement of a wake is an `ack` event with `data.wake_id`, an optional `data.outcome` from the closed list `read`, `acting`, `deferred`, `declined`, `acted`, `escalated`, and `none_needed`, of which the first four are the outcomes of a captain wake and the last three the outcomes of a duty wake, absent in an old ack that has only `data.wake_id`, and an optional `detail` (R-FMT-031).
The one `ack` command of the event-log tool, `ack WAKE_ID [--outcome CODE]`, records receipt at once and adds the outcome with the ack or later, and it also sets the wake or check state in the monitor state file, so no tool reads these events back to learn a state (see [Uncertain Wake](state-machines-agent-fleet.md#uncertain-wake)).

The log's rotation carries no line forward, because no ladder state lives in the log.
A rotated file's name holds a compact time for sorting only, and no tool reads a time from it.
An example entry:

```yaml
events:
  - at: 2026-12-27T15:04:05-05:00
    event: agent_relaunch
    subject: worker1@demo
    actor: captain@demo
    data:
      pane: w1:p2
      session_kind: clean
      old_session: 0f3c9a52
      new_session: 7be21d04
      outcome: ok
    detail: cleared context on the owner's instruction
```

### Event Data Keys

The `data` keys of an event are named once, here or in the specification that writes the event, and the writer refuses an event whose `data` holds a key that is not named.
The events that another specification already describes keep their keys there: the budget events in [Fleet Budget](fleet-budget.md), `notional_start`, `grant_start`, `miss`, `checked`, `review_wake`, `review_retry`, `wake_delayed`, `backend_check`, `degraded`, `recovered`, and `delivery` in [Agent Fleet](agent-fleet.md) and [Fleet Budget](fleet-budget.md), `agent_trust` in [Fleet Configuration and Agent File Layout](fleet-config.md), and `send_exception` in [Agent Fleet](agent-fleet.md).
These are the keys of the rest.

- `agent_lane_move`, `agent_lane_map`, `agent_lane_board`, and `agent_lane_watch`: `agent` (an address), `old` and `new` (the lane names, null for none).
- `agent_rename_move`, `agent_rename_map`, `agent_rename_board`, `agent_rename_policy`, and `agent_rename_watch`: `old` and `new` (the names), and `count` (how many places that step changed).
- `agent_entry_change`: `agent`, `key`, `old`, and `new`.
- `backend_add` and `backend_remove`: `backend` (the registry name) and `type`.
- `backend_set` and `backend_unset`: `backend`, `field`, `old`, and `new`.
- `backend_limit_set`, `backend_limit_move`, and `backend_limit_remove`: `backend`, `fleet`, `old`, and `new` (the limits, null for none).
- `agent_launch`, `agent_relaunch`, and `agent_stop`: the relaunch event record of [Agent Life Cycle](state-machines-agent-fleet.md#agent-life-cycle), that is `action`, `outcome`, `session_kind`, `old_session`, `new_session`, `pane`, and `step`.
- The backend events `backend_add`, `backend_set`, `backend_unset`, `backend_remove`, `backend_limit_set`, `backend_limit_move`, and `backend_limit_remove` also take the optional key `ruling`, the `LOG:N` string of the ruling that a caller other than the operator cited.
- `seat_new`: `agent` and `pane`.
- `seat_gone`: `agent`, `pane`, and `reason`, one of `closed`, `exited`, `released`, `pane_vanished`, or `missing`.
- `watch_miss` and `watch_drop`: `agent` and `misses`, and `watch_drop_failed` adds `error`.
- `alert_opened`: `alert` (the alert id), `class`, and `subject`; `alert_closed`: `alert`, `class`, and `reason`.
- `ack`: `wake_id` and optionally `outcome`, as below.
- `wake_read`: `wake_id` and `reason`, one of `read`, `superseded`, and `expired`.
  It is written for every move of a wake file to `read/`, by the mail tool for a `read`, a `drain`, or a `delete`, and by the daemon's tidy for `superseded` and `expired`.
- `note`: none, since its only content is its `detail`.

## Wake Log

Traces To: R-FMT-005, R-FMT-006, R-OUT-009, R-FMT-024

The wake log, `wake_log.yaml`, kind `agent-fleet-wake-log`, holds one entry for each captain assessment, appended in time order under an `entries` list.
An entry holds `at`, `captain`, `decision` (`wake`, `skip`, or `error`), and `result`, the tick result.
For a skip or an error, it holds `reason`, a record of `code`, `subject`, and `detail`, and when a remedy exists it holds `remedy`, a separate record of `code` and `command`.
It also holds `reasons`, `warnings`, and `alarm`, as records (P-01), `delivery_form` (`inline` or `file`) and `wake_file` (file delivery only) as entry fields, and a `send` record with `wake_id`, which is absent when the send was refused before the wake was composed, and `outcome`, `reason`, `exit_code`, `retryable`, and `stop`, and `focused` for information only.
When a wake reason was held, the entry also holds `held`, a string naming the held reason and why, such as `work-pending: fleet full`.
The codes and record shapes are in [Skip Codes](state-machines-agent-fleet.md#skip-codes) and [Wake Log Warnings and Alarms](state-machines-agent-fleet.md#wake-log-warnings-and-alarms).
Every other field keeps its name and meaning.

## Alert File

Traces To: R-STATE-001, R-FMT-024, R-FMT-011

An operator alert is one inbox file in the operator's inbox, with `kind: agent-fleet-message` and `message_kind: alert` (P-04).
It replaces the old header line, the appended trailer line, and the file name suffix.
Its front matter has the fields of [Inbox Files](#inbox-files) and the fields below, and the alert's text is the body.

- `id`: the inbox id of [Inbox Files](#inbox-files), which is also the file stem, such as `20261227T150405-0500-fleet-monitor-captain-missing`.
- `key`: the episode's key, which is a stored field and is never read back from the file name.
- `class`: the episode class, set when the alert opens.
- `state`: `open`, `closed`, or `damaged` as [Operator Alert](state-machines-agent-fleet.md#operator-alert) defines, where `damaged` is only ever read and never written.
- `closed_at`: the time the alert closed, null while open.
  The time it opened is the `sent` field, so no instant is stored twice (R-FMT-016).

## Inbox Files

Traces To: R-FMT-010, R-FMT-011, R-FMT-012, R-FMT-013, R-FMT-032, R-FMT-035, R-FMT-024, R-STATE-031

Every inbox file is front matter and a body.
A file's kind is in its front matter, so no file is classified by its name or by sniffing.

Every inbox file has `kind: agent-fleet-message`, one schema, and a `message_kind` field from the closed list `message`, `wake`, and `alert` (OQ-11).
The common front matter fields, in order, are `schema`, `kind`, `message_kind`, `id`, `from`, `to`, `sent`, `subject`, `in_reply_to`, and `pane`.
A message has `message_kind: message` and only the common fields.

- `id`: unique within the fleet, built as the compact local time, the sender's name, and the slug of the message title, which is the `subject`, joined with hyphens, and it names no recipient (OQ-17e).
  The slug is deterministic: the title in lowercase, each run of characters outside `a-z` and `0-9` replaced by one `-`, leading and trailing `-` trimmed, and cut to at most 40 characters with a trailing `-` trimmed again; a message with no title, or a title that leaves nothing, has the slug `message`.
  Two messages in the same second with the same sender and slug get `-2`, `-3`, and so on, after the slug.
  The id is also the file stem, so the file is `<id>.md`.
  This one id form covers all three message kinds, since they are one file kind (OQ-11, OQ-17e): the slug of a wake or an alert with no `subject` is built from its first reason code for a wake, such as `routine-duties` for `routine_duties`, and from its `class` for an alert, with the same rules, and is `message` when that is empty too.
- `from` and `to`: `name@fleet` addresses, with the forms of [Addresses and Identities](file-formats.md#addresses-and-identities).
- `sent`: the send time.
- `subject`: omitted when none is given.
- `in_reply_to`: the id of the message this answers, when it answers one.
- `pane`: the sender's herdr pane, when known.

A message or wake file is never changed after it is written, and its read state is the folder that holds it, `read/` for read and the inbox top for unread (R-FMT-013).
A wake file has `message_kind: wake`, and beside the common fields it has `expires`, `reasons` (a list of `code` and `subject` records), and no `state` field; its `id`, in the form of [Inbox Files](#inbox-files), is the wake id.
The wake id is the file stem, and the wake file state of [Wake File](state-machines-agent-fleet.md#wake-file) comes from the folder that holds the file (P-05).
The body of a wake file is the wake text and may stay free text.
An example message:

```yaml
---
schema: 1
kind: agent-fleet-message
message_kind: message
id: 20261227T150405-0500-captain-review-needed
from: captain@demo
to: worker1@demo
sent: 2026-12-27T15:04:05-05:00
subject: Review needed
---
Please review the change on the branch and reply when done.
```

## Budget Watch File

Traces To: R-FMT-024, R-OUT-012, R-STATE-040, R-FMT-025

The budget watch file, kind `agent-fleet-budget-watch`, holds `pools`, a map from pool name to the pool's watch state, and each pool state holds these keys.

- `last_sample`: the previous reading, a record of `used`, `read_at`, `window`, and the optional `target`, `day_target`, and `spent`.
- `last_window`: the pool's newest window shortfall, a record of `at`, `used`, `target`, and `short`, or null before the first window ends.
- `down` and `failures`: whether the meter is marked down, and the count of consecutive unreadable reads.
- `book`: a map from an alert's key to the alert record of [Budget Reading and Alert](state-machines-agent-fleet.md#budget-reading-and-alert), kept for today and yesterday only.
The book and the `restop_points` rule cover every marker, so the watch file holds no separate marker list.

A window is the record `{start, resets, read_at, drift, early_reset}` wherever one is stored, in place of the string `<start>|<resets_at>` (P-09).
`start` and `resets` are times, `read_at` is the time of the reading that showed the window, and `drift` is the closed-list state of the window's drift, one of `none`, `moved`, and `mismatch`, with `early_reset` as its own field of the window and not a drift state.
A degraded key is `degraded: {component, condition}`, two fields, in place of `<component>: <what>` (P-09).

An alert record holds `day`, `type`, `pool`, `window`, `scope`, `line`, `values`, `text`, `recipients`, `workers`, `worker_text`, `outcomes`, and `state`.

- `recipients` and `workers` are lists of records, each with `recipient` as a `name@fleet` address, and an empty list is `[]` and never the word `nobody`.
- `outcomes` is a list of records of `recipient`, `outcome`, and `exit_code`, with `outcome` from the closed list of [Budget Reading and Alert](state-machines-agent-fleet.md#budget-reading-and-alert) (P-11).
- `state` and `steps_done` are the alert's delivery progression, in place of the booleans `complete`, `logged`, and `inbox`.

A marker record holds `type`, `window`, `scope`, `line`, and `day`, which are the four parts that the old key joined with a vertical bar and the day of its last sighting (P-09).
No stored key is a string that holds several fields.

## Budget Records File

Traces To: R-FMT-024, R-FMT-025, R-FMT-014, R-FMT-018

The budget record store, kind `agent-fleet-budget-records`, is host-wide, in the quartermaster's state folder, and only `add` and `end` write it.
It holds `records`, a list in the order written, and each record keeps the fields of [Writing Records](fleet-budget.md#writing-records) with these changes.

- `id` is `<pool>-<type>-<compact local time of set_at>`, with `-2`, `-3` added for two records of the same pool and kind in one second.
- `set_by` is a record of `address`, a `name@fleet` string, `role`, and `pane`, with the pane as its own field (R-FMT-032).
- Every time follows the stored time form, and `until` and `due` may be absent.

## Backend Seats File

Traces To: R-FMT-024, R-FMT-025, R-STATE-040

The record of the backend each live agent runs on, kind `agent-fleet-backend-seats`, is host-wide, in the quartermaster's state folder, written under a lock.
It holds `seats`, a list of records, each with `fleet`, `agent`, `backend`, and `started_at`.
Every read prunes the list against the live herdr listing, so a closed seat frees its place without a command.

## Temp Agents File

Traces To: R-FMT-024, R-FMT-025

The record of temporary agents, kind `agent-fleet-temp-agents`, sits beside the backend seats file, written under a lock.
It holds `agents`, a list of records, each with `fleet`, `agent`, `pane`, and `started_at`.
A row matches a live seat only by both agent name and pane, as [Seats With No Entry](backend-capacity.md#seats-with-no-entry) states.

## Pace File

Traces To: R-FMT-024, R-FMT-025, R-OUT-001

The check-in result file, kind `agent-fleet-pace`, is the YAML document that `fleet-budget check-in` prints, with the header added, written to the quartermaster's state folder in place of a second form.
It holds `generated_at`, `records`, `pools`, and `alerts_today`, as [Check-In](fleet-budget.md#check-in) shows, and it is replaced whole by each check-in.

## Hygiene Result File

Traces To: R-FMT-024, R-FMT-025

The hygiene count's result file, kind `agent-fleet-hygiene`, is the YAML document that `repo-hygiene` prints, with the header added, written to the quartermaster's state folder and replaced whole by each run.
The worktree count is the lines of `git worktree list`, so it includes the main worktree.
It holds `generated_at` and `repositories`, a list of records with `work_area` (the captain's work area path, since the fleet counter loops over every captain's work area and two areas may hold same-named repositories), `repository`, `branches`, `worktrees`, `branch_cap`, `worktree_cap`, and `over_cap`.

## Hang Watch File

Traces To: R-FMT-024, R-FMT-025, R-STATE-038

The hang watch list, kind `agent-fleet-hang-watch`, is in the fleet's configuration folder and is written only by `fleet-monitor-policy watch`.
It holds `captains`, a map from a captain's name to a list of watch records.
A watch record holds exactly one of `name`, a herdr name in lowercase, and `pane`, a pane id for a seat that herdr cannot name.
The command line writes the second form as `pane:<id>`, and the file stores it as the `pane` field.
The list holds only the name-to-captain mapping, never a status, a pane for a named seat, or a count, and the miss count of a name lives in the monitor state file (R-STATE-038).

```yaml
schema: 1
kind: agent-fleet-hang-watch
captains:
  captain:
    - name: worker1
    - pane: "w1:p4"
```

The only writer is `fleet-monitor-policy watch add CAPTAIN ENTRY`, `watch remove CAPTAIN ENTRY`, and `watch show`, each taking `--fleet FLEET`, where `ENTRY` is a herdr name or `pane:<id>`, and which take the shared lock, write a temporary file and rename it into place, copy the old file to `hang_watch.yaml.bak-<timestamp>-<tag>`, validate the result, and keep the last `backups.keep` backups, 10 by default.
A `pane` entry has no herdr name, so the daemon looks it up in the live listing by its pane id, and its miss counter is in the seat record keyed `pane:<id>@<fleet>`.
A missing pane is flagged and dropped like a missing name, with the subject `pane:<id>`.
When the pane later has a herdr name, the daemon replaces the `pane` record with a `name` record through the writer.

## Fleet Rename Record

Traces To: R-FMT-024, R-FMT-025

The record of a fleet rename in progress, kind `agent-fleet-fleet-rename`, is the file `.fleet-rename.yaml` in the `fleets` folder.
It holds `old`, `new`, and `started_at`, and the command removes it after the last step.

## Backend Registry

Traces To: R-STATE-044, R-STATE-045, R-STATE-046, R-STATE-047, R-FMT-024

The host-wide backend registry, kind `agent-fleet-backend-registry`, keeps its keys and adds these.

- `status`: `available`, `reserved`, `away`, or `suspect`, with the behavior of [Backend Status](state-machines-agent-fleet.md#backend-status).
- `reserved_for`: a fleet name, required when `status` is `reserved` and refused otherwise.
- `away_until`: a time, required when `status` is `away` and refused otherwise.
- `suspect_since` and `last_check_at`: times, present when `status` is `suspect`.
- `consecutive_failures`: an integer, present when `status` is `suspect`.
- `set_by` and `set_at`: the address and the time of the last change of `status`, present once `status` has been changed and absent on an entry whose status was never changed (R-STATE-068).

## Policy and Fleet Configuration

Traces To: R-STATE-061, R-STATE-060, R-STATE-063, R-STATE-066, R-STATE-050, R-FMT-024

The policy, kind `agent-fleet-policy`, and the fleet configuration, kind `agent-fleet-config`, keep their keys and add the header.
The policy keeps `prompting.duty_seconds`, the period of the routine-duties wake, and adds these optional keys.

- `prompting.duty_seconds`: an integer of at least 60, in seconds, defaulting to 14400.
- `prompting.check_in_delay_bound_seconds`: the longest time that the routine-duties wake waits for an idle captain; an integer of at least 60, in seconds, defaulting to the value of `prompting.duty_seconds`.
- `backend_check`: a mapping with `every_seconds`, an integer of at least 60 defaulting to 900, and `limit_seconds`, an integer of at least 1 defaulting to 60.

The policy command is the one validating writer, and its three validation points do not change.
