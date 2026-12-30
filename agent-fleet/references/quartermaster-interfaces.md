# Quartermaster Interfaces

## Overview

Formats and interfaces for the quartermaster duties' tools.
The admiral holds these duties unless the policy's `quartermasters` list names others.
The rules and duties are in [Quartermaster Role](fleet-rules.md#quartermaster-role), including how shares move between fleets.

## Durable State Formats

The holder of these duties keeps these durable files, and reads everything else live.

### Events

Events are structured lines in the system log, never a file; the log is history and nothing reads it back.
Follow [Safe-Send Integration](fleet-rules.md#safe-send-integration) for native-message `delivery` events and documented last-resort `send_exception` lines.
A seat that opens or closes is logged by the daemon's `seat_watch` feature; an agent may add a `note` event.

### Budget Targets

Budget rules live in the append-only record store defined in [Budget Records](../../docs/specs/fleet-budget.md#budget-records).
The quartermaster records the operator's rules with `fleet-budget add` and ends them with `fleet-budget end`; it reads active rules with `fleet-budget list`.
Money and hard caps follow the caller guard in [Writing Records](../../docs/specs/fleet-budget.md#writing-records).

### Operator Rulings

Rulings follow [Decision Log Rulings](fleet-rules.md#decision-log-rulings).
The quartermaster's own cards live in its per-user XDG decision log, whose log id is `quartermaster`; a project's cards live in that project's log under its own id.
When a project keeps a separate record repository, each ruling is also committed there, append-only and numbered, and the card's answer cites it in its `record` field.
Cite a ruling as `<log-id>:U-<hex>`.

### Host File Backups

Before changing any file on a host, the quartermaster copies it next to itself as `<file>.bak-<timestamp>-<reason>`.
After the change, the quartermaster validates the changed file, by parsing it or by running the service's own check, restores the backup when validation fails, and logs both the change and any restore.

## Timed Tools and Results

The budget watch, budget check-in, hygiene count, and seat watch run inside the one `fleet-monitor@<fleet>` service as features with no switches ([Features](fleet-daemon-rules.md#features)); the quartermaster only reads their results.
Each feature logs `feature_start` and `feature_end`.
The daemon's duty schedule is the policy's `schedule.duties`, each with fixed `at` times, a `result_file`, and a `max_age_minutes`; work that repeats at an interval uses `regular_duties_minutes`.
The `status-note` duty wakes the admiral; the other duties wake the admiral, or the first live agent of `quartermasters`, and their cadence state is stored separately.
A result older than `max_age_minutes` is a missed run, logged as missed and named in the next wake body.

The `budget_check_in` feature runs `fleet_budget.py check-in` every `budget.check_in_minutes` and writes `$XDG_STATE_HOME/quartermaster/pace.yaml` (default `~/.local/state/quartermaster/pace.yaml`).
The [Check-In](../../docs/specs/fleet-budget.md#check-in) section defines the YAML, and [The Watch](../../docs/specs/fleet-budget.md#the-watch) covers the `budget_watch` feature that catches early resets.

## Tool Interfaces

These tools are in the agent-fleet skill.

### Seat Watcher

`python3 ~/.agents/skills/agent-fleet/scripts/seat_watch.py [--lease-minutes N]` is the seat watcher the daemon's `seat_watch` feature runs for the daemon's whole life; run by hand it runs for a bounded lease (default 30 minutes) and exits.
The fleet comes from `FLEET_MONITOR_FLEET`.
It tracks persistent and running on-call seats, maps a new seat to a captain by its worker workspace, and never adds ephemeral seats or role-holder names.
By hand it exits 0 after the lease, 12 when another watcher holds the lock, 2 on a bad fleet name, and 16 on a bad policy.

### Repository Hygiene Counter

`python3 ~/.agents/skills/agent-fleet/scripts/repo_hygiene.py [--cap N]` is read-only and writes no result file.

- Input: the declared repositories under `repos/<name>/` of each captain's work area (the children of a meta fleet), and a cap.
- Method: `git for-each-ref refs/heads` for branches and `git worktree list` for worktrees, per repository, on every run; stale items are branches merged into the default branch and worktrees whose branch is merged or gone.
- Output: one YAML document with a count, stale items, and an over-cap flag per repository.
- The captain deletes branches and worktrees; the quartermaster only flags.
- The cap defaults to 20 (`hygiene_cap` in policy); `--cap` overrides it.
  A count above the cap only warns.
- The daemon's `hygiene` feature runs it hourly and carries each repository's stale list to its captain in the next wake.

```yaml
repos:
  - name: app
    branches: 14
    worktrees: 3
    stale_branches: [old-feature]
    over_cap: false
```
