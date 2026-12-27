# Moved Requirements

## Overview

These requirements are not carried into this repository.
Their ids keep their meaning, and their text is kept here so that the repository that takes each one has it word for word.
The host skills collection takes the first group, and the `agent-fleet-migrate` skill takes the second.
Nothing here is a requirement of this repository, and no specification traces to it.

## Moved to the Host Skills Collection

The skills sync check, its schedule, and its target belong to the host skills collection (R-PKG-010).

### R-SETUP-008: Skills Checkout Sync

Fleet setup SHALL ask the operator whether and how to keep the skills checkout current with its upstream or private fork, and SHALL record the answer.
Before its own scheduled job is installed, the check SHALL list existing user scheduler jobs whose names contain the host skills collection's name and that `install` did not write, and SHALL ask whether to replace them, so the host does not run two syncs.
The scheduled job SHALL rerun the checkout's own install after every successful pull, SHALL skip the install and fail when the pull fails, and SHALL fail naming the install when the install fails.
The scheduled job SHALL leave a checkout with local changes, tracked or untracked, or on a branch other than its target's, untouched, and SHALL fail naming the reason and the fix.
After a scheduled run whose pull moved the checkout and whose install succeeded, the job SHALL send one notice to the admiral and to every captain of each fleet configured on the host, naming the commit range, the commit subjects, and the skills and docs touched, and asking them to review the updates and tell their fleets what matters; it SHALL send none when nothing changed.
A failed scheduled run SHALL send a short failure notice to the admiral only.
A captain's kickoff under the `kickoff` answer SHALL sync the same way, with the same guard and notices, except that it SHALL rerun the install only when its pull moved the checkout.

Amended by: R-PKG-010.

### R-SETUP-009: Skills Checkout Sync Target

The skills checkout sync SHALL follow the private fork setting when one is set, else the upstream of a checked-out branch other than `main`, else upstream `main`.
When it follows a branch's upstream, it SHALL say so in a `Note:` line that names how to make that target explicit.
When it falls back to upstream `main` while another branch is checked out, its behind count SHALL warn that the count may not reflect that branch, and a refused pull SHALL name both switching to `main` and the private fork setting as remedies.
The behind count SHALL always name the ref it compared against.

Amended by: R-PKG-010.

### R-ROLE-026: Host Captain Skills Sync Default

For a standalone captain with no recorded skills sync answer, the setup check SHALL take the daily scheduled pull instead of asking, by default 30 minutes after the daily private fork sync when one is configured and otherwise at 05:00 local time, and SHALL ask only to install that job.
The operator SHALL be able to set another time with `setup.skills_sync_at` and opt out by recording `kickoff` or `manual`.

## Moved to the Migration Skill

Old-path moves and permanent aliases for old names are compatibility code (R-MIG-001, R-MIG-002).

Amended by: R-PKG-010.

### R-FLEET-158: Old Paths Move on First Read

The first operational tool that adopts `~/.config/fleet-monitor/<fleet>/` and finds it only at the old path SHALL move the whole folder to `~/.config/agent-fleet/fleets/<fleet>/` and write `Note: moved <old> to <new>`.
When both paths exist, the tool SHALL read the new path, leave the old one, and write `Note: <old> is no longer read; <new> is used`.
A move that fails SHALL leave the folder where it is, read it there, and write the reason.
A move SHALL be safe to run again, and a running daemon SHALL pick up a moved policy at its next reload.
All queries, status reports, validation, plans, previews, and shared policy or registry lookups SHALL resolve the existing folder without moving it, changing any file, acquiring a move lock, or recovering pending move records or jobs.
Folder lookup and host fleet discovery SHALL default to resolution only; adoption SHALL require an explicit operational or mutation request.

### R-FLEET-159: Installed Launchd Jobs Keep Their State Through a Move

A move of a fleet folder SHALL carry that fleet's launchd plists and keep each job's state exactly: it SHALL record whether each job is loaded, disabled, and running before the move, unload each loaded job, and load again only the jobs it unloaded, from their new paths.
It SHALL NOT enable a disabled job or load one that was not loaded; an originally idle job may perform one normal RunAtLoad run before returning to idle.
When any step fails, it SHALL put the folder and plists back on their old paths, restore each job's original state, read the old folder, and report the failure.
It SHALL write a `Note:` line naming each job it loaded again.
When the job running the moving process is one to unload, the move SHALL hand that job to a detached helper that unloads it and loads it from its new path once the mover is gone, and that puts the whole move back and reports when it fails.

Rationale: Moving a loaded job's plist leaves launchd naming a file that is gone; reloading an idle periodic job may run its normal startup work, while its final idle state and disabled override must be preserved.

### R-FLEET-161: Old Path Fallback

Reading and moving the old paths, and the lookup that reads a file an old path in a policy names at its new place with a note naming the policy key, SHALL stay until a later, separate change removes them.

Rationale: Existing hosts keep working while they move, and the repository has no release to time the removal by.

### R-ARMADA-011: Permanent Input Compatibility

Tools SHALL accept old lead and coordinator input names permanently as aliases for the canonical names in flags, configuration keys, role values, and environment variables while emitting canonical names in output and written files.

## Not Moved at All

The requirement documents for external skills (R-EXTSKILL) and private forks (R-PFORK) stay with the host skills collection and are not copied here.
