# Fleet Budget and Backends

## Overview

This specification defines usage pools, budget records, the watch, the notional work gate, the backend registry, and seat allocation.
The quartermaster owns budget.
The operator relays pacing and cost rules to the quartermaster, who records them with the operator's words as the source.
The operator never edits budget files, and no other agent makes a budget decision.
The requirements are in [Requirements](../requirements/requirements.md).
Shared rules (envelope, output, exit codes, repair, locks, times) are in [Shared Library](agent-fleet-lib.md).

## Tool and Files

Traces To: R-BUD-001

`skills/agent-fleet/scripts/fleet_budget.py` (`fleet-budget`) is the one budget tool.
Subcommands: `add TYPE POOL [VALUE]`, `end ID`, `list [--all|--full]`, `check-in`, `watch [--dry-run]`, `window POOL`, and `hints POOL`.
Every subcommand takes `--fleet NAME`, the quartermaster's fleet, defaulting to `$FLEET_MONITOR_FLEET`.
Every budget event goes to the quartermaster's event log as an audit trail only; no tool reads a value back from it, so a log rotation carries no budget line forward and changes no decision.
Pools are declared once, in the quartermaster's policy.
Three host-wide files live in the quartermaster's state folder (default `~/.local/state/quartermaster/`): `budget-records.yaml` (written only by `add` and `end`), `budget-watch.yaml` (written only by `watch`), and `budget-watch.lock`.
Both YAML files are tool-maintained and repaired as the shared library says.
Exit 1 (`general_error`) when `check-in` or `watch` finds a pool stale or unknown, with the pool results in the document.

## Pools in Policy

Traces To: R-BUD-002, R-BUD-003

The `budget.pools[]` entries of the quartermaster's policy are the only pool declarations.
A captain fleet's policy names a pool and keeps a `fleet_override` entry where it lowers an allowance.
The quartermaster's policy is the one policy under `$XDG_CONFIG_HOME/agent-fleet/fleets/*/policy.yaml` that the captain's policy names as its quartermaster; none, several, or an undeclared pool name is an error naming the candidates.
A host with no fleet keeps pools in a budget-only policy: a `quartermaster` section, no `captains`, no `admiral`; the schema's fleet keys (`captains`, `work`, `gates`, `stall`) are then optional.
The budget-only quartermaster is a lead recipient of each stop and does not count as a fleet.
A pool declaration holds these optional keys, set with `fleet-monitor-policy set`:

- `unit`: `percent` (default) or `amount`.
- `money`: boolean, default false; a pool paid for with money, whose spending limits only the operator sets.
- `window_hours`: number, at least 1; the expected window length, checked by the window object.
- `meter.step`: number, at least 0, default 1; the smallest change the meter reports.
- `meter.timeout_seconds`: the operator's per-meter timeout; when omitted and every `members` entry names one TUI whose built-in definition has `meter_timeout_seconds`, that value; otherwise 10.
- `members`: list of `name_pattern` (regex over the whole herdr name), `tui`, or both; a seat is a member when one entry matches, and an entry with both keys needs both.
- `coordinators`: herdr names told of every stop on the pool.
- `coordination_only`: true when only captains and the quartermaster spend the pool.
- `shared`: true when others outside the fleet spend it; a shared pool learns no cost hints, sends jumps only as below, and says its usage includes outside use.
- `spills_to` (an amount pool charged once this pool reaches 100) with `models` (required with it, refused without).
- `allowed_models`: list of `model` and optional `efforts`; the only models and efforts any seat on the pool may use.
- `stop_scope`: `workers` (default) or `all` (every stop is quiet-mode).
- `stop_mode`: `finish` (default) or `hard`.
- `amount_alert_percents`: the pool's own alert shares.
The shared `budget` mapping holds: `breach_margin_points` (default 1), `jump_points` (5), `restop_points` (0.5), `meter_down_reads` (3), `amount_alert_percents` (`[50, 90]`), `reset_near_points` (5), `reset_expiry_days` (3), `over_pace_percent` (5), `behind_pace_percent` (15), `small_adjustment_max_percent` (2), `quiet_hours`, and optional `quiet_days`.
`budget.grants` is refused; grants are records.
`urgent_push` under `admiral` or `quartermaster` is an optional argv run without a shell, with the alert text as its last argument, ended after 30 seconds; a failure is booked under recipient `operator` and retried next tick, and the inbox file is written either way.

