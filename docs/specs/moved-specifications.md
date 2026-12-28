# Moved Specifications

## Overview

These sections are not carried into this repository.
Each came from a carried specification, and its text is kept here word for word for the repository that takes it.
The host skills collection takes the skills sync sections (R-PKG-010), and the `agent-fleet-migrate` skill takes the old-path and alias sections (R-MIG-001, R-MIG-002), which include the launchd unit mover, its `fleet_unit_move.py` helper, and the move record `.<fleet>.unit-move.json`.
The helper's command line and the record's fields are for that skill to fix, and no script of this repository is one of them.
The [moved requirements](../requirements/moved-requirements.md) are the matching requirements.
Nothing here is a specification of this repository.

## Old Paths

This section came from the specification `config-paths.md`.

A fleet folder moves from `~/.config/fleet-monitor/<fleet>/` to `~/.config/agent-fleet/fleets/<fleet>/`.
The move carries every file inside it, including a per-fleet `backends.yaml`.
All queries, status reports, validation, plans, previews, and shared policy or registry lookups resolve existing old or new folders without moving them or rewriting their contents.
`config_dir` and `configured_fleets` default to this lookup; only an explicit `adopt=True` at an operational or mutation boundary may move the selected folder.
Lookups leave pending move records untouched and do not acquire move locks or recover jobs, including when the new folder already exists.
The move preserves policy bytes, comments, key order, encoding, and line endings exactly.

An operational tool that adopts a fleet folder and finds it only at the old path moves it to the new path and writes `Note: moved <old> to <new>`.
When both paths exist, the tool reads the new path, leaves the old one, and writes `Note: <old> is no longer read; <new> is used`, once per process.
A move that fails, for example from a read-only folder, leaves the fleet folder where it is, reads it there, and writes the reason as `Note: could not move <old> to <new>: <reason>; reading <old>`.
A move renames the whole fleet folder in one step and never merges two folders, so running it again finds the new path and does nothing.
One process moves a fleet folder at a time: the mover holds the lock `.<fleet>.move.lock` beside the new path, under `agent-fleet/fleets/`, one per fleet so a move of one fleet never waits for another, taken without waiting, and checks both paths again once it holds it.
A process that finds the lock held moves nothing, unloads nothing, and reads the old path until the move is done.
On platforms with `flock`, including macOS, the empty lock sidecar remains after a completed move; its presence does not mean the lock is held.
Keeping its inode prevents a waiting process and a new mover from locking different files at the same pathname; the kernel releases the lock when its holder closes it or exits.
A move that fails because another process finished it first reads the new path without a note; any other failure that leaves the folder at the new path, such as an undo that could not move it back, reads the new path and writes the failure note.
A fleet folder that is a symlink moves as a link: the new link points at the old link's absolute target, so a relative link still reaches the same folder, and a failed move puts the original link back.
The notes go to standard error, as every tolerant fix does, and a batch's check pass writes none, so the real run writes each one.

