# Work Log Files

## Overview

This document specifies the on-disk formats of the work log kept by the `work-log` skill.
It applies the rules of [File Formats](file-formats.md) and meets the [On-Disk Format Requirements](../requirements/on-disk-format-requirements.md).
The work log has no state machine.
Its location rules, commands, zone codes, and historical entries stay as the carried work log specification has them.

## Root File

Traces To: R-FMT-025, R-FMT-015, R-FMT-022, R-FMT-024

The root file `<work log root>/work-log.yaml` is kind `agent-fleet-work-log-root`, with `schema`, `kind`, `meta` (`created` and `updated`), and `timezone`, the root's IANA zone name.
Day boundaries still follow the root's zone (R-FMT-015).

## Day File

Traces To: R-FMT-023, R-FMT-022, R-FMT-021, R-FMT-025, R-FMT-014, R-FMT-015, R-FMT-024

A day file `<root>/YYYY-MM-<code>/YYYY-MM-DD.yaml` is kind `agent-fleet-work-log-day`, with these keys in order.

- `schema` and `kind`.
- `meta`: `created`, `updated`, and `last_entry`, the highest entry number assigned in this file, an id counter that starts at `0`.
- `entries`: the day's entries, oldest first.

The day file stores nothing that its name or the root file gives.
`meta.id`, which was the date in the file's name, is removed.
`meta.timezone`, which was the zone the file was written in, is removed, and the zone is derived from the folder suffix, which is the code of that zone.
The tool may store a time zone name beside an instant for display, and it does not at present, because the folder suffix gives it.
The file validation checks that the folder suffix is a code in the zone table, that `last_entry` is at least the highest entry id, and the order of the timestamps.

## Entries

Traces To: R-FMT-014, R-FMT-018, R-FMT-029, R-FMT-035

An entry keeps its carried fields in their order, with these changes.

- Every timestamp, `created`, `recorded_at`, and each append's `at`, carries the offset of the root's zone at that moment, such as `2026-12-27T09:30:00-05:00`.
  `recorded_at` is no longer written in the `Z` form.
- `agent` and each append's `by` are `name@fleet` addresses, as plain attribution (OQ-12).
- An entry's `kind` and an append's `kind` are renamed `type`, because `kind` names only a file format (OQ-11); the values are unchanged.
- `refs` is a list of typed references (see [Typed References](file-formats.md#typed-references)) in place of free strings.
- A citation `<date>:<number>` and the full form `<date>@<code>:<number>` are unchanged, and an entry id is its number in its file.
