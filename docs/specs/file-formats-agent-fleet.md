# Agent Fleet Files

## Overview

This document specifies the on-disk formats of the files that the `agent-fleet` skill maintains.
It applies the rules of [File Formats](file-formats.md) and meets the [On-Disk Format Requirements](../requirements/on-disk-format-requirements.md).
Each file begins with the `schema` and `kind` fields of the [header](file-formats.md#header), and every time is in the [stored time form](file-formats.md#time-forms).

## Monitor State File

Traces To: R-STATE-039, R-STATE-040, R-STATE-012, R-STATE-013, R-STATE-027, R-STATE-030, R-STATE-037, R-STATE-038, R-STATE-057, R-FMT-009, R-FMT-024

The fleet monitor's state file is `state.yaml`, kind `agent-fleet-monitor-state`, in the fleet's state folder.
Its schema lists every key, and the monitor checks the file against it on load and before every write.
Every key has a reader recorded beside the schema, and a key with no reader is refused by the schema test.
Only the monitor and the commands named below write the file, and each write is under the file's lock.
The file holds explicit states and no flag that only makes sense with another flag.

The top-level keys are these.

- `meta`: `created` and `updated`.
- `heartbeat`: `at`, the time of the last completed tick, and `next_tick_due`.
- `daemon`: `state` (see [Daemon Health](state-machines-agent-fleet.md#daemon-health)), `backoff_seconds`, and `since`.
- `seats`: a map from `name@fleet` to the seat record below.
- `captains`: a map from a captain's name to the captain record below.
- `checks`: the no-idle checks, a map from `<scope>:<subject>` to the check record of [Captain No-Idle Check](state-machines-agent-fleet.md#captain-no-idle-check).
- `wakes`: the uncertain wakes, a map from wake id to the record of [Uncertain Wake](state-machines-agent-fleet.md#uncertain-wake).
- `episodes`: the groups `hung_pane` and `missing_captain`, each a map from a name to the episode record of [Episodes](state-machines-agent-fleet.md#episodes).
- `degraded`: the active degraded conditions, a map from `<component>.<condition>` to its record.
- `notifications`: a map from a notification key to its record.
- `grants`: a map from a grant id to `status`, per [Grants](state-machines.md#grants).

The seat record holds the state of one watched seat (R-STATE-012) and the data that a state needs beside it (R-STATE-008).

- `state`, `blocked_cause`, and `unknown_cause`, per [Seat State](state-machines.md#seat-state).
- `herdr_status`: the raw herdr status string, kept only when it was outside the known list.
- `output_hash` and `since`: the hash of the seat's output and the time it was first seen.
- `pane` and `kind`: the seat's herdr pane id and its TUI kind.
- `anchor`: `server_instance`, `pane_id`, `terminal_id`, `kind`, `cwd`, and `session`, the seat's identity for restoring its name.
- `session`: `state` (`known`, `pending`, or `unknown`) and `id`, the agent's last session id.
  This is the only stored record of an agent's session (R-STATE-057).
- `watch`: `state` and `misses`, the one stored miss counter of the name (R-STATE-038).

The captain record holds the state of one captain the monitor wakes (R-STATE-013).

- `state`: the result of the last tick, one of the [wake cycle](state-machines-agent-fleet.md#captain-wake-cycle) results.
- `backoff`, `pacing`, `hold`, and `dispatch`, as [Per-Captain Wake Record](state-machines-agent-fleet.md#per-captain-wake-record) lists.
- `backlog`: `state` and `last_wake_at`.
- `cadence`: `duty_at` and `hang_at`, the times of the last delivered duty and hang wakes.
- `stuck`: `state`, `draft_hash`, `ticks`, and `card_key`.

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
    kind: claude
    session:
      state: known
      id: 0f3c9a52
    watch:
      state: watched
      misses: 0
captains:
  captain:
    state: delivered
    backlog:
      state: idle
      last_wake_at: 2026-12-27T11:04:05-05:00
checks: {}
wakes: {}
episodes:
  hung_pane: {}
  missing_captain: {}
degraded: {}
notifications: {}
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
The closed list is the data file `skills/agent-fleet/assets/event-names.yaml`, with each event's required and optional `data` keys and their types, and it is published here as the names below.

The event names are these.

- Budget: `meter`, `grant_add`, `grant_remove`, `grant_start`, `notional_start`, `burn`, `window_end`, `day_end`, `budget_end`, and `budget_override`.
- Backends: `backend_add`, `backend_set`, `backend_unset`, `backend_remove`, `backend_limit_set`, `backend_limit_move`, `backend_limit_remove`, and `over_allocation`.
- Agents and seats: `agent_launch`, `agent_relaunch`, `agent_stop`, `seat_new`, `seat_gone`, `watch_miss`, `watch_drop`, and `watch_drop_failed`.
- Wakes and checks: `miss`, `checked`, `outcome`, `review_wake`, `review_retry`, and `ack`.
- Health and notices: `degraded`, `recovered`, `notify`, `delivery`, `alert_opened`, `alert_closed`, and `note`.

The list is the initial closed list, and [Open Questions](open-questions.md) asks that it be checked against every line family that the code writes today.

The detail of an entry is free text and no tool reads a value from it.
A reader that needs a value reads `data`.

An agent may add a `note` event, whose only content is its `detail`, and no tool reads meaning from a note (R-FMT-030).
A captain's acknowledgement of a wake is an `ack` event with `data.wake_id`, `data.outcome` from the closed list `read`, `acting`, `deferred`, and `declined`, and an optional `detail` (R-FMT-031).
The `ack` and `outcome` commands of the event-log tool also set the wake or check state in the monitor state file, so no tool reads these events back to learn a state (see [Uncertain Wake](state-machines-agent-fleet.md#uncertain-wake)).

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

## Wake Log

Traces To: R-FMT-005, R-FMT-006, R-OUT-009, R-FMT-024

The wake log, `wake_log.yaml`, kind `agent-fleet-wake-log`, holds one entry for each captain assessment, appended in time order under an `entries` list.
An entry holds `at`, `captain`, `decision` (`wake`, `skip`, or `error`), and `result`, the tick result.
For a skip or an error, it holds `reason`, a record of `code`, `subject`, and `detail`, and when a remedy exists it holds `remedy`, a separate record of `code` and `command`.
It also holds `reasons`, `warnings`, and `alarm`, as records (P-01), and a `send` record with `wake_id`, `outcome`, `reason`, `exit_code`, `retryable`, and `stop`, and `focused` for information only.
The codes and record shapes are in [Skip Codes](state-machines-agent-fleet.md#skip-codes) and [Wake Log Warnings and Alarms](state-machines-agent-fleet.md#wake-log-warnings-and-alarms).
Every other field keeps its name and meaning.

## Alert File

Traces To: R-STATE-001, R-FMT-024

An operator alert is one YAML file in the operator's inbox, kind `agent-fleet-alert` (P-04).
It replaces the old header line, the appended trailer line, and the file name suffix.

- `id`: an opaque id, which is also the file stem, with a compact time.
- `key`: the episode's key, which is a stored field and is never read back from the file name.
- `class`: the episode class, set when the alert opens.
- `state`: `open`, `closed`, or `damaged` as [Operator Alert](state-machines-agent-fleet.md#operator-alert) defines, where `damaged` is only ever read and never written.
- `opened_at` and `closed_at`: the times, with `closed_at` null while open.
- `from` and `to`: addresses.
- `text`: the alert's text for people.

## Inbox Files

Traces To: R-FMT-010, R-FMT-011, R-FMT-012, R-FMT-013, R-FMT-032, R-FMT-035, R-FMT-024, R-STATE-031

Every inbox file is front matter and a body.
A file's kind is in its front matter, so no file is classified by its name or by sniffing.

A message, kind `agent-fleet-message`, has these front matter fields in order: `schema`, `kind`, `id`, `from`, `to`, `sent`, `subject`, `in_reply_to`, and `pane`.

- `id`: unique within the fleet, built as the compact local time, the sender's name, and the recipient's name, joined with hyphens, with `-<n>` after a clash.
  It is also the file stem, so the file is `<id>.md`.
- `from` and `to`: `name@fleet` addresses, with the forms of [Addresses and Identities](file-formats.md#addresses-and-identities).
- `sent`: the send time.
- `subject`: omitted when none is given.
- `in_reply_to`: the id of the message this answers, when it answers one.
- `pane`: the sender's herdr pane, when known.

A message is never changed after it is written, and its read state is the folder that holds it, `read/` for read and the inbox top for unread (R-FMT-013).
A wake file, kind `agent-fleet-wake`, has `schema`, `kind`, `id` (the wake id), `from`, `to`, `sent`, `expires`, `reasons` (a list of `code` and `subject` records), and `state`.
The wake id is the file stem, and `state` is one of the wake file states of [Wake File](state-machines-agent-fleet.md#wake-file) (P-05).
The body of a wake file is the wake text and may stay free text.
An example message:

```yaml
---
schema: 1
kind: agent-fleet-message
id: 20261227T150405-0500-captain-worker1
from: captain@demo
to: worker1@demo
sent: 2026-12-27T15:04:05-05:00
subject: Review needed
---
Please review the change on the branch and reply when done.
```

## Budget Watch File

Traces To: R-FMT-024, R-OUT-012, R-STATE-040

The budget watch file, kind `agent-fleet-budget-watch`, keeps its keys and changes these values.

- A candidate window is `window: {start, resets}`, two fields, in place of the string `<start>|<resets_at>` (P-09).
- A degraded key is `degraded: {component, condition}`, two fields, in place of `<component>: <what>` (P-09).
- A delivery outcome of an alert is a record of `recipient`, `outcome`, and `exit_code`, with `outcome` from the closed list of [Budget Reading and Alert](state-machines-agent-fleet.md#budget-reading-and-alert) (P-11).
- An alert's delivery progression is `state` and `steps_done`, in place of the booleans `complete`, `logged`, and `inbox`.
- A recipient list is a list of records, and an empty list is `[]` and never the word `nobody`.

## Backend Registry

Traces To: R-STATE-044, R-STATE-045, R-STATE-046, R-STATE-047, R-FMT-024

The host-wide backend registry, kind `agent-fleet-backend-registry`, keeps its keys and adds these.

- `status`: `available`, `reserved`, `away`, or `suspect`, with the behavior of [Backend Status](state-machines-agent-fleet.md#backend-status).
- `reserved_for`: a fleet name, required when `status` is `reserved` and refused otherwise.
- `away_until`: a time, required when `status` is `away` and refused otherwise.
- `suspect_since` and `last_check_at`: times, present when `status` is `suspect`.

## Policy and Fleet Configuration

Traces To: R-STATE-061, R-STATE-060, R-STATE-063, R-STATE-050, R-FMT-024

The policy, kind `agent-fleet-policy`, and the fleet configuration, kind `agent-fleet-config`, keep their keys and add the header.
The policy adds two optional keys under `prompting`.

- `wake_cadence`: `daily`, `hourly`, or `every-4-hours`, defaulting to `every-4-hours`.
- `backlog_review_period_seconds`: an integer of at least 60, defaulting to the cadence's seconds.

The key names are the specification's choice and are listed in [Open Questions](open-questions.md).
The policy command is the one validating writer, and its three validation points do not change.
