---
name: work-log
description: Keep an append-only log of what was done and learned, one YAML file per day. Use this skill when work needs a record of what happened, such as a finished unit, a result, a finding, or a hand-off, written, appended to, or read.
---

# Work Log

Record what already happened.
Send questions to `decision-log` and work still to do to `task-management`.

## Rules

- Change the log only with `scripts/work_log.py`; never edit its files.
- Add an entry when the thing happens: `add "TITLE" --type done|progress|finding|handoff|note`.
- Use `add-history DATE` only to backfill what a past day's log is missing; use `add` for what happens now.
- Add to an entry, or correct it, with `append ID --text TEXT`.
- Never run `delete` without the user's explicit approval for that one delete; it is permanent.
- Never run `timezone NAME --force` without the user's explicit approval; it moves every future day boundary.
- In a fleet, pass `--fleet` or set `WORK_LOG_FLEET=1`, so a missing work root is an error.

## Using the Tool

- Cite an entry as `<date>:<number>`, such as `2026-01-31:3`; a bare number is in today's file.
- Read entries with `list`, `show ID`, and `export`.
- For the switches of a command, run `scripts/work_log.py COMMAND --help`.
- When a zone is missing from `assets/timezone-codes.yaml`, run `scripts/refresh_timezone_codes.py PATH` on `common/bcp47/timezone.xml` of a newer CLDR release, with its `common/dtd/` folder in place.
