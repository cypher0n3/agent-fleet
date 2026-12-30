# Fleet Daemon Rules

## Fleet Monitor Daemon

The fleet monitor watches the fleet through herdr and prompts a captain only when conditions say it should act.
Detection is deterministic, and every prompt tells the captain to verify before acting.

- `fleet_monitor.py` is the daemon.
  One tick reads the fleet, evaluates wake conditions, maybe delivers one prompt, and always logs the decision.
  `fleet_monitor_policy.py` (show, get, set, unset, prompt, check) is the one validating writer for the policy: never edit `policy.yaml` by hand.
  `set` takes one or more KEY VALUE pairs and applies them all or none.
- Both derive the fleet from `FLEET_MONITOR_FLEET` and take no fleet switch, and everything the daemon owns is per fleet, so several fleets share a host.
- Policy validation runs on `set`, at daemon start (an invalid policy fails fast), and on hot reload (an invalid edit is rejected, the daemon keeps the last good policy, and the error goes to the system log).
- The policy `captains` list holds one entry per captain (`name`, `work_area`, `workspace_id`, `worker_workspace_id`), addressed by index such as `captains.0.name`.
  Each captain gets its own wake evaluation, state, and cooldown.
  A reload that changes a captain's `work_area` or `name` resets that captain's state.
- Files: `policy.yaml` in the fleet's folder (the folder `fleets.yaml` names); `state.yaml` under `${XDG_STATE_HOME:-~/.local/state}/agent-fleet/<fleet>/`.
  History goes to the system log, not to a file.
  The one service is `fleet-monitor@<fleet>.service`, started by hand and not enabled at login by default.
  Fleet setup never installs or enables it.
