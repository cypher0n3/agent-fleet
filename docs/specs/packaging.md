# Packaging and Shared Code Loading

## Overview

This specification says how the repository is laid out, how the six skills install, how a tool finds the shared skill `agent-fleet-lib` and its sibling skills, and how the quality gate keeps that mechanism honest.
It meets the [Packaging and Install Requirements](../requirements/packaging-requirements.md) and the [Implementation Requirements](../requirements/implementation-requirements.md).
Terms are defined in the [requirements index](../requirements/README.md#terms).

## Repository Layout

Traces To: R-PKG-001, R-PKG-006, R-PKG-009, R-IMPL-002

The repository holds six skill folders under `skills/`, one folder per skill, each with a `SKILL.md`.

- `skills/agent-fleet-lib/`: the shared skill.
  Its `scripts/` folder holds the shared Python packages, and its `assets/` folder holds the shared data files, the exit-code table and the closed lists among them.
- `skills/agent-fleet/`: the fleet monitor, mail, kickoff, backends, budget, and setup tools.
- `skills/herdr/`: the safe-send tool.
- `skills/decision-log/`: the decision log tool.
- `skills/work-log/`: the work log tool.
- `skills/task-management/`: the task tool.

The remaining top-level folders are `docs/requirements/`, `docs/specs/`, and `tests/`.
Each skill keeps its scripts under `scripts/`, its references under `references/`, and its data files and schemas under `assets/`.
The skill names, the script names, the command names, and the switch names stay as they are today, so agent instructions and service units that call them keep working.
No folder holds a compiled binary, and no tool needs a build step.

## Install Through One Source Entry

Traces To: R-PKG-002, R-PKG-003

The external-skills installer of the host skills collection links each folder that holds a `SKILL.md` into the host's `skills/` folder.
One git source entry that names this repository's address therefore installs all six skills side by side, including `agent-fleet-lib`.
The host skills collection owns the source entry, the installer, and the update of the clone.
This repository holds no installer, no sync check, and no host-specific configuration.
Installing all the skills together this way is the documented, supported setup, and a split install, with some skills in another skills root, still works through the two-root lookup of [Locating Sibling Skills](#locating-sibling-skills) (Q-LOAD).

## Locating Sibling Skills

Traces To: R-PKG-005, R-PKG-003, R-PKG-007

Every tool is a script in some skill's `scripts/` folder.
A tool locates the shared skill and the sibling skills it needs from its own file location, never from a fixed path under a home folder.

The skills root is the folder that holds the tool's own skill folder.
A skill folder is found at `<skills root>/<skill name>`, and it counts as present only when it holds a `SKILL.md`.

The tool's first lines, the entry bootstrap, run before any shared import and do these steps in order.

1. Take the tool's own absolute file path without resolving symbolic links, and derive the skills root from it.
2. Look for `agent-fleet-lib/SKILL.md` under that skills root.
3. When it is absent, derive the skills root again from the tool's file path with symbolic links resolved, and look there.
   This covers an installer that links skill folders one by one and an installer that links the whole folder.
4. When it is found, put `<skills root>/agent-fleet-lib/scripts` first on the module search path.
5. When both roots lack it, exit with the missing-skill error below.

The shared module `skill_loader` in `agent-fleet-lib` then offers one function, `require_skill(name)`.
It returns the sibling skill's `scripts` folder after putting it on the module search path, using the same two-root lookup.
A tool calls it once for each other skill it needs, such as the send tool of `herdr`, the `decision-log` modules, or the `task-management` modules, before it imports from that skill.

### Missing Skill Error

Traces To: R-PKG-007, R-OUT-008

A missing sibling skill, reported by the library's loader (`require_skill`), fails with exit code `13` and the error record of the [output contracts](output-contracts.md#error-records), with these fields.

- `code`: `skill_missing`.
- `subject`: the name of the missing skill.
- `remedy`: the instruction to install the whole suite from this repository's git address through the host skills collection's external source entry.
- `candidates`: the skills roots that were searched.

The fields above are the loader's record.
The bootstrap cannot import the shared record writer before the shared skill is found, so for a missing `agent-fleet-lib` it prints a smaller record as one small YAML document written by hand, using the standard library only, and exits; the exception is below.
The block is plain, readable code.
When the shared skill is found, the loader in the library reports every other error.
The one error the block reports itself is the missing library: its record holds `code: skill_missing`, a `message` that names `agent-fleet-lib` and says to install the agent-fleet skills with dotagents (see the agent-fleet README), `subject`, and `retryable: false`, with exit code `13`.
It leaves out `remedy`, `candidates`, and the terminal line.
The duplicate-code check of the gate skips the marked generated block and nothing else, through the pylint plugin `tools/pylint_skip_bootstrap.py` loaded by `.pylintrc` (owner ruling OQ-LINT-2), so a duplicate anywhere else is still reported and no inline disable exists.

## One Source Copy of Shared Code

Traces To: R-PKG-004

Every shared module has one source copy, in `skills/agent-fleet-lib/scripts/`.
No other skill holds a copy of a shared module, and no skill imports a shared module from another skill's `scripts/` folder.

The entry bootstrap is the one block of code that must exist in every tool, because it runs before the shared skill can be imported.
Its source copy is `skills/agent-fleet-lib/assets/entry_bootstrap.py`.
Each tool holds a generated copy between a begin line and an end line of marker comments, and a generator script in `agent-fleet-lib` rewrites those blocks from the source copy.
The gate regenerates the blocks and fails when any block differs from the source copy, as [The Gate](#the-gate) lists.

## Python and Platform

Traces To: R-IMPL-001, R-IMPL-003, R-IMPL-005

Every tool runs on Python 3.11 or newer on Linux and macOS, with the standard library alone.
No tool declares a third-party runtime dependency.
Test and lint tools run only in the gate, not at run time.
The tools use no Windows-only or POSIX-only path, so the gate does not run on Windows, and no code carries a Windows branch.

The tests run with no network access and without a running herdr server.
A test that needs herdr uses a fake of the herdr command line, and no test may use the network.

## The Gate

Traces To: R-IMPL-004, R-IMPL-005, R-IMPL-006, R-IMPL-007, R-IMPL-008, R-PKG-004, R-PKG-008, R-PKG-010, R-PKG-011, R-STATE-007

`just ci` is the one gate, and the hosted checks run exactly that recipe.
It runs these checks in order and stops at the first failure.

1. Formatting and the configured linters, with a scan that fails on any suppression comment.
2. Markdown lint of every document, and link validation.
3. The generated-block check for the entry bootstrap.
4. The private-detail scan over every tracked file.
   Committed patterns catch a home-folder path with a user name, such as `/home/<name>/` or `/Users/<name>/`.
   Patterns for a private repository name, a real agent name, a host name, and a real fleet name are never committed, since they would be the private detail itself.
   Locally, the scan reads them from `${XDG_CONFIG_HOME:-~/.config}/agent-fleet/private-patterns.txt`, one regular expression per line.
   When that file exists the gate scans with it, and when it does not the gate prints a visible `skipped: no pattern file` note and goes on.
   In hosted checks, an Actions secret holds the same patterns and the workflow runs the full scan.
   Both places also run the generic home-path and user-name scan, and a pattern is never printed.
5. The published-table check: for each state machine, each closed list, and the exit-code table, the specification's published table and the code's table must be equal (see [State Machines](state-machines.md#published-tables-and-their-test)).
6. The traceability check: every requirement id in `docs/requirements/` appears in at least one `Traces To:` line of a specification, and at least one test cites it by id.
7. The unit and acceptance tests, on Python 3.11 and on the latest Python release, with line and branch coverage measured over all skill code.
8. The coverage bar: the gate fails when line or branch coverage of the suite's code falls below 100 percent.

The repository contains no sync check.
The skills-sync check lives in the host skills collection, where it reports how far the collection's own checkout and each git external source clone, this repository's included, are behind.

## Open Items

Traces To: R-PKG-002, R-PKG-008

[Open Questions](open-questions.md) lists the packaging decisions that are not settled.
