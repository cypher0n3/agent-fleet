# Herdr Files

## Overview

This document specifies the on-disk formats of the files that the `herdr` skill maintains.
It applies the rules of [File Formats](file-formats.md) and meets the [On-Disk Format Requirements](../requirements/on-disk-format-requirements.md).
The state machine behind the saved message is in [Herdr State Machines](state-machines-herdr.md#saved-message).

## Saved Message File

Traces To: R-FMT-027, R-FMT-016, R-FMT-017, R-STATE-014, R-STATE-021, R-FMT-024, R-FMT-032

A saved send message is a short record that only agents read, so the store is NDJSON (R-FMT-027): one file, `saved-messages.ndjson`, in the send state folder, with one JSON object on one line for each message and a `pane` field that names the target pane.
The send state folder is `$HERDR_SEND_STATE_DIR`, else `$XDG_STATE_HOME/herdr-send`, with the usual fallback.
There is no folder for a pane and no `sent/` or `dead/` folder, because the record's `state` is the only state (P-13).
A new record is appended to the file under the file's lock.
A change of a record's state rewrites the whole file through a temporary file and an atomic rename, under the same lock, so a crash leaves the old file or the new one.
The sweep removes finished records, as [Saved Message](state-machines-herdr.md#saved-message) says.
The file ends with a newline, and a tool refuses a line that is not one JSON object.

The fields of the object, with `schema` and `kind` first, are these.

- `schema`: `1`.
- `kind`: `agent-fleet-saved-message`.
- `id`: the message id, with a compact local time and `-<n>` after a clash in the same second.
- `state`: one of the [saved message states](state-machines-herdr.md#saved-message).
- `target`: the target's address, `name@fleet`.
- `pane`: the target pane id.
- `from`: the sender's address.
- `from_pane`: the sender's pane, when known.
- `text`: the message text.
- `digest`: a digest of the text and its pointer, for the 60 second repeat check.
- `created_at`: the time it was saved.
- `expires_at`: when it expires, one field in the stored time form (P-02).
  The second expiry field, `expires_ts`, is removed.
- `claimed_at`: the time of the current claim, or null.
- `sent_at`: the time it was sent, or null.
- `attempts`: the count of attempts.
- `last_refusal`: `at`, `status`, `reason` (from the refusal reasons list), and `detail`, or null.
- `dead_reason`: from the dead reasons list, present exactly when `state` is `dead_unsent` or `dead_possibly_delivered`.
- `refusal_reason`: the refusal that killed it, present only when `dead_reason` is `failed`.
- `reported_at`: the time a dead message was reported, or null.
- `tier`: the send tier.
- `tui`: the TUI profile name the caller gave with `--tui`, or null.
- `disable_working`: a boolean, true when the send ignored a `working` status.
- `raw_fallback`: a boolean, true when the caller allowed the raw send for a target with no profile.
- `ended_at`: the time the message reached `sent`, `dropped`, `dead_unsent`, or `dead_possibly_delivered`, in the stored time form, and null while it is `waiting` or `claimed`.
  `sent_at` and `ended_at` are the same time for a sent message.

`tui`, `disable_working`, `raw_fallback`, and `ended_at` are maintainer additions from the herdr build.

An example, shown wrapped for reading but stored on one line:

```json
{"schema": 1, "kind": "agent-fleet-saved-message", "id": "20261227T150405-0500", "state": "waiting",
 "target": "worker1@demo", "pane": "w1:p2", "from": "captain@demo", "text": "Please review.",
 "digest": "e3b0c442", "created_at": "2026-12-27T15:04:05-05:00", "expires_at": "2026-12-27T15:14:05-05:00",
 "claimed_at": null, "sent_at": null, "attempts": 1,
 "last_refusal": {"at": "2026-12-27T15:04:06-05:00", "status": "idle", "reason": "typed_text", "detail": ""},
 "tier": 1, "tui": null, "disable_working": false, "raw_fallback": false, "ended_at": null,
 "reported_at": null}
```

## Deliverer Log

Traces To: R-OUT-018, R-FMT-004, R-FMT-024, R-OUT-013

The deliverer log, kind `agent-fleet-deliverer-log`, is an append-only YAML file named `deliverer.yaml`, with a `records` list, one file in the send state folder for every pane (P-03), in place of the old `deliverer.log`, and each record's `pane` field says which pane it is about.
Each record holds `at`, `pane`, `event`, and `detail`.
The event is one of the [deliverer events](state-machines-herdr.md#closed-lists), and the detail is a mapping of typed values, such as `message_id` and `reason`.
A person reads the log, and no tool reads a value from it.