## Budget Records

Traces To: R-BUD-004, R-BUD-005, R-BUD-006

`budget-records.yaml` holds `records`, in write order.
A record holds:

- `id`: `<pool>-<type>-<compact local time of set_at>`, with `-2`, `-3` for the same second; never reused.
- `pool`, `type`, `value` (number, any size; absent for `hold`), `scope` (optional `agent`, `model` list, `effort`, `fleet`), `until`, `due`, `day`, `source` (`text` verbatim or `quartermaster call`, and `date`), `set_by` (`address`, `role`, `pane`), `set_at`, `supersedes`, and `stop_scope: all` (a `cap` only).
- `type`: `target` (the usage by window end, standing until superseded), `ceiling` (a target that is a limit, so using less is not a miss), `day_target` (one local day on a percent pool; needs `day`), `cap` (hard cap; the amount budget for an amount pool), `grant` (notional seats may spend `value` more than the pool's usage at first use), `hold` (no seat opens in scope), `cost_hint` (points per hour for one model and effort), and `warn` (amount pools only).
- `due`: for a `target` or `ceiling` on a percent pool, a time or `start+<hours>h`.
`target`, `day_target`, `cap`, `ceiling`, and `warn` take only the `fleet` scope key; `grant`, `hold`, and `cost_hint` take every key.
A record with no `fleet` applies in every fleet, and a record naming the fleet replaces an unscoped one of the same type.
A record is active when nothing supersedes it and `until` is absent or later; expiry needs no command.
`add` supersedes the active record of the same pool, type, and scope (a `day_target` only for the same `day`; any number of grants may be active).
The effective target is the active `ceiling`, else `target`, else 100 for a percent pool (none for an amount pool).
The effective cap is the active `cap` or none.
No value is clamped to 100.

## Writing Records

Traces To: R-BUD-007

`add` and `end` follow the grant guard: a caller outside herdr is the operator; a pane caller must be the live quartermaster or admiral, and every pane caller is refused for a `cap`, and for a `target`, `day_target`, `ceiling`, or `grant` on a `money: true` pool; refusal text is `budget decisions belong to the ...` naming the holder.
The guard prevents mistakes and is not a security boundary.
`add` takes `--source TEXT`, `--source-date DATE`, `--quartermaster-call`, `--until TIME|reset`, `--stop-scope all`, `--warn AMOUNT` (a `cap` on an amount pool; also appends a `warn`), `--due TIME|start+DURATION`, `--day DATE` (default today with a `defaulted` note; past refused), and `--scope-fleet`, `--agent`, `--model` (repeatable), `--effort`.
`--quartermaster-call` is allowed only for a `hold`, a `cost_hint`, a `warn`, a `grant` on a non-money pool, a `target` or `ceiling` within `small_adjustment_max_percent` of the current effective target with the due time unchanged, or a `day_target` for today within that many points of today's line.
A caller outside herdr may omit both source flags (source `operator command line`, with `defaulted` notes); a pane caller that omits both is refused.
A superseded record gives a `dropped` note with the id in `from`; a trailing `%` gives a `normalized` note; an unknown pool, type, value, or scope key is an error naming the candidates, never a guess.
`end ID` appends a record of the same pool, type, and scope with `supersedes` set and `until` now; `end POOL TYPE` works when exactly one active record matches.
Each write logs `budget_add` (`id`, `type`, `pool`, `value`, `name`) or `budget_end` (`id`, `name`).
`list` and `check-in` are open to every caller.

## Windows and Readings

Traces To: R-BUD-008, R-BUD-009, R-BUD-010

The meter reader accepts `used_percent` from 0 to 1000, `used_amount`, or `balance_amount` (the amount spent is taken from the pool's first balance); the reading `type` is the key printed.
A meter with no reset for a window not yet started prints the read time as `window_start` and read time plus window length as `resets_at`.
Window times within the tolerance (one hour, or a tenth of `window_hours` or of the reported length, if less) are the same time.
A meter may also print `resets_available` (integer), `resets_applicable` (boolean), and `resets_expire_at`; a wrong type makes the reading unreadable.
The `meter` event carries `free_resets`, `applicable`, and `free_expires` when printed.
`window POOL` prints `pool`, `state`, `start`, `resets_at`, `length_hours`, `expected_hours`, `read_at`, `drift`, and `early_reset`.

- `state` is `pending-start` when usage is 0 and `start` is within 15 minutes of the read time, else `started`; a pending window has no drift.
- `early_reset` is true when `start` moved later by more than the tolerance while the read time is more than the tolerance before the previous reading's `resets_at`.
- `drift` is the first that holds of `mismatch` (`resets_at - start` differs from `window_hours` by more than the tolerance; skipped with no `window_hours`), `moved` (`resets_at` moved with `start` unchanged), else `none`.
- A drift logs `window_drift` (`pool`, `drift`, `start`, `resets`) once per distinct drift and tells the quartermaster; while it lasts the window in force is that of the `last_no_drift` reading until its `resets_at` passes, then `window_hours` long ending at the reported `resets_at`.
A pool whose newest reading is unreadable, or whose last readable reading is older than `meter.max_age_seconds`, shows `status: unknown` or `stale` with its last reading; it is never dropped, and its usage is never taken as zero.
The watch counts consecutive failed reads; at `meter_down_reads` it logs `meter_down` (`pool`, `reason`), tells the quartermaster, and marks the pool down once per outage; the first good reading logs `meter_up`.
A tick that fails before its alerts are queued saves the pool's state as it was at tick start.
A `meter.command` change logs `meter_command` (`pool`, `name`).
The command allowlist is `skills/agent-fleet/references/meter-allowlist.yaml` (executables by base name with exact switches; it ships empty, so only the operator sets a command until entries are added); a quartermaster pane may set a command only when every word is allowed, else `the meter command <word> is not on the allowlist; the operator sets it`; the operator may set any command, and a command already in the policy is not rechecked on read.

## Lines and Projections

Traces To: R-BUD-011, R-BUD-012

One module computes the lines for the watch, check-in, and gate.
For a percent pool with effective target T:

1. B is the last local midnight, or the window start when later; S is 0 when B is the window start, else the `used` of the pool's `day_start` reading (`late_start` when that reading is over 15 minutes after B).
2. E is the next local midnight or `resets_at`, whichever is first.
3. P is the target's due time, or `resets_at` when none or later than the reset.
4. The weight W of an interval is its length less hours inside `quiet_hours` and whole dates in `quiet_days`; when the whole span B to P has no waking time, W is the plain length.
5. D = S + (T - S) * W(B, min(E, P)) / W(B, P), or T when B is at or past P; an active `day_target` for the date replaces D.
6. The mark at N is S + (D - S) * W(B, N) / W(B, min(E, P)), limited to D.
Pace is `used - mark`: `on the mark` within 1 point, else `over` or `behind`; flags `over_pace` and `behind_pace` use the policy percents, and an active `ceiling` never raises `behind_pace`.
An amount pool with an active `target` or `ceiling` is paced the same way in its own unit, with `over_pace` and `behind_pace` read as shares of T; it gets no `stop`, `breach`, or `floor`.
The projection range uses the rate over the last three hours from the `recent` readings: rate low and high are `(used - baseline -/+ step) / hours` (never below 0), and the projected range is `used + low * remaining` to `used + step + high * remaining`; `exhausts_at` is when the high projection reaches 100 (the cap, or the target when no cap, for amounts).
A baseline under three hours states `baseline_hours`; under one hour gives `projection: unknown`.
The result shows `rate_per_hour`, `projected`, and `projected_over`, `projected_miss`, or `on_track`.
No projection uses two readings alone.
The gate's window mark is `T * (now - start) / (resets_at - start)`, limited to 0 through T, from the same function.

## Check-In

Traces To: R-BUD-013

`fleet-budget check-in` prints, and writes to the pace result file (kind `agent-fleet-pace`, replaced whole), a document with `generated_at`, `records` (every active record), `pools`, and `alerts_today`.
Each pool entry holds `status` (`ok`, `stale`, `unknown`), `used`, `window`, `target`, `due`, `day_target`, `mark`, `pace`, `rate_per_hour`, `projected`, `flags` (`over_pace`, `behind_pace`, `reset_mismatch`, `stale`, `unknown`, `early_reset`, `stop_pending`), `last_window`, and `free_resets` (`available`, `applicable`, `expires_at`) when reported.
`shared: true` and `note: usage includes use outside the fleet` mark a shared pool.
`stop_pending` marks a pool at or past D whose `stop` marker is unset.
An amount pool shows `used`, `unit`, its budget, and thresholds.

## The Watch

Traces To: R-BUD-014, R-BUD-015, R-BUD-016, R-BUD-017

`fleet-budget watch` is a oneshot run every five minutes by a user timer.
It takes `budget-watch.lock` without waiting; if held, it gives a `skipped_locked` note and exits 0.
Each pool, in policy order, is handled independently: read the meter (stored in the `readings` map when the value changes and at each local day's first tick), compute the window, early and free resets, the lines, then raise alerts, deliver, and write the watch file.
An alert needing a current reading is skipped for a pool with none, and the run exits 1.

- `stop`: at or past D with no marker for the day and D; sends the stop text and sets the marker only when no delivery is blocked.
  The marker keeps its D; a new D differing by `restop_points` or more arms a new stop.
  A day that began at or past D sets the marker, logs `carried` (`pool`, `used`, `day_target`), and sends nothing.
- `breach`: past the effective cap, or with no cap past D plus `breach_margin_points`; logs `breach`, tells the quartermaster, writes one keyed alert file to the operator inbox, and runs `urgent_push`.
  A day that began past the line raises none.
- Stop recipients, each once: working member seats (the worker text, unless `stop_mode: hard`), the captain of each, and every live seat in `coordinators`.
  A captain, admiral, or quartermaster of any fleet, or a coordinator, is never counted as a member seat.
  The worker text says it is not the operator and tells the seat to finish its current unit (commit, gate, push, report), take nothing new, then close; captains and coordinators get the stop text (workers and routine subagents stop; leads keep coordinating and open no new seat).
  The quartermaster also gets the recipients and outcomes and relays to the operator.
- `floor`: a `coordination_only` pool gets no stop; at or past D, once per day and D, the quartermaster alone gets a report with usage, D, T, and the projected range.
  A `breach` there is raised only against an active cap.
- `jump`: usage rising more than `jump_points` over the previous sample logs `jump` (`pool`, `from`, `to`, `minutes`) and goes to the quartermaster and the captains of working member seats (the quartermaster alone when none works, or for a shared pool); never a stop; none for amount pools.
- Amount pools: `amount` at each alert share (once per window), `amount_warn` at a `warn` amount, and `amount_stop` at a `cap` (tells the quartermaster, writes the operator file, sends the stop text); a quiet-mode stop (`stop_scope: all`, or the cap's) tells every seat to do only landings, failures, and operator items.
  A `target` with no `cap` gets threshold alerts only.
- `spill`: a percent pool with `spills_to` at or past 100 logs `spill` (`pool`, `used`, `spills_to`) once per window and tells the captains of seats on the pool's `models` and the quartermaster; the quartermaster is told whether or not a seat works.
- `early_reset`: logged with `used_before` when usage before was above 0, with nothing sent for 0.
  `reset_usable` when `resets_applicable` and usage is within `reset_near_points` of 100 (or the high projection reaches it); `reset_expiring` when `resets_available` is above 0 and expiry is within `reset_expiry_days`.
- `window_end` (the new window starts later than the previous sample's) and `day_end` (the local date changed) log the unused share against the T and D kept in the previous sample, store `last_window`, send to nobody, and are skipped with no previous sample; a pool with no effective target logs no `window_end`.

Delivery goes through the daemon's sender; the book keys each alert and records each recipient's outcome: `delivered` and `missing` are settled; `blocked` or an error is resent next tick until delivered or the local day ends.
A change of outcome logs one `delivery` (`recipient`, `outcome`, and `pool` and `alert` for a budget alert); the book and markers keep only today and yesterday.
The first line of every alert names who was prompted and who relays; the `stop` event holds `pool`, `used`, `day_target`, `cap`, `prompted`, `relays`.
`watch --dry-run` decides everything and sends nothing: it prints `generated_at` and `alerts` (type, pool, values, text, would-be recipients), prompts no seat, writes no inbox file, runs no `urgent_push`, logs no alert, and keeps `last_sample`; it stores the readings and `meter` events a tick stores (marked `dry_run: true`), and takes the same lock and exit codes.
The setup check reports a policy that declares pools with no active budget-watch timer.
The watch state file (kind `agent-fleet-budget-watch`) holds `pools`, each with `last_sample`, `last_window`, `down`, `failures`, `book`, and markers; the records file (`agent-fleet-budget-records`) holds `records`; keys are never strings that join several fields.

## Notional Work Gate

Traces To: R-BUD-018, R-BUD-019

The gate alone opens a notional cloud seat; the watch never opens or closes one.
Rules 1 to 8 are in [Fleet Monitor](fleet-monitor.md#notional-gate).
Budget changes to them: an active `hold` matching the seat's name, model, and effort denies it before rule 3 (reason names the hold id and expiry or `standing`); grants come from active grant records, oldest first, with status and baseline kept in the monitor state `grants` map (`grant_start` is an audit copy); rule 8 counts a task as running while `in_progress` or `in_review`, not `blocked` (OQ-17g); rules 5 and 7 accept usage above 100.
Rule 7 uses the gate's window mark and a reset-eve line of `T - reserve_percent`; the rule 4 denial carries `grant_command` (`fleet-budget add grant <pool> <AMOUNT> --until <TIME> --quartermaster-call`); the output adds `cost_hint`.

## Seat Start

Traces To: R-BUD-020

`fleet_agents.py agent launch` and `relaunch` check budget before backend allocation.
With no quartermaster named in the policy nothing is checked.
Otherwise the seat's pools are those whose `members` match its name and kind; an active `hold` matching the agent, its `model`, `effort`, and the fleet refuses the start, and so does a model or effort outside `allowed_models`.
A refusal is exit `budget_refused` (15) naming the pool and rule.
The operator outside herdr may pass `--budget-override` to start anyway (each broken rule becomes a `warnings` record and a `budget_override` event); a pane caller that passes it is refused.
A dry run reports the refusal or warnings.
The notional gate applies the same hold and `allowed_models` rules.

## Cost Hints

Traces To: R-BUD-021

`hints POOL` prints, for each model and effort the pool's `cheap_models` or records name, the active `cost_hint` value, else the learned value (the median of the stored `burn` list, last ten measurements from notional burn checks), else says there is no hint and does not estimate.
A shared pool has only recorded hints.
The gate shows the hint when it answers.

## Backend Registry

Traces To: R-BND-001, R-BND-002

The registry `backends.yaml` (kind `agent-fleet-backend-registry`) is one host-wide file at `$XDG_CONFIG_HOME/agent-fleet/backends.yaml` (default `~/.config/agent-fleet/backends.yaml`), named by `backends.registry` in a fleet policy.
It is private configuration; the public repository ships only `backend-registry-schema.yaml` and `backend-registry-example.yaml`.
No entry, including `notes`, holds credentials or account identifiers.
Each entry is one local backend or one cloud account or plan.

- `name` (unique, `[a-z][a-z0-9_-]{0,31}`), `type` (`local` or `cloud`), `lanes` (at least 1; most threads at once across fleets), `status` (`available`, `reserved`, `away`, `suspect`; state machine in Backend Status below), `reserved_for`, `away_until`, `suspect_since`, `last_check_at`, `consecutive_failures`, and `set_by` and `set_at` of the last status change.
- Local only: `endpoint` (required), `models` (required, non-empty), optional `load` (`type` `prometheus` or `ollama_ps`, `path`, `metric` for prometheus).
- Cloud only: `tuis` (the TUIs the plan serves).
  An agent with no `backend` counts against the one cloud entry listing its kind; several entries means the agent's entry must name its backend.
- Both: `notes` (at most 500 characters; read by captains and the quartermaster, acted on by no tool) and `lane_limits`: list of `holder` (unique), `lanes` (at least 0; shown in wakes), `agents` (allocation; default `lanes`; enforced at seat start), and `ruling` (`<log-id>:<number>`).
The sum of limits need not equal `lanes`.
Policy keys: `backends.holders` (default the fleet name; the first with a limit wins), `backends.timeout_seconds` (default 3, bounds each load read).
The policy refuses `seats.local`.
`backend_check.every_seconds` (default 900, at least 60) and `backend_check.limit_seconds` (default 60, at least 1) govern the suspect check below.

## Agent Classification

Traces To: R-BND-003

`backends.local_backend` alone decides local versus cloud.
An agent is local only when its entry's `backend` names a readable `local` registry entry; every other agent (cloud entry, missing entry, unreadable registry, no `backend`, no entry) is cloud, so a fault can only block local notional work.
A cloud `backend` goes to the launch command only when the kind has a `backend` template; a local `backend` requires one.
The backend an agent runs on is recorded in `backend-seats.yaml` while it is live.

## Allocation at Seat Start

Traces To: R-BND-004, R-BND-005

The daemon never refuses a dispatch; wakes only inform.
`agent launch` and `relaunch` and the notional gate's local check enforce allocation.

- An entry's `backend` is a name or an ordered list of names; the tool computes, for each `available` backend, the fleet's room (its `agents` allocation minus its live agents recorded there), starts on the backend with the most room (ties: most room across fleets, then list order), and passes it through the kind's `backend` template.
  A backend with no `lane_limits` entry for the fleet is not checked.
- With no room it refuses with exit `target_not_ready` (14) naming each backend's allocation, live agents, and the quartermaster to ask.
  A relaunch onto the backend the agent already uses counts it as there.
- The operator outside herdr may pass `--over-allocation`; the tool logs `over_allocation` (`fleet`, `agent`, `backend`).
- If the registry or the live listing cannot be read, a checked start is refused naming what failed and the `--over-allocation` remedy.
- An agent started by other means is still counted, so the wake's `OVER LIMIT` mark shows it.

`backend-seats.yaml` (kind `agent-fleet-backend-seats`, host-wide, in the quartermaster's state folder, locked) holds `seats` of `fleet`, `agent`, `backend`, and `started_at`; every read prunes it against the live listing.

## Seats With No Entry

Traces To: R-BND-006

A live seat that no configured fleet names has no entry.
`seat_owner.place`, through `backend_seats.placement`, decides its fleet; the daemon wake, `usage`, and the start check all call it.

- A seat in `temp-agents.yaml` belongs to the recorded fleet; every other fleet's scope drops it.
- Any other seat in a fleet's captain scope (worker workspaces, watched names, watched panes) stays in it.
- Otherwise it belongs to the only configured fleet, or the single fleet of the other agents in its workspace, else it is unattributed: no fleet counts it, and wakes and `usage` list it by name.
- If any fleet's policy, hang watch, agents map, or `temp-agents.yaml` cannot be read, no seat is placed and a warning is given.

`temp-agents.yaml` (kind `agent-fleet-temp-agents`, beside `backend-seats.yaml`, locked) holds `agents` of `fleet`, `agent`, `pane`, `started_at`; a row matches a seat by both name and pane; every read with a live listing prunes dead rows (read-only `usage` only skips them); a row whose agent has an entry anywhere is ignored; recording again replaces the row, and another fleet's row is replaced only by the quartermaster or operator.
A seat with no entry uses the one cloud entry listing its TUI (else `unassigned`), via `backend_allocation.kind_backends`.

## Counting and Wake Section

Traces To: R-BND-007, R-BND-008

One `working` agent is one thread; idle uses none; subagents are counted by the captain.
A local backend's load is shown beside the count; Ollama's reading is `load unknown (<n> models loaded)`.
An unreadable value is `unknown`, never 0.
Every wake whose reasons include `work_pending` or `routine_duties` carries a `Backends:` section, built from one reading, with a line for each backend the fleet uses or has a limit on, one for `unassigned`, and `unattributed: agents <n> (<names>)` when seats are unattributed.
The heading says: do not dispatch past a limit, count your subagents, and with no spare thread leave ready work queued, which is not idleness.
Each line shows status, `load x of y` (local), `agents n (m working)`, `limit`, and `spare` (limit minus working, at least 0; `unknown` when unreadable; omitted with no limit; `OVER LIMIT` replaces it; a non-`available` backend shows status and no spare).
A wake with no backend line keeps only `Working agents: N, minimum M while ready work remains`.
An unreadable registry gives the degraded warning in place of the section.
`gates.min_other_agents_working` defaults to 1; it is a floor, backend limits come first, and a full fleet below it is not at fault.
Wake text, the kickoff seed, and the example captain `AGENTS.md` say "within backend limits"; a captain at its limits with ready work asks the quartermaster or escalates and does not exceed the limit.
A fleet is full when it has a limit or assigned worker and every backend it has a limit on or a worker names has no spare or a status other than `available`; the daemon then holds `work_pending` (logged `work-pending: fleet full`, consuming no cooldown), but not routine-duty or hang reasons.
The low-work wake still goes out when fullness cannot be shown (a worker with no `backend`, an available backend with no limit, or an unreadable limit, count, or registry).
No setting turns this off.

## Registry Tool

Traces To: R-BND-009, R-BND-010

`fleet_backends.py` is the one registry tool.
Read commands: `list [--type]`, `show NAME`, `validate`, `usage [--fleet NAME]`.
Mutating commands: `add NAME --type --lanes N [--ruling] [--status] [--notes] [--endpoint] [--model ...] [--tui ...]`, `set NAME KEY VALUE` (`lanes`, `status`, `notes`, `endpoint`, `type`, `models --model ...`, `load --type --path [--metric]`, `tuis --tui ...`), `unset NAME notes|load`, `limit NAME FLEET N --ruling`, `limit NAME FLEET --remove`, `limit NAME --move N --from F --to F --ruling` (atomic, total unchanged), and.
`remove NAME [--ruling]` (refused while an agent entry names it).
Each mutation validates before an atomic locked write, keeps comments, and logs an event (`backend_add`, `backend_set`, `backend_unset`, `backend_remove`, `backend_limit_set`, `backend_limit_move`, `backend_limit_remove`, with old and new values and any `ruling`, never the endpoint) to the `--fleet` fleet's log, else the first fleet with an admiral or quartermaster.
Without `--fleet` or `--registry`, a mutation resolves every configured fleet's registry path: an invalid policy gives exit 16 naming the fleet, differing paths give exit 10 listing each and asking for `--fleet` or `--registry`; one path is used, and with no fleet the host default.
Read commands never refuse for that: differing paths are read per file with a `registry` tag, an invalid policy gives `unknown` values and a `warnings` record, and `validate` reports both and exits 1.
Caller guard: outside herdr is the operator and allowed; otherwise the caller's pane must be the host's quartermaster role holder (the admiral, or the configured quartermaster); any other caller is refused `backend registry changes belong to the admiral or configured quartermaster (<name>)`.
With neither, only the operator may change it, with an `event_not_logged` warning.
The quartermaster changes `status`, `notes`, and `lane_limits` within `lanes`; `add`, `remove`, and `set lanes` need `--ruling LOG:N` unless the operator calls.
`usage` is read-only and prints, per backend, `lanes`, `working`, `spare` (`max(0, lanes - working)`), load, and per fleet `limit`, `allocation`, `live`, `working`, `spare`, `ready_tasks`, plus `unassigned` and `unattributed` summaries; unreadable values are `unknown`.
Resource authority covers one host only; cross-host coordination is the user's channel ([Fleet Roles](fleet-roles.md)).
The admiral, or a separate quartermaster, holds shared-resource authority (non-money grants, registry changes, reading timed check results); money pools, hard caps, allowances, reserves, and reset-eve windows stay operator-only.
With neither, shared allocations stay configured and requests go to the operator.

## Backend Status

Traces To: R-BND-001, R-BND-011

Machine: `backends.BACKEND`.
Each registry entry has one `status`; the owning module holds the table, and the quartermaster, the admiral, or the monitor changes it on the operator's behalf, with no status waiting on the operator, who may override any status (OQ-02).
Every change records `set_by` (an address) and `set_at`.

- `available`: a fleet with an allocation and room may start seats on it.
- `reserved`: only the fleet in `reserved_for` may use it; a missing `reserved_for` fails the schema.
- `away`: no fleet may use it until `away_until`, which is required; waits for that time.
- `suspect`: no fleet may use it; waits for a passed check or an operator.
- `available`, `reserved`, or `away` to `reserved` on `operator_reserves`: set `reserved_for`.
- `available` or `reserved` to `away` on `operator_reports_away`: set `away_until`.
- `away` to `away` on `reported_away_again`: replace `away_until`.
- `away` to `available` on `away_until_passed`: clear `away_until`.
- Any of the first three to `suspect` on `marked_suspect`: set `suspect_since`.
- `suspect` to `available` on `health_check_passed`: reset `consecutive_failures` to 0.
- `suspect` to `suspect` on `health_check_failed`: add 1 to `consecutive_failures`.
- `reserved` or `away` to `available` on `operator_releases`.
Setters: `available` by the quartermaster, the admiral, or the monitor on a passed check; `reserved` by the quartermaster or the admiral only; `away` by either of them or by the monitor on a detected usage cap with a known reset time; `suspect` by the monitor on repeated errors or by a captain flagging what its seats see.
Any other setter is refused with `status_not_allowed`.
A reader treats an `away` entry past its return time as `available` through one function, and the first command that holds the registry lock writes the transition.
An unreadable registry reports `registry_unreadable`, and `unknown` is not a status.

## Suspect Backend Check

Traces To: R-BND-011

The monitor checks each `suspect` backend every `backend_check.every_seconds`, within `limit_seconds` (OQ-01; a check never disturbs a running seat):

1. A seat on the backend completed a reply in the last 300 seconds: pass, no prompt.
2. Any seat on the backend working: skip.
3. Otherwise send one lowest-priority test prompt through the backend's gateway without queueing; no free slot skips.
4. A reply in time passes; an error or none is a real failure.

Each check logs `backend_check` (`backend`, `result` of `passed`, `failed`, `skipped`, and `cause` `seat_working` or `no_slot`).
A skip is not a failure.
Three real failures in a row alert the quartermaster once; the backend stays `suspect`.