- The budget watch, budget check-in, hygiene count, and seat watch are features of that one service, not separate units; see [Features](#features).
- State (cooldown clocks, cadence timestamps) survives restarts, so a restart never causes an early repeated wake.

### Wake Preconditions

All must hold before a wake is delivered.

- The captain's herdr state is `idle`, `done`, or `working`; any other state skips as `captain-<state>`.
  A working captain is woken like an idle one, since its agent queues or steers the wake line itself.
- The captain's input box is empty.
- The captain is not compacting: its harness's `compacting` pattern does not match the pane tail, or herdr reports no compacting state.
  A harness with neither is treated as not compacting, and the log entry records `compacting-unverified`.
- At least one wake reason fires.
- `prompting.cooldown_seconds` allows it; it is the one limit on how often a captain is woken, and hang wakes use it too.

### Wake Reasons

Wake triggers are in [Fleet Rules](fleet-rules.md#wake-triggers).

- Ready work is a `pending` task assigned to an agent whose `depends_on` tasks are all `done`; blocked tasks never count.
- `stall-likely: <agent>`: a working pane's output tail is unchanged for `stall.seconds` (default 1800) after removing its harness's `stall_ignore` patterns.
- `blocked: <agent>`: herdr reports `blocked`, or an idle or done pane matches its harness's `blocked_pattern`.
- `stuck-input` is never a wake reason: an unchanged draft held for `prompting.stuck_input_ticks` opens one decision-log question, closed when the input box empties.
- When a `work-pending` wake repeats with no increase in running workers, the entry carries `alarm: under_dispatch`.
- The policy schema is `policy-schema.yaml`, shipped in `agent-fleet/assets/` and seeded beside the policy.

### Tick Log

Each tick writes one structured line per captain to the system log (the systemd journal on Linux, the unified log on macOS); no log file exists.
The keys are `at`, `captain`, `decision` (`wake`, `skip`, or `error`), `result`, `reasons`, `reason` and `remedy` for a skip or error, `send` (outcome, exit code, `kept`), `wake_id`, `delivery_form` (`inline` or `file`), `wake_file`, `warnings`, `alarm`, and `held`.
Readers match on the codes, never on wording.

- Warnings include `seat_unlisted`, `seat_ended_early`, `hang_batched`, `duty_missed`, `heartbeat_stale`, and `degraded`; the full list is in the spec.
- A `captain_missing` entry names the cause: `herdr agent name <name> not found in workspace <id>`.
  Run `herdr agent rename <pane> <name>` on the captain's pane, or update `captains[].name`.
- After a lost name or a herdr restart the daemon renames each seat back itself and reports `seat_name_restored`.
  A `seat_name_unrestored` warning, also logged once per episode, means it found no single unnamed pane for that seat; find the pane and run `herdr agent rename <pane> <name>`.
- Skips `input_not_empty` and `input_unverified` mean the captain's input box was not safe to prompt; the daemon retries next tick.

### Failure Classes

- Skip: log it, do not consume the cooldown, retry next tick.
- Backoff: herdr is unreachable.
  The daemon skips ticks and retries with a delay that starts at the wake delay (`wake_delay_minutes`) and doubles up to 3600 seconds, sending and sweeping nothing.
  On the first good read it resets, reruns the startup sweep, and re-baselines stall clocks so downtime is not read as a stall.
  A `herdr` call over 30 seconds counts as unreachable; a `herdr_send.py` or decision-log call over 120 seconds is killed and logged as a timeout skip.
- Config-fatal: the daemon logs the error and exits 16.
  The unit sets `RestartPreventExitStatus=11 16`, so systemd leaves it stopped and the error stays in the journal.
  Other unexpected exits restart under `Restart=on-failure`.
- A stop signal (SIGTERM or SIGINT) lets the send under way finish, wakes no further captain, logs a `stopping` skip, saves state, and exits 0.
- Degraded states (herdr backoff, no fleet decision log for a captain, seat watch without a subscription) write one `degraded` line to the system log when they start and a `recovered` line when they end.
  Active ones show in the next wake as `degraded` warnings.

### `herdr_send.py` Outcomes

A failed delivery never consumes the cooldown; the daemon acts on the report's `outcome`, `reason`, `retryable`, `stop`, and `kept`, never its wording.
The outcomes' meanings are in the herdr skill's Safe Sends reference.

- `sent`: the cooldown starts.
- `usage_error`, `not_in_herdr`, `invalid_input`, a missing profile (`no_profile`), an ambiguous target, wrong kind (herdr's `kind`), agent-owned `run` target, or own pane: config-fatal.
  Fix the policy or the herdr setup; never set `HERDR_ENV` in the unit.
- `refused_retryable` or `target_not_ready`: drop the saved wake, log a skip, and retry next tick.
  Check the captain pane for stuck input or a dialog; never answer another agent's blocked dialog.
- `target_missing`: a missing captain is a skip with a `captain_missing` entry, retried with backoff.
  `message_dead` (another caller dropped or expired it) needs nothing.
- `herdr_error`: skip and retry; a persistent failure becomes backoff.
- `uncertain`: the wake stays `ambiguous`; a retry reuses the wake id.
- Any other exit, such as a crash or a signal: skip, log the code, and retry.

## Features

Every background job runs inside the one daemon as a feature.
Features have no switches and no policy block.
A feature runs the same library code as its hand-run tool and logs `feature_start` and `feature_end` with the feature name.
A failed feature is logged and reported without stopping the daemon or the other features.

- `budget_watch`: runs `fleet-budget watch` when the policy declares pools, every `budget.watch_minutes` (default 5).
- `budget_check_in`: runs `fleet-budget check-in` when the policy declares pools, every `budget.check_in_minutes` (default 60).
- `hygiene`: runs `repo_hygiene.py` every 60 minutes under a fleet policy.
- `seat_watch`: runs the seat watcher for the daemon's whole life under a fleet policy.
- A budget-only policy runs neither `hygiene` nor `seat_watch`.
- An interval is a whole number of minutes.
  A feature that has never run is due at once, and after that it is due that long after its last start (`features.<name>.last_start_at` in `state.yaml`), so a restart keeps the schedule.
  A feature still running when due is skipped with a `feature_skipped` log line, never run twice at once.
- A hot reload applies a changed timer at the next tick.

## Hang Watch and Seat Watch

- There is no watch list.
  The daemon watches every seat that has an agent entry for the fleet, in any workspace, whose role is not a fleet role, plus any seat holding an `in_progress` board claim.
  A seat with no agent entry gets a `seat_unlisted` warning in the captain's next wake; give an outside helper an agent entry.
  A watcher's designed idleness is not a hang, though a missing pane or stopping mid-task is; watch an on-call agent only while running.
- The `seat_watch` feature subscribes to herdr seat events, reconciles with a full `herdr agent list` diff every 60 seconds, and polls every 10 seconds when the stream drops.
  It reports a seat gone with its reason (`closed`, `exited`, or `released`), or after `hang_watch.miss_ticks` listings without it.
  It runs for the daemon's whole life, holds `seat-watch.lock` in the fleet's state folder, and maps a new seat to a captain by workspace.
  A second watcher finding the lock held prints an error and exits 12.
  The standalone `seat_watch.py` exits 0 when stopped, 2 on a bad fleet name, and 16 on a bad policy.
- The `hygiene` feature runs `repo_hygiene.py`, which counts branches and worktrees per declared repository and lists stale ones; the cap (`hygiene_cap`, default 20) only warns.
  It is read-only and exits 0, or 1 when a repository is flagged or a count fails.

## Heartbeat

- The daemon writes `heartbeat` and `next_tick_due` to `state.yaml` at the end of every completed tick, including a tick that skipped.
- The stale threshold is the planned sleep (at least one wake delay, at most 3600 seconds) plus one wake delay; without `next_tick_due` it is two intervals.
- `fleet-monitor status` prints `heartbeat`, `age_seconds`, `wake_delay_minutes`, and the stale result.
  It exits 0 when fresh, 1 when stale, absent, or unreadable, 2 on a bad fleet name, and 16 on a bad policy.
- A daemon resuming after a silent gap puts a `heartbeat_stale` warning in its first wake.

## Liveness

The daemon reports its own liveness to the service manager, which restarts it; there is no separate watchdog unit, timer, or script.

- On Linux the unit is `Type=notify`.
  The daemon sends `READY=1` and a first `WATCHDOG=1` once its policy and state load, then `WATCHDOG=1` after every tick and every 30 seconds through a planned wait (a herdr backoff, a sleep to `next_tick_due`).
  systemd restarts a daemon silent for 300 seconds (`WatchdogSec=300`, a constant).
- On macOS the launchd agent sets `KeepAlive.SuccessfulExit=false`, and the daemon's own stall guard ends the process with exit 1 when one tick's work (not a planned wait) runs longer than 300 seconds; Linux runs the same guard.
- Each run writes a `run` record in `state.yaml` at start and marks it clean only on an orderly stop.
  A start that finds a previous run without a clean stop logs one `daemon_restarted` line naming the fleet, the previous run's start, and its last heartbeat if any.
  The first tick that completes afterward logs the recovery.
- A crashed daemon is reported by the service manager: on Linux the unit's `OnFailure=` starts `fleet-monitor-down@<fleet>.service`, and on macOS the `fleet-monitor-check` job reads the heartbeat; both send the emergency notification.
- Herdr unreachable for one outcome window sets the `herdr_unreachable` condition and sends an emergency notification once per episode.
  Herdr running outside its unit is a valid setup and raises no alert.
- The daemon never restarts, stops, starts, or signals herdr.

## Desktop Notifications

- Every problem is routed by one rule: anything that needs a user answer is a decision-log question; a hung pane, missing captain, top no-idle rung, or missed duty is an urgent notification; an unreachable herdr is an emergency; a restarted daemon and agent notes are low-priority.
  The levels are in the spec's Alert Levels section.
- A notification is best effort and is entered once per episode, with one recovery line when it ends.
  The first failure of an episode logs one `degraded` event for component `notifier`, and the end logs `recovered`.
  Each result is a `notify` event with `result` `sent`, `failed`, or `skipped` and a `cause`.
- The `notify` policy keys (`notify.fire`, `notify.emergency`) are in the spec's Policy Format section.
- A systemd user service has no session bus by default, so the unit templates set `DBUS_SESSION_BUS_ADDRESS=unix:path=%t/bus`; launchd agents need none.
- `fleet_notify.py note` logs the note to the system log, then sends it; it writes no decision card.
  Exit 0: shown.
  1: not shown (including a refused check), with a `cause`.
  2: usage error, and nothing was written.

## Installed Units

Moving a fleet folder from an old path belongs to `agent-fleet-migrate`, not to a fleet command.
The one unit is `fleet-monitor@<fleet>.service`; see [Fleet Monitor Setup](fleet-monitor-setup.md) for installing it.
