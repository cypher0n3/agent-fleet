# Meta Repositories

## Overview

This specification defines how a fleet works over a meta repository: a Git repository whose children are Git submodules, holding the project's instructions, tracking, and tooling, and recording which commit of each child is current.
A fleet that does not say otherwise follows it.
A fleet with plain declared checkouts under `repos/<name>/` has no `meta` key and keeps the plain multi-repo rules of [Agent Fleet](agent-fleet.md).
The requirements are in [Requirements](../requirements/requirements.md).
The tool is `agent-fleet/scripts/fleet_meta.py`.
Roles are in [Fleet Roles](fleet-roles.md); shared rules are in [Shared Library](agent-fleet-lib.md).

## Fleet and Configuration

Traces To: R-META-001

One meta repository is one fleet in one herdr workspace; its children are the fleet's related projects.
The optional `meta` key of `fleet-config.yaml` turns this on; its field shapes are in [File Format](fleet-config.md#file-format):

- `path` (required): the meta checkout, relative to the work root; never absolute, never nested in another checkout.
- `worktree_layout`: `child-worktrees-in-meta` (default) or `siblings`.
- `pin_owner`: the agent that makes pin commits; `captain` (default) means the fleet's captain; it may name a meta agent whose `AGENTS.md` allows pin commits.
- `owner_questions` (required setup answer, no default): the folder, relative to the meta checkout, where agents leave one file per owner question; the session that records the owner's decisions drains it.
- `gates`: map from child name to the landing-gate command run in the child's worktree; default empty.

An unknown key, a layout outside the two values, or an absolute `path` is a configuration error naming the key.
The shared reader validates it, so every tool reports it the same way.

## Meta Tool

Traces To: R-META-002

`fleet_meta.py` follows the tolerant command-line rules and takes `--config` on every subcommand and derives the fleet: `inventory`, `hygiene`, `wt-add CHILD NAME BRANCH`, `evidence`, `landing`, `pin`, `check`, and `commit`.
Exit codes are the shared ones: 0 success (including `landing` `land` or `ready_to_pin`), 1 any finding or error (including `landing` `blocked`), 2 usage, 10 a refusal a corrected call or later state can clear (pin steps 1 to 4, a `wt-add` refusal, `landing` `hold`).

## Inventory

Traces To: R-META-003

The children are the `[submodule "<name>"]` entries of `<meta.path>/.gitmodules`; the name is the last component of the path, and two children ending the same are a configuration error naming both.
The inventory is read live, never stored.
`inventory` prints `items` of `name`, `path`, `initialized`, and `target_branch` (the entry's `branch`, else `main`); an uninitialized child stops the tools that need it with a pointer to the `sync` recipe.
When the child has an `origin`, the tools fetch it, naming an explicit refspec after `--` so a `.gitmodules` branch value can never become a git option, and use `origin/<branch>` as the tip.
A `branch` starting with `-` or rejected by `git check-ref-format --branch` is refused with `invalid_branch` (exit 1) before any git call.
A task's `repos` may name the meta repository; every other name must be a child.

## Landing and Pin Order

Traces To: R-META-004, R-META-005

For each child of a unit, in the unit's `repos` order (the landing order, with the reason noted on the task when not obvious):

1. The worker commits in a child worktree and reports the commit.
2. The captain runs the child's gate in that worktree, with the meta-level checks of Checks on Worktrees; a failure sends the unit back.
3. The commit lands on the child's target branch by that child's rules (normally a reviewed merge).
4. The captain confirms the commit is reachable from the target tip.

The captain then makes one pin commit, in the meta checkout under the meta lock, once every child has finished.
The pin changes only submodule pointers; a tracking note lands in its own commit before or after, never inside it.
Children commit before the meta repository.
A unit touching only meta files has no children and no pin.
Hold every child until all are green; then land them one at a time in order, each rebased or re-gated only as its own repository requires.
If child N lands and child N+1 then fails: make no pin; keep the task `in_progress` with `blocked` set and a note naming the landed and failed children; file a decision card and tell the owner; never revert or force-push (recovery is a fix-forward commit until it lands, then one pin; a revert needs an owner ruling).
`landing --unit ID` is read-only and prints `landing` with `result`, `next`, `children`, and `detail`.

- Child states from the latest gate evidence: `landed` (commit reachable from the target tip), `green` (passing, not landed), `red` (failing, or passing evidence the pin would refuse for another reason, such as a gate command that is not `meta.gates[child]` or a child with no gate; that entry carries a `problem` saying why), `pending` (none).
- `hold` (some child red or pending, none landed; exit 10), `land` with `next` the first unlanded child (exit 0), `ready_to_pin` (all landed; a unit with no children says so and the pin refuses it), and `blocked` (a child landed and another is red; exit 1; its `detail` names the landed and the failed children, for the captain to set `blocked` and file a decision card).

## Pin Tool

Traces To: R-META-006, R-META-007

`fleet_meta.py pin --unit ID [--child NAME=SHA ...] [--dry-run]`, an ordered decision:

1. Refuse `not_pin_owner` unless the caller is `pin_owner`: `HERDR_PANE_ID` unset is the operator; otherwise the live seat on that pane must be `pin_owner` (`captain` means the entry with `role: captain`, else the `role: admiral` entry); the live seat is the one `herdr agent list` reports for that pane; an `<agent>@<fleet>` seat must name this fleet, and a fleet suffix with no fleet name configured is refused.
2. Read the unit; each `repos` name (skipping the meta repository) must be a child; the SHA is the target tip after a fetch, or the given one.
3. Each SHA must be reachable from the child's target branch, and the unit must hold gate evidence for exactly that SHA.
4. The meta checkout must be on `main`, clean, with nothing staged (submodule pointers count even with `ignore = all`).
5. Stage only the changed pointers and stop if any other path is in the index.
6. Commit with subject `pin: <child>[, <child>] for <unit title>`, one body line per child (`<child> <short sha> <child commit subject>`), and a last line `unit: <task-id>`; never a trailer.
7. Print `result` with the commit, children and SHAs, and `outcome` `pinned` (`would_pin` for a dry run).

A refusal in steps 1 to 4 is an error whose `code` names the step; exit 10 when a later state can clear it.
A failed commit unstages the pointers and reports a failed unstage.
Steps 4 to 6 run under the meta lock.

## Gate Evidence

Traces To: R-META-008

Each child commit needs one of two notes recorded on the unit's task, and the pin checks the note's commit equals the pinned SHA (a different commit is refused, naming the child and both commits):

- Gate run: `child`, `commit`, `command` (must equal `meta.gates[child]`), `exit_status` (0), and `at`.
- Passing request: `child`, `commit`, `request` (the pull or merge request address), `passed: true`, and `at`; the tool does not query the forge, so the captain checks the request before recording it.

`fleet_meta.py evidence --unit ID --child NAME --commit SHA (--gate-command CMD --exit-status N | --request URL)` appends to the task's `gate_evidence` list in the board (the policy's `work.todos`, else `<work root>/<agent root>/_data/todos.yaml`) under the board lock and through the checked writer; the pin reads the latest entry per child.
A child with no `gates` entry stops a pin that needs a gate entry (an error naming the child); `check` lists it as a warning otherwise.

## Checks on Worktrees

Traces To: R-META-009

An allowed worktree of a child is checked as content like its main checkout.
`check --command CMD ...` runs each command without a shell and with no input, within a time limit (600 seconds by default, set by `--timeout` or per entry), once per root (the meta checkout, each child's main checkout, each allowed worktree) with that root as working directory and `{root}` in the command replaced by the root's path, reports each result as a record with `child`, `path`, and `branch`, records each failing or timed-out command, and never lets one failure stop another.
A flagged or nested worktree is reported by hygiene and not checked.
A check that globs the meta checkout skips `<child>_worktrees/`.
The pin step 3 and the landing gate read these results.
Every meta recipe runs all its checks, keeps going after a failure, and reports every error at its end.
The result is the shared check document with `checks`, `warnings`, and `summary` last; `summary` holds `errors`, `checks`, and `error_lines`, and each error is a record in `checks` with `name`, `status`, and `output_tail`.
Warnings print before the errors, never count, and never change the exit status.
The exit status is 0 with no errors and 1 (`general_error`) with any, so a recipe with errors cannot report success; a usage error of the runner is 2.
`--text` prints the errors in order and then one last line `Summary: <errors> errors in <checks> checks; <lines> error lines above`, generated from the document, whose words are always plural (a clean run prints `Summary: 0 errors in 0 checks; 0 error lines above`).
`<checks>` counts the distinct checks that reported an error, an error with no check name counting under `(unnamed)`; `<lines>` counts the lines printed for errors, so `tail -n <lines + 1>` shows every error and the last line; an error prints its first line as `error: [<check>] <text>` and each further line indented by two spaces.
The library is the standard-library package `agent-fleet-lib/scripts/check_report/`, laid out and tested like `cli_tolerance`: `Collector` with `error(message, check="")`, `warning(message)`, an `error_lines` count, and `finish()`, which prints the warnings, each error line once, and the summary and returns the exit status, and `run_command`, which runs one command and records its failure; a Python check that raises is recorded as a failure by `run_check` and does not end the run.
Tooling the meta repository writes in other languages prints the same summary line.

## Worktree Layout

Traces To: R-META-010

The meta repository has no worktrees and no branch but `main`.

- `child-worktrees-in-meta`: a child's worktrees live in `<meta checkout>/<child>_worktrees/<agent>-<unit>` (lowercase), listed in the meta `.gitignore`; none inside the child submodule.
- `siblings`: `../<child>_wt-<agent>-<unit>`; none inside the meta checkout.

`wt-add CHILD NAME BRANCH` (the `wt-add` recipe) creates the worktree (and the branch from the child's `HEAD` when new), refusing, with exit 1, an existing path, an uninitialized child, a path the layout does not allow, and under the first layout a `<child>_worktrees/` that git does not ignore.
A worker removes only its own worktrees once pushed or merged and clean, and reports leftover worktrees of others to the captain; the captain's brief names the child, branch, and path.

## Meta Writes

Traces To: R-META-011, R-META-012

The meta repository has one checkout, `meta.path`, the captain's.
Every meta change (pin, decision card, task edit, note) commits directly on `main` there, by a captain or a meta agent (the envoy is one by default and gets meta work only if the user adjusts its `AGENTS.md`); code does not enforce this beyond `pin_owner`.
Writers push `main` after each commit or batch and never force-push.
`fleet_meta.py commit MESSAGE` (the `commit` recipe's helper) commits the staged meta changes on `main` under an exclusive lock on `<meta checkout>/.git/fleet-meta.lock` (the shared locked-file library).
It refuses another branch, an empty index, and an unclean worktree outside the staged paths; waits up to 30 seconds for the lock and then stops naming it; never commits without the lock; uses no trailer.
`pin` takes the same lock.

## Hygiene Checks

Traces To: R-META-013

`fleet_meta.py hygiene` and the meta lint collect every worktree from `git worktree list` in the meta repository and each child, plus every folder named `*_wt*`, `*_worktrees`, or `worktrees` at any depth in the meta checkout outside submodule `.git` data.
Allowed: with the first layout, a worktree of child `C` directly in `<meta>/C_worktrees/`; with `siblings`, at `../C_wt-<agent>-<unit>`.
Flagged in both:

- a worktree inside a child submodule;
- any worktree of the meta repository, and any meta branch other than `main`;
- a child worktree inside the meta checkout but outside its `<child>_worktrees/` or deeper;
- a registered worktree with a missing folder;
- an unlisted folder in `<child>_worktrees/`;
- any other folder named like a worktree folder;
- a `<child>_worktrees/` not in `.gitignore`;
- a child whose worktrees git cannot list (`child_unlistable`, status `wrong`, the child as `subject`).

After that finding the scan of the other children goes on and the checks on worktrees skip that child.
The codes, in the order of the cases, are `worktree_in_child`, `meta_worktree`, `meta_branch`, `worktree_misplaced`, `worktree_missing`, `folder_unlisted`, `stray_worktree_folder`, `worktrees_not_ignored`, and `child_unlistable`.
Each finding is a record of path, repository, and rule; exit 1 on any finding, with no error record.
It reads and never removes.
The monitor's hygiene feature ([Fleet Monitor](fleet-monitor.md)) also counts branches and worktrees per child against the caps.

## Instruction Files

Traces To: R-META-014

An agent reads, least specific first, each file that exists: the user-wide `AGENTS.md` (each of `~/.agents`, `~/.claude`, `~/.codex`); the meta root's `meta.md`, `AGENTS.md`, `AGENTS.override.md`; each touched child's three files, read from its worktree; its own agent-home `AGENTS.md`.
Within a level the order is `meta.md`, `AGENTS.md`, `AGENTS.override.md`, and the override wins; across levels the more specific wins; an unsettled conflict goes to the captain.
Kickoff lists each file found, in order, under `instructions`, and reads children from the inventory.
The meta root's files point to a child's files instead of restating them.
The meta repository's `AGENTS.md` names who may commit to it, and every other agent's home `AGENTS.md` says not to commit; instructions keep the rule and code enforces nothing beyond `pin_owner`.
Kickoff's document carries its totals as a `summary` mapping and has no separate `Summary` string, because the `Summary:` line belongs to the check report's text view only.

## Meta Repository Needs

Traces To: R-META-015, R-META-016

A meta repository set up for a fleet has `.gitignore` entries for each `<child>_worktrees/` (none for `siblings`) and `local/`.
It has the `justfile` recipes `setup` (sync the submodules, run each child's own setup, create untracked local folders), `sync` (`git submodule sync --recursive`, then `git submodule update --init --recursive`), `status` (each child's recorded commit, checked-out commit, and branch), `wt-add`, `commit`, and `lint` (lint also runs hygiene).
It has the owner-questions folder (agents leave one file per question and never message the session that drains it); untracked host-specific rules only in `local/`; and the three instruction files at the root (and in each child that uses them).
`fleet_meta.py check [--command CMD ...] [--dry-run]` prints `items`, each a finding with `code`, `subject`, `status` (`missing` or `wrong`), `path`, and `detail`, then `checks` and `summary`; exit 1 when any finding exists.
The `code` is from a closed list: `meta_missing`, `instruction_file_missing`, `owner_questions_unset`, `owner_questions_missing`, `child_uninitialized`, `gitignore_entry`, `recipe_missing`, `inbox_unusable`, `child_unlistable`, and the hygiene codes `meta_worktree`, `meta_branch`, `worktree_in_child`, `worktree_misplaced`, `worktree_missing`, `folder_unlisted`, `stray_worktree_folder`, and `worktrees_not_ignored`.
It checks: meta checkout missing or not a git repository (`meta_missing`); root `meta.md` and `AGENTS.md` (`instruction_file_missing`, the file as `subject`); `owner_questions_unset` and `owner_questions_missing`; an uninitialized child (`child_uninitialized`); the `.gitignore` entries (`gitignore_entry`); the recipes (`recipe_missing`); every hygiene finding; and a missing `gates` entry (warning).
A missing `AGENTS.override.md` is a warning.
It creates only the missing inbox folders of known agents' existing homes, through the shared helper (`created` or `would_create` notes, and the paths listed in the result under `created` or `would_create`).
An unusable path or a missing home is a `wrong` `inbox_unusable` finding with that agent as `subject`; the check creates no home.
It never removes or changes an existing inbox.
The setup check's `meta` area calls this check in process, skipping its inbox step, lists each finding as an item with the same `code` and `subject`, and with no `meta` block but a `.gitmodules` at the work root reports one `meta-block` item that is `missing`.
A clean check is one `meta-check` item `present`; each warning is an `info` item `warning`.
The skill's `meta-repo-examples/` references (`meta-repo-agents.md`, `meta-repo-meta.md`, `agent-home-agents.md`, `fleet-example.md`) use the placeholder names `example-meta`, `app`, `lib`.
The meta setup questions are asked by the setup check: confirm children, layout (recommended `child-worktrees-in-meta`), each child's gate, the owner-questions folder, the pin owner (default captain), and which instruction files to extend, never overwriting without showing the change.

## Tracked Fleet File

Traces To: R-META-017

A meta repository may track its configuration at `<meta checkout>/agents/fleet-config.yaml`, or for several fleets `agents/fleets.yaml` (a map from fleet name to configuration under `fleets`, preferred only per-user); both in one repository is a configuration error naming both.
The file is configuration only (no panes, sessions, or status) and uses the per-user schema; it carries a `fleet` key (optional in a map, required alone) and a mismatch or absence is an error naming both and the file.
When the per-user file for the fleet exists it is read whole and the tracked file is ignored, with one `ignored` note (`from` the tracked path, `to` the per-user path).
A tool that would create one file does nothing and notes it when the other exists.