An unfinished [fleet rename](fleet-rename.md#interrupted-rename) is reported on a lookup of either of its fleets and refuses adoption.
Host fleet discovery finds each fleet at either path without adopting it; an operational caller must explicitly request adoption.

## A Running Daemon

This section came from the specification `config-paths.md`.

A running daemon picks up a moved policy at its next reload: when its policy folder is gone, it looks the fleet up again, without moving anything, and reads the new folder.
When the daemon starts with an old folder, it explicitly adopts the folder and then reads the new one; its own launchd job goes to the helper of [Installed Units](#installed-units).
The launchd templates point at the new folder, and the systemd units keep looking up the folder by fleet name.

## Removing the Old Paths

This section came from the specification `config-paths.md`.

The draft of this design said reading the old paths is removed one release after it ships.
The repository has no releases, so the fallback stays until a later, separate change removes it.
This fallback covers per-user fleet configuration folders only, not the retired `agent_files/` work layout.

## Installed Units

This section came from the specification `config-paths.md`.

On macOS, the plists in a fleet's `launchd/` folder are files the folder move carries along, and a job loaded from one names that plist's path.
The move handles the fleet's installed jobs and verifies their original observed state after reloading:

1. Before the move it records, for each plist in the old `launchd/` folder, whether its job is loaded, whether it is disabled, and whether it is running, with read-only `launchctl print` and `launchctl print-disabled` queries.
   A loaded disabled job, or an idle job with KeepAlive or an unreadable plist, refuses the move before changing jobs or files.
   These cases have no supported bounded return-to-idle guarantee.
2. It unloads, with `launchctl bootout`, each remaining loaded job, including a loaded idle job, and waits until `launchctl print` no longer finds it, for up to 30 seconds, since launchd allows a job 20 seconds to exit.
   A successful print with a valid outer state still means loaded, including `SIGTERMed` and unfamiliar state values, so unloading keeps polling until the job is absent or the existing bound is exhausted.
3. It moves the folder and rewrites each plist's text that names the old folder to name the new one; a binary or non-UTF-8 plist moves as it is, since replacing bytes in it would break it.
   A `backends.registry` naming a file inside an old fleet folder is read at its new place when that exists and at the named path otherwise; this lookup only resolves and never moves or recovers anything, so a reader such as another fleet's daemon never moves a folder it does not own, and the move stays with the fleet's own readers.
   Once the file is at its new place, the lookup writes, once per process, `Note: policy key backends.registry names <old path>, an old path; set it to <new path>`.
   The lookup keeps the operator's policy file as written, comments and formatting included, and it also holds when a failed move leaves the old folder in use.
4. It loads again, with `launchctl bootstrap` and the plist's new path, each job it unloaded.
   Reloading an originally idle job permits one normal RunAtLoad run; the move waits within the same bound for it to finish and verifies loaded idle at the new plist path.

An unloaded job stays unloaded, and each job's disabled override remains unchanged.
An originally idle job must report the explicit `not running` state and the expected outer plist path after bootstrap; transient or unfamiliar states do not prove idle completion.
Later scheduled runs remain possible.
If a job does not finish within the bound or the host refuses bootstrap, the move fails, attempts rollback, and keeps its recovery record whenever restoration cannot be established.
An unfinished restoration is reported as a failure, not a completed move.
When any step fails, an interrupt or a timeout included, the move attempts to put the folder, plists, and jobs back on their original paths and states, reads the old folder, and writes the failure as a `Note:` line; an interrupt is raised again once the undo is done.
The undo works from each job's recorded state: every job is recorded before its `bootout` or `bootstrap` call, since a call that times out may still have taken effect, so a job loaded from the new path is unloaded again and a job that is not loaded is loaded from its old path to restore its original state.
The undo and interrupted-move recovery use the same bound when a recorded running job is still loaded but not running: wait until the unfinished unload completes, then bootstrap its original plist.
A job already running needs no reload, while a failed query or an exhausted wait reports the restoration failure and keeps unfinished recovery state.
After a move it writes `Note: reloaded <label> from <plist>` for each job it loaded again.
Before it unloads any job, the move records each job's original running and disabled flags with the jobs to load again in `.<fleet>.unit-move.json` beside the new folder, and it removes the record once the move or its undo is done.
Record updates sync a sibling temporary file, atomically replace the record, and sync its directory, so an interrupted write leaves usable recovery state.
If saving undo intent fails, restoration is still attempted and the persistence failure is reported; the record stays until restoration and its saved completion are confirmed.
A record is never overwritten: a move that finds one first finishes that interrupted move, holding the same lock, and moves nothing while it cannot.
The record keeps each job's pending undo unload and reload actions independently of the folder location, recording their completion after each successful action so a retry still unloads a job holding the new definition after the folder moved back.
Inline rollback and helper-start failure save this same undo intent before restoration and checkpoint each completed action; recovery resumes the pending actions even when the folder is already back at the old path.
A legacy job record without state flags means running and enabled; supplied `running` and `disabled` flags must be booleans.
An undo removes the record only when it ran to its end with every step done; an undo cut short, by a second interrupt for example, leaves the record for the next read.
When a process is killed between unloading and loading again, the next explicit operational adoption of the fleet's folder finds the record, takes the move lock, loads each recorded job that is not loaded from wherever the folder now is, writes `Note: reloaded <label> from <plist> after an interrupted move`, and removes the record; a move in progress holds the lock, so the record is left to it.
For a job it cannot load, it writes `Note: could not reload <label> from <plist> after an interrupted move: <reason>` and keeps the record for the next read.
The tool never asks launchd anything when the fleet folder has no `launchd/` folder.

A process that launchd started knows its own job from `XPC_SERVICE_NAME`, which launchd sets, and when that job is one the move must unload, unloading it inline would stop the move halfway.
So the move does everything else, the folder, the plists, and every other job, and then hands its own job to a detached helper, `fleet_unit_move.py`, started in a new session so it outlives the mover and reaped by a waiting thread so it never lingers as a zombie, and writes `Note: handed <label> to a helper that loads it again from <plist>`.
This holds for every fleet tool that launchd runs: the daemon, the watchdog, the hygiene count, and the seat watch.
The helper takes the move lock, waiting up to two minutes for the mover to release it, unloads the job, waits until it is gone, and loads it from its new plist, keeping its state, since only a loaded and running job is handed over.
When the helper fails, it puts the whole move back from the record, the folder, the plists, and every job on its old path, and leaves the reason in the record, so the next read writes `Note: could not finish moving <old> to <new>: <reason>; the jobs are back on <old>`.
The helper reads and revalidates the record after taking the lock, and keeps completion, rollback, and record updates under that lock.
A helper that cannot acquire the lock changes no jobs, paths, or record and leaves recovery to a later reader or helper.
A reader that is itself any loaded job in the record, by its `XPC_SERVICE_NAME`, never finishes or undoes the handover inline, since either could unload the reader: it starts a new helper with the same record, then marks the record fresh and writes the handed note again; a helper that cannot start is a `Note: could not start a helper for <label>: <reason>`, and the record stays stale for the next read.
Readers start a new helper for one handover at most three times, counted in the record; after that they write `Note: could not finish moving <old> to <new>: its helper was started 3 times without finishing <label>; finish the move by hand as fleet-monitor-setup.md describes`, and the record stays for a reader outside it to finish or undo.
A record handed to a helper is left to it for ten minutes; after that the next read finishes the handover itself, unloading the handed job if it is still loaded and loading it from its new plist with `Note: loaded <label> from <plist>, which its helper did not finish`, or puts the move back with the failure note above.
Before declaring a handover complete, the helper or reader checks that the folder reached the new path, finishes rewriting its plists, and reloads every recorded job still missing.
A record written before the folder moved is undone from the old folder instead.
When the helper cannot be started, the move is undone at once, as for any failed step.
Fleet Monitor Setup gives the manual `bootout`, move, and `bootstrap` commands as the fallback when a helper fails.
The commands are run through an injected runner, so the tests use a stubbed `launchctl` and never a real one.

On Linux, the systemd unit templates name no path in a fleet's folder: each `ExecStart` passes `--fleet <fleet>` and no `Environment` line names the folder, and the unit files live in `~/.config/systemd/user/`, outside it.
So a move needs no `systemctl` call, and a running daemon follows the move at its next reload, as [A Running Daemon](#a-running-daemon) describes.

## Skills Sync

This section came from the specification `fleet-setup-check.md`.

Traces To: R-SETUP-008, R-SETUP-009

The skills checkout is the host skills collection clone that holds the running `agent-fleet` skill, such as `<collection folder>`: the folder four levels above `agent_fleet_lib/skills_sync.py`, found from the script's own resolved path.
Its target is the first of these that applies:

1. When the local git config key `skills.privateFork.remote` is set, as Private Forks defines, the target is that remote's `skills.privateFork.branch`, default `priv`.
2. When the checked-out branch is not `main` and has an upstream on a remote, from its `branch.<name>.remote` and `branch.<name>.merge` config, the target is that upstream.
   `pull` and `behind` print a `Note:` line on standard error that names the upstream and the commands that make it explicit: `git config skills.privateFork.remote <remote>` and `git config skills.privateFork.branch <branch>`, or `just private-fork-setup <private-remote-url>`.
3. Otherwise the target is `origin/main`.
   When another branch or a detached HEAD is checked out, `behind` prints a `Warning:` line on standard error that the count compares with `origin/main`, not with what the checkout follows.

The setup step asks how to keep the checkout current and offers three answers:

- A, `scheduled` (recommended): a daily fast-forward pull at a time the operator chooses, run by a launchd agent on macOS or a systemd user timer on Linux.
- B, `kickoff`: a pull at each captain kickoff.
- C, `manual`: the operator pulls by hand.

The answer is recorded in the selected fleet configuration as `setup.skills_sync: scheduled | kickoff | manual`, and a scheduled answer also records `setup.skills_sync_at: "HH:MM"`, a 24-hour local time.
The `skills-sync` item is `missing`, with that step, when no answer is recorded and the fleet has seats; it is `wrong` when the value is not one of the three or a scheduled answer has no valid time.
For a scheduled answer on macOS or Linux, the item is `missing` until the scheduler file exists, with a step that names the install command; the check only looks for the file and starts nothing.
On any other system a scheduled answer is an `info` item that says to schedule `skills_sync.py pull` by hand.
While no answer is recorded, or a scheduled answer's file does not exist, the item also lists hand-made sync jobs, so installing does not add a second sync.
A hand-made sync job is a systemd user timer under `${XDG_CONFIG_HOME:-~/.config}/systemd/user/` on Linux, or a launchd agent plist under `~/Library/LaunchAgents/` on macOS, whose file name contains the host skills collection's name and does not start with the `host-skills-sync-` or `com.example.skills-sync.` names that `install` writes.
With hand-made jobs listed, a scheduled answer's step asks whether to replace them: stop and remove them by hand, then run the install command.
A checkout that is not a git clone is an `info` item, since there is nothing to pull.

### The Command

`skills/agent-fleet/scripts/skills_sync.py` does the work, with the Python standard library only:

```text
skills_sync.py pull [--install]
skills_sync.py behind
skills_sync.py install [--at HH:MM] [--dry-run]
skills_sync.py uninstall [--dry-run]
```

- `pull` fetches the target branch and fast-forwards the checkout to it with `git merge --ff-only`.
  It never commits, resets, stashes, or discards anything, and git keeps uncommitted changes to files the pull does not update.
  When it cannot fast-forward it changes nothing, prints one `Error:` line that names the cause and the remedy, and exits 1: the checkout is on another branch or detached (switch to the target branch; under the `origin/main` fallback the remedy also names the private fork setting and giving the branch an upstream), it has local commits the target lacks (push or move them to a branch, then reset to the target), or git refused for local changes to files the pull updates (commit or discard them).
- `pull --install` is the scheduled run: it first refuses, changing nothing, a checkout that `git status --porcelain` shows with local changes, tracked or untracked (commit or discard them, then run again), or that is not on the target's branch, as `pull` refuses it.
  Then it pulls, and after a successful pull, whether or not it moved, it runs the checkout's own `scripts/install.sh` with `bash`, the script `just install` runs, so the job does not need `just` on its `PATH`.
  The install's output goes to the job's standard output and error, so the job's log holds it.
  A refused or failed pull skips the install; an install that exits non-zero, or does not finish within 10 minutes, prints an `Error:` line that names `scripts/install.sh` and its exit status; either way the run exits 1.
  When the pull moved `HEAD` and the install succeeded, the run writes one [agent mail](agent-mail.md) message from `skills-sync`, subject `Skills checkout updated`, to the admiral and to every captain of each fleet with a crew configured on the host, each lead once.
  The message names the `<old>..<new>` range, lists the one-line commit subjects and the skills (`skills/<name>`) and `docs/` files touched, each capped by the agent-friendly output helper with a pointer to `git log`, and asks the reader to review the updates and tell its fleet what matters.
  A captain's message goes through its own work area's fleet configuration, and the admiral's through the first captain's, as other admiral notices do; the fleet monitor wakes a lead on inbox delivery.
  When nothing moved, no message is sent.
  A failed run, whether refused, a failed pull, or a failed install, writes one message with subject `Skills checkout sync failed` and the `Error:` reason to the admiral only.
  A fleet whose policy cannot be read, or a lead that cannot be reached, is a `Warning:` line in the job's log and the rest are still notified; no lead to notify is a `Note:` line; neither changes the exit status.
- A captain's kickoff under the `kickoff` answer runs the same sync, in the same code, as `pull --install`, with these differences: it reruns the install only when the pull moved `HEAD`, so a pull that moved nothing installs nothing and sends nothing; the install's standard output goes to kickoff's standard error, so kickoff's YAML stays clean; and its messages call it the kickoff sync.
  A refusal or failure is shown under `pull` as `not pulled:` with the reason and a `Note:` line, the admiral gets the same failure notice, and kickoff goes on.
- `behind` prints how many commits the checkout is behind the last fetched target, naming the target ref, without fetching.
- `install` follows the Local Runner scheduling of the private fork sync: it renders the scheduler files from the skill's `references/skills-sync/` templates (`plist.tmpl`, or `service.tmpl` and `timer.tmpl`), and starts them, and it runs only when the operator runs it.
  macOS gets `~/Library/LaunchAgents/com.example.skills-sync.<id>.plist`, loaded with `launchctl bootstrap gui/<uid>`, logging to `~/Library/Logs/host-skills-sync.<id>.log`.
  Linux gets `host-skills-sync-<id>.service` and `.timer` under `${XDG_CONFIG_HOME:-~/.config}/systemd/user/`, with `Persistent=true`, enabled with `systemctl --user enable --now`.
  `<id>` is the first 12 hex digits of the SHA-1 of the checkout's absolute path.
  The job runs `skills_sync.py pull --install` with the Python interpreter and the `PATH` of the shell that installed it, daily at `--at`; a time that is not a 24-hour `HH:MM` fails before anything is written.
  Without `--at`, the time is the standalone captain's default from [Fleet Roles](fleet-roles.md): 30 minutes after the daily private fork sync, else `05:00`.
  `install` replaces its own files, and any other system fails with a message to schedule `skills_sync.py pull` by hand.
- `uninstall` stops the job and removes only the files `install` writes.
- `--dry-run` prints what `install` or `uninstall` would write or remove and changes nothing.

### At Kickoff

Under every answer, kickoff prints a `skills_checkout` section with the checkout path, the target, the recorded answer, and how many commits the checkout is behind the target as last fetched; kickoff fetches only for the `kickoff` answer.
For the `kickoff` answer, the captain's kickoff runs `pull` first; another agent's kickoff does not pull.
A pull that cannot fast-forward prints a `Note:` line with the remedy and kickoff goes on; it does not change kickoff's exit status.
The target's `Note:` or `Warning:` line, when there is one, is printed with kickoff's other notes.
A behind count that cannot be read, such as a target never fetched, shows the reason in place of the count.

## Host-Captain Skills Sync Default

This section came from the specification `fleet-roles.md`.

The host-captain skills sync default: with no `setup.skills_sync` answer recorded, a standalone captain's answer is `scheduled` at `setup.skills_sync_at`, and the `skills-sync` item asks only to install the job with `skills_sync.py install --at <time>`.
Without `setup.skills_sync_at`, the time is 30 minutes after the daily private fork sync, in local time, so the pull follows it: the `cron` of `.github/workflows/private-fork-sync.yml` in the skills checkout, read as UTC, else the hour and minute of an installed local runner's launchd plist or systemd timer.
With neither, the time is `05:00` local.
Recording `kickoff` or `manual` opts out, and kickoff reports the same effective answer.

## Permanent Aliases

This section came from the specification `armada.md`.

Every old input name remains a permanent alias, including `--lead` and `--lead-name`, `leads` and `lead` keys and role values, coordinator inputs, and environment-variable spellings containing the old names.
The corresponding new forms use `captain`, `captains`, and `quartermaster`; strategy uses `admiral`.
Tools normalize accepted inputs before processing and write canonical names in output and maintained files; aliases are not deprecated.
