# Work Log

## Overview

The `work-log` skill, `work_log.py` over `work_log_lib/` plus `refresh_timezone_codes.py`, keeps a stable, append-only record of what was done and learned, one file per day.
It mirrors the [decision log](decision-log.md) wherever the concern is the same (locking, repair, output, idempotency keys, exit codes) and uses the [shared library](agent-fleet-lib.md).
Each section starts with `Traces To:`, which cites ids from the [requirements](../requirements/requirements.md).

## Purpose and Fleet Use

Traces To: R-WL-001

An entry states a fact at a point in time (a unit started or finished, a result and its evidence, a hand-off, a finding, a problem and what was done) and changes only by a later append.
Questions go to the decision log, work still to do goes to the task board, and an entry may cite either but never replaces it.
The log holds past work, never live state (it is not a status mirror).
Captains and workers add an entry when a unit starts, lands, or is handed off, citing the task and commits, and append as it changes; the envoy pulls status with `list --from` so no agent sends routine status.

## Storage

Traces To: R-WL-002, R-WL-003

- One YAML file per day, `<root>/YYYY-MM-<code>/YYYY-MM-DD.yaml`, dated in the root's time zone, with `<code>` the lowercase zone code.
  The tool creates folders and files, picks today's file, and never takes a file name; only `add-history` names a date.
- The root is `--root PATH`, else `WORK_LOG_ROOT`, else `work_log.root` in the fleet configuration (absolute or starting `~/`, else `invalid_work_root`, exit 1), else `{root}/_data/worklog/` inside a fleet work root, else `work-log/` under `$XDG_DATA_HOME`.
  A root set by flag, variable, or key is a root override.
  `--fleet` or a non-empty `WORK_LOG_FLEET` is strict mode: with no work root and no override a command refuses `no_work_root` (exit 1).
- Day file: kind `agent-fleet-work-log-day`, `meta` (`created`, `updated`, `last_entry`, an id counter from 0) and `entries`, oldest first.
  The file stores neither its date (its name) nor its zone (its folder suffix, Q-WLTZ); `meta.id` and `meta.timezone` are removed.
  A valid header that still holds them is a damaged file: `file_invalid`, exit 16.
  Timestamps carry the root zone's offset at that moment (`2026-12-17T09:30:00-05:00`), never `Z`; `created` and each `at` come from the tool's clock and never decrease.
- Validation: unique `id`, `last_entry` at least the highest id, a folder suffix that is a code in the zone table, a file name matching its folder's month, and timestamp order.

## Time Zone

Traces To: R-WL-004

- The root has one IANA zone, never an offset, in `<root>/work-log.yaml` (kind `agent-fleet-work-log-root`: `meta.created`, `meta.updated`, `timezone`), created with the first log from `TZ` or `/etc/localtime`; with no IANA name found `add` refuses `timezone_unknown` and writes nothing.
  "Today" is the current date in that zone.
- `timezone` prints the root file path, `timezone` (null before the first entry), and `host_timezone`.
  `timezone NAME --force` is the only change to the zone: it checks the name, keeps `meta.created`, sets `meta.updated`, and prints `old_timezone` and `timezone`.
  A name matching a table entry ignoring case is read as that entry with a note; the same zone changes nothing and needs no `--force`; with no root file and no day file, `timezone NAME` creates the root without `--force`.
  Without `--force` it refuses `force_required` (exit 17) and names the corrected command.
  An unreadable root file is copied to the temporary folder before replacement.
  The skill requires the user's explicit approval first, since it moves every future day boundary.
- Existing folders and files are never renamed.
  After a change, new month folders get the new suffix and a date can have a file in each zone's folder.
