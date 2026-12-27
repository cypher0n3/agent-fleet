---
name: agent-fleet-lib
description: Shared code for the five agent-fleet skills, loaded by their tools and never invoked directly. Use it only when changing or reading that shared code.
---

# Agent Fleet Lib

## Overview

This skill holds the code that `agent-fleet`, `herdr`, `decision-log`, `work-log`, and `task-management` share.
It is not invoked directly, and an agent never runs anything from it except `scripts/sync_bootstrap.py`.
It uses the Python standard library only, on Python 3.11 or newer.
The requirements and specifications are in the repository's `docs/` folder.

## Using It From a Tool

- Each tool carries the generated entry bootstrap block from `assets/entry_bootstrap.py`, which puts `scripts/` of this skill on the module search path from the tool's own location.
- A tool needing another skill calls `agent_fleet_lib.skill_loader.require_skill(name)` before it imports from that skill.
- Run `scripts/sync_bootstrap.py` to rewrite the block in every tool, or with `--check` to verify it.

## Modules

All modules are in the package `agent_fleet_lib` under `scripts/`.

- `skill_loader`: finds this skill and the sibling skills (R-PKG-003, R-PKG-005, R-PKG-007).
- `file_kinds`, `file_check`, `schema_lite`, `file_repair`, `envelope`: the `schema` and `kind` header, old-format refusal, the JSON Schema subset, repair of a stored file before it is refused, and load and save of YAML and NDJSON files.
- `yaml_subset`, `ndjson`, `fileio`, `locked_file`: reading, writing, atomic replacement, and per-file locks.
- `time_forms`: stored instants and the compact time in ids and file names.
- `identity`: `name@fleet` strings and identity records.
- `machine`, `machine_tables`: the state-machine framework and the tables of the machines the specification publishes.
- `records`, `errors`, `exit_codes`, `exit_help`: the output document, error and note records, the one exit-code table coded by reason, and the shared `help exit-codes` lookup.
- `input_repair`: deterministic repair of bad input (case and separator folding, the alias dictionary, key synonyms, declared defaults), with a note for each repair and a retryable refusal when none applies.
- `tolerant_cli`: the tolerant command line on top of `input_repair`: switches in any position, case-kept one-letter switches a command declares (`short`), the shared `--help`, synonyms, folded choices, an `--input` document or piped batch with the stdin wait, and batch results.
- `fleet_config`: finds the work root and the one selected fleet configuration (`--config`, `AGENT_FLEET_CONFIG`, per-user, tracked, defaults), reads it under the file envelope, and resolves paths from its layout.
- `caller`: the calling agent from the working directory, matched to the agents map, as `name@fleet` and as an identity record with `type` and `kind`.
- `text_matcher`, `long_output`: the rg-style matcher and the saved-output folder.
- `closed_lists`, `assets`: the closed lists in `assets/closed-lists.yaml`, and the shared data files.

## Data Files

- `assets/closed-lists.yaml`: the closed lists.
- `assets/exit-codes.yaml`: the one exit-code table, with a reason, meaning, and remedy for each code.
- `assets/error-codes.yaml`: each error code with its exit reason and whether a corrected call can succeed.
- `assets/aliases.yaml`: the versioned alias dictionary of input repair.
- `assets/schemas.yaml`: the current schema version of each file kind (`schemas`) and the repository-relative path of its schema file (`schema_files`); `file_kinds.schema_file(kind)` reads it.
- `assets/entry_bootstrap.py`: the source copy of the entry bootstrap.