- Zone codes are Unicode CLDR BCP 47 time zone IDs (`usnyc` for `America/New_York`), lowercase letters and digits only, derived from the IANA name and never stored alone.
  `assets/timezone-codes.yaml` holds `cldr_version`, `zones` (every IANA name and alias to its code), and `canonical` (each code to its one IANA name); the shipped table is CLDR 49.
  `refresh_timezone_codes.py PATH` regenerates it offline from a local CLDR `bcp47/timezone.xml` (version from a `cldrVersion` element or the release's `ldmlBCP47.dtd` beside `common/bcp47/`; a name with two codes, no types, or no version stops with an error record and writes nothing; a type without `alias` adds no key; a table code outside lowercase letters and digits is refused).
  A zone not in the table is `timezone_unknown`; the tool never guesses a code.
- Reading by date looks in every `YYYY-MM-*` folder; a range lists month folders once.
  Two files for one date are both read, ordered by `created`, each entry showing its `timezone`.
  A citation `<date>:<number>` matching several is an error listing the full form `<date>@<code>:<number>` (always accepted); `list` prints the full form for such dates; `append` goes to the entry's own file; `--date DATE@<code>` selects one file (`delete --log` of a multi-file date needs it).
- Root repair: with day files and no readable root file, the tool takes the newest day file's folder code, writes the root with that code's `canonical` zone, and reports a `created` note (`file`, `to` the zone, `from` the day file); no known code is `timezone_unknown`; a root file naming an unknown zone is an error, never guessed.
  A read command repairs in memory with a `would_create` note; a reader with neither file dates "today" in the host zone and writes nothing.

## Entry

Traces To: R-WL-005, R-WL-006

Keys in order: `id` (positive integer, `meta.last_entry + 1`, restarting at 1 each day, cited `<date>:<number>`; a bare number means today), `key`, `type` (`done`, `progress`, `finding`, `handoff`, `note`; never `kind`), `title`, `body` (set once), `agent` (`name@fleet`, inferred from the agent home, else `--agent` or omitted), `task`, `repos`, `refs` (typed references), `created`, `historical`, `recorded_at` (present exactly when `historical` is), `appends`.
An append is `{at, by (name@fleet), type? (result, landed, note), text}`.
Nothing but `append` changes an existing entry; there is no edit or tombstone.
A wrong entry is corrected by an append or a new entry that cites it.
Any agent may append, with `by` recording who.

## Commands

Traces To: R-WL-007, R-WL-008

All commands take `--root`, `--config`, `--fleet`; there is no `init`.

- `add TITLE --type TYPE [--body] [--task] [--repo NAME ...] [--ref REF ...] [--key] [--agent]` adds to today's file and prints the citation and `created: true`, or `created: false` with the existing citation for a repeated key or an entry in today's file with no key and equal `type`, `title`, `body`, `agent`, `task`, `repos`, `refs`.
- `add-history DATE TITLE --type TYPE [--time HH:MM] [...]` (`DATE` and `--time` are read after stripping surrounding whitespace) takes every `add` switch and backfills a past day (backfill only; the help says so).
  `DATE` is `YYYY-MM-DD` (other text is a usage error); a date after today in the root zone is `date_in_future`; the entry goes into the file of `DATE` in the current zone's folder (created if absent), after existing entries with the next number; `created` is `DATE` at `--time` (24-hour, root zone) or midnight; `historical: true` and `recorded_at` now; a repeated-request match is only another historical entry.
- `append ID --text TEXT [--type] [--agent]` adds to the entry's own file with the current time and prints the citation and `at`; `by` is `--agent` or the inferred agent, else a usage error; an append earlier than the last time is an error writing nothing.
- `list` (default today; `--date`, or `--from DATE --to DATE` inclusive, `today` and `yesterday` accepted; `--from` alone ends today with a `defaulted` note; `--to` alone or `--date` with either is a usage error; a day with no file adds nothing): citation, `type`, `title`, `agent`, `task`, `created`, `changed_at`, appends as a count, `timezone`, and `historical` and `recorded_at` when historical.
  Filters `--agent`, `--task`, `--repo`, `--type`, `--append-type`, `--search` (the shared matcher), `--limit N` (newest).
- `show ID [--date]`, and `export [--format markdown] [--date | --from --to] [filters]` (Markdown lists, one heading per entry, a `Historical: recorded <recorded_at>` line when historical).
- `delete ID [ID ...] --force` removes entries; `delete --log [--date] --force` removes one day's file (today's, under its lock, without `--date`) but keeps its lock file and month folder; it leaves `last_entry` unchanged; an unknown ID deletes nothing.
  Without `--force` it refuses `force_required` (exit 17, `approval_required`) with the corrected command, to run only after the user approves; the tool never adds `--force` itself (the one exception to fixing clear intent).
- `timezone [NAME --force]` as above.
- Synonyms: `--dir` is `--root`; for `add`, `add-history`, `append`, `--kind` is `--type` (and for `list` `--append-kind` is `--append-type`); for `append`, `--message` and `--note` are `--text`; for `list` and `export`, `--query` is `--search`, `--since` is `--from`, `--until` is `--to`, `--day` is `--date`; for `show` and `delete`, `--day` is `--date`.
  Free-text switches: the title, `--body`, `--text`.
  `--to` defaults to today in the root zone when `--from` is given; `agent` and `by` default from the agent home.
- Output is one YAML document: one day prints `file` and `log` (the date), several days print `files`; `export` prints Markdown.

## Skill Instructions

Traces To: R-WL-009

`skills/work-log/SKILL.md` says, in plain prose:

- Change the log only with the tool; never edit the file by hand or with another tool.
- Record what happened as an entry when it happens, and add to an entry with `append` rather than rewriting it.
- Use `add-history DATE` only to backfill what a past day's log is missing; use `add` for what happens now (Q-WL-3).
- Send questions to the decision log and work to do to the task board.
- Never run `delete`, with or without `--force`, without the user's explicit approval for that delete in the same conversation; the approval names the entries or the log and covers only that delete.
- Never run `timezone NAME --force` without the user's explicit approval.

The approval rule is kept by the agent; `--force` is the only mechanical gate.
