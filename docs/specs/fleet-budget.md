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

`agent-fleet/scripts/fleet_budget.py` (`fleet-budget`) is the one budget tool.
Subcommands: `add TYPE POOL [VALUE]`, `end ID`, `list [--all|--full]`, `check-in`, `watch [--dry-run]`, `window POOL`, and `hints POOL`.
`list` prints the active records under `records`; `--all` or `--full` prints the whole history.
Every subcommand derives the quartermaster's fleet from `$FLEET_MONITOR_FLEET` and takes no fleet switch.
Every budget event goes to the quartermaster's event log as an audit trail only; no tool reads a value back from it, so a log rotation carries no budget line forward and changes no decision.
Pools are declared once, in the quartermaster's policy.
Three host-wide files live in the quartermaster's state folder (default `~/.local/state/quartermaster/`): `budget-records.yaml` (written only by `add` and `end`), `budget-watch.yaml` (written only by `watch`), and `budget-watch.lock`.
Both YAML files are tool-maintained and repaired as the shared library says; an ambiguity is an error that leaves the file unchanged.
Exit 0 on success; 1 (`general_error`) when `check-in` or `watch` finds a pool stale or unknown, with the pool results in the document; 2 (`usage_error`) for a bad fleet or argument; 16 (`integrity_failure`) for a bad policy; 10 (`refused_retryable`) for a refused caller.

## Pools in Policy

Traces To: R-BUD-002, R-BUD-003

The `budget.pools[]` entries of the quartermaster's policy are the only pool declarations.
A captain fleet's policy names a pool and keeps a `fleet_override` entry where it lowers an allowance.
The quartermaster's policy is the one policy under `$XDG_CONFIG_HOME/agent-fleet/fleets/*/policy.yaml` that the captain's policy names as its quartermaster; none, several, or an undeclared pool name is an error naming the candidates.
A host with no fleet keeps pools in a budget-only policy: a `quartermaster` section, no `captains`, no `admiral`; the schema's fleet keys (`tick_seconds`, `captains`, `work`, `gates`, `stall`, `prompting`, `evergreen`, `log`, `hang_watch`) are then optional and a missing one takes its default.
The budget-only quartermaster is a lead recipient of each stop and does not count as a fleet, so it never turns a one-fleet host into two.
It runs the same one service, `fleet-monitor@<name>`, with only the budget features on, and the same stores and logs.
A pool declaration is a closed record under `budget.pools` (list of pool); `name` is required and every other key is optional, set with `fleet-monitor-policy set`.

- `name` (name, unique among pools).
- `unit`: `percent` (default) or `amount`.
- `money`: boolean, default false; a pool paid for with money, whose spending limits only the operator sets.
- `window_hours`: number, at least 1, in hours; the expected window length, checked by the window object.
- `meter` (record): `command` (argv, required in the record; the first word is the executable, and the command's words are never split by a shell), `step` (number, at least 0, default 1; the smallest change the meter reports), `timeout_seconds` (integer, at least 1; seconds), and `max_age_seconds` (integer, at least 1, default 1800; seconds).
  When `timeout_seconds` is omitted and every `members` entry names one TUI (compared ignoring case) whose built-in definition has `meter_timeout_seconds`, that value applies; otherwise 10, including a pool with no members or a member naming no TUI.
- `members`: list of record `name_pattern` (string; a regex over the whole herdr name) and `tui` (string), at least one key each; a seat is a member when one entry matches, and an entry with both keys needs both.
- `coordinators`: list of string (herdr names) told of every stop on the pool; default empty.
- `coordination_only`: boolean, default false; true when only captains and the quartermaster spend the pool.
- `shared`: boolean, default false; true when others outside the fleet spend it; a shared pool learns no cost hints, sends jumps only as below, and says its usage includes outside use.
- `spills_to` (string, the name of a declared amount pool, charged once this pool reaches 100) with `models` (list of string, required and non-empty with it, refused without; matched against the `model` of each seat's agent entry).
- `allowed_models`: list of record `model` (string, required) and `efforts` (list of string, optional); the only models and efforts any seat on the pool may use.
- `stop_scope`: `workers` (default) or `all` (every stop is quiet-mode).
- `stop_mode`: `finish` (default) or `hard`.
- `amount_alert_percents`: list of number; the pool's own alert shares, in place of the shared list.
- `allowance` and `fleet_override` (records): the keys are in [Notional Gate](fleet-monitor.md#notional-gate).

The shared `budget` mapping holds these optional keys.

- `breach_margin_points` (number, default 1), `jump_points` (5), `restop_points` (0.5), `reset_near_points` (5), and `reset_expiry_days` (3), all at least 0.
- `meter_down_reads` (integer, at least 1, default 3).
- `amount_alert_percents` (list of number, default `[50, 90]`).
- `over_pace_percent` (5), `behind_pace_percent` (15), and `small_adjustment_max_percent` (2), integers at least 0.
- `quiet_hours` (a quiet window, [Policy Format](fleet-monitor.md#policy-format)): no notional work opens inside it without a grant.
- `quiet_days` (list of date): local dates with no waking time.
- `pools` (list of pool).

`budget.grants` is refused with an error naming `fleet-budget add grant`; grants are records.
`urgent_push` under `admiral` or `quartermaster` is an optional argv ([Policy Format](fleet-monitor.md#policy-format); a missing key or an empty list turns it off) run without a shell, with the alert text as its last argument, ended after 30 seconds; a failure is booked under recipient `operator` and retried next tick, and the inbox file is written either way.

## Budget Records

Traces To: R-BUD-004, R-BUD-005, R-BUD-006

`budget-records.yaml` holds `records`, in write order.
A record holds:

- `id`: `<pool>-<type>-<compact local time of set_at>`, with `-2`, `-3` for records of the same pool and type set in the same second; never reused.
- `pool`, `type`, `value` (number, any size; absent for `hold`), `scope` (optional `agent`, `model` list, `effort`, `fleet`), `until`, `due`, `day`, `source` (`text` verbatim or `quartermaster call`, and `date`), `set_by` (`address`, `role`, `pane`), `set_at`, `supersedes`, and `stop_scope: all` (a `cap` only).
- `value` is required for every type but `hold`; `scope` is a mapping, empty by default; `until`, `due`, and `set_at` are local-offset timestamps; `source.text` is the operator's words verbatim on one line and `source.date` a local date; `set_by.role` is `quartermaster`, `admiral`, or `operator`, and `set_by.pane` is `HERDR_PANE_ID` and absent outside herdr.
- - `type`, one of these.
  - `target` (the usage by window end, standing until superseded).
  - `ceiling` (a target that is a limit, so using less is not a miss).
  - `day_target` (one local day on a percent pool; needs `day`, absent for every other type; `add` sets `until` to the end of that day).
  - `cap` (hard cap; the amount budget for an amount pool).
  - `grant` (notional seats may spend `value` more than the pool's usage at first use; needs `until`).
  - `hold` (no seat opens in scope; with no `until` it stands until `end`).
  - `cost_hint` (points per hour; the scope names exactly one model and may name an effort).
  - `warn` (amount pools only).
- `due`: for a `target` or `ceiling` on a percent pool, a local-offset time or `start+<hours>h`, counted from the window in force and held for every later window.
`target`, `day_target`, `cap`, `ceiling`, and `warn` take only the `fleet` scope key; `grant`, `hold`, and `cost_hint` take every key.
A record with no `fleet` applies in every fleet, and a record naming the fleet replaces an unscoped one of the same type.
A record is active when nothing supersedes it and `until` is absent or later; expiry needs no command.
`add` supersedes the active record of the same pool, type, and scope (a `day_target` only for the same `day`; any number of grants may be active).
The effective target is the active `ceiling`, else `target`, else 100 for a percent pool (an amount pool has none unless a `target` or `cap` names one); the due time comes from the same record.
The effective cap is the active `cap` or none.
No value is clamped to 100.

## Writing Records

Traces To: R-BUD-007

`add` and `end` follow the grant guard, in order:

1. A caller whose `HERDR_PANE_ID` is unset or empty is outside herdr and is the operator: allowed.
2. The quartermaster role holder is the configured quartermaster, else the admiral; with none, or conflicting names, no pane caller is allowed.
3. The holder's name is matched against live herdr names ignoring case (several matches are refused, naming the spellings); the caller's pane id must equal the matched pane exactly; when herdr cannot be reached or the name is not a live seat, the guard refuses.
4. Any other caller is refused with exit 10 (`refused_retryable`) and `budget decisions belong to the admiral or configured quartermaster (<name>)`, naming the holder, or `the operator` when none.

Step 3 is skipped, so every pane caller is refused, for a `cap`, and for a `target`, `day_target`, `ceiling`, or `grant` on a `money: true` pool.
The guard prevents mistakes and is not a security boundary.
`add grant` refuses an unknown pool, an amount outside 1 to 100 on a percent pool, and an `--until` that is not in the future; `end` of a grant sets its status to `revoked`.
`add` takes these switches.

- `--source TEXT` (folded to one line with a note).
- `--source-date DATE` (default today with a `defaulted` note).
- `--quartermaster-call`.
- `--until TIME|reset|reset:POOL` (a duration or timestamp; `reset` is the `resets_at` of the pool's last readable reading and is refused when there is none; `reset:POOL` is the same for another declared pool).
- `--stop-scope all`.
- `--warn AMOUNT` (a `cap` on an amount pool; also appends a `warn` with the cap's scope, `until`, and source, and logs `budget_add` for each).
- `--due TIME|start+DURATION` (a relative duration is stored in whole hours).
- `--day DATE` (default today with a `defaulted` note; past refused).
- `--scope-fleet`.
- `--agent`.
- `--model` (repeatable).
- `--effort`.
`--quartermaster-call` is refused, naming the operator's words as the remedy, for anything but a `hold`, a `cost_hint`, a `warn`, a `grant` on a non-money pool, a `target` or `ceiling` within `small_adjustment_max_percent` of the current effective target with the due time unchanged, or a `day_target` for today within that many points of today's line.
A caller outside herdr may omit both source flags (source `operator command line`, with `defaulted` notes); a pane caller that omits both is refused.
A superseded record gives a `dropped` note with the id in `from`; a trailing `%` gives a `normalized` note; an unknown pool, type, value, or scope key is an error naming the candidates, never a guess.
`end ID` appends a record of the same pool, type, and scope with `supersedes` set and `until` now; `end POOL TYPE` works when exactly one active record matches, else it errors with the matching ids.
Each write logs `budget_add` (`id`, `type`, `pool`, `value`, `name`) or `budget_end` (`id`, `name`).
`list` and `check-in` are open to every caller.

## Windows and Readings

Traces To: R-BUD-008, R-BUD-009, R-BUD-010

The meter reader accepts `used_percent` from 0 to 1000, `used_amount`, or `balance_amount` (numbers at least 0); the reading `type` is the key printed and `used` its value, and the `meter` event carries it in `data.used`.
A `balance_amount` reading keeps its type; the watch reports the amount spent as the pool's first balance of the window minus the current balance.
A `used_percent` lower than the previous one is accepted; a meter whose vendor returns alternating windows samples more than once and prints the highest reading of the window it reports.
A meter with no reset for a window not yet started prints the read time as `window_start` and read time plus window length as `resets_at`.
Window times within the tolerance (one hour, or a tenth of `window_hours` or of the reported length, if less) are the same time; a `meter` event for a change of window is written only beyond that tolerance, never for a pending window's moving times.
A meter may also print `resets_available` (integer at least 0), `resets_applicable` (boolean, or a whole-number count at least 0 read as false at 0 and true above), and `resets_expire_at` (a timestamp with a time zone); each is optional, and a wrong type makes the reading unreadable.
The `meter` event carries `free_resets` (integer), `applicable` (boolean), and `free_expires` (local-offset time) when printed, and a change in any is a change of the reading.
`window POOL` prints `pool` and the pace entry's `window` keys (`state`, `start`, `resets_at`, `length_hours`, `expected_hours`, `read_at`, `drift`, `early_reset`; types in [Check-In](#check-in)), derived from the current reading and the previous one (`latest_settled` in the monitor state `readings` map).

- `state` is `pending-start` when usage is 0 and `start` is at most 15 minutes before the read time, else `started`; a pending window has no drift, its times move with each reading, and its line runs from the read time to `resets_at` and takes effect when the window starts.
- `early_reset` is true when `start` moved later by more than the tolerance while the read time is more than the tolerance before the previous reading's `resets_at`; the new window is in force at once and this is not drift.
- `drift` is the first that holds of `mismatch` (`resets_at - start` differs from `window_hours` by more than the tolerance; skipped with no `window_hours`), `moved` (`resets_at` moved with `start` unchanged), else `none`.
- A drift logs `window_drift` (`pool`, `drift`, `start`, `resets`) once per distinct drift and tells the quartermaster, and `reset_mismatch` stays set until a reading shows no drift; while it lasts the window in force is that of the `last_no_drift` reading until its `resets_at` passes, then (or with no such reading) `window_hours` long ending at the reported `resets_at`, or the reported window when the pool has no `window_hours`; `check-in` prints it with the drift.
A pool whose newest reading is unreadable, or whose last readable reading is older than `meter.max_age_seconds`, shows `status: unknown` or `stale` with its last readable `used`, that reading's age, and the reason; the last readable reading is the newer of the monitor state's `latest_ok` and the watch's `last_sample`; it is never dropped, and its usage is never taken as zero.
The watch counts consecutive failed reads; at `meter_down_reads` it logs `meter_down` (`pool`, `reason`), tells the quartermaster, and marks the pool down once per outage, and failed reads before that, or while marked down, send nothing; the first good reading logs `meter_up` (`pool`), tells the quartermaster, and clears the mark; watch state written before failure counts existed is read as not down.
A tick that fails before its alerts are queued saves the pool's state as it was at tick start.
A `meter.command` change, the operator's included, logs `meter_command` (`pool`, `name`) with each argument shown as a single-line word.
A pool's `meter.command` runs as the user on every tick.
The command allowlist is `agent-fleet/references/meter-allowlist.yaml`, shipped with the skill and never written at run time: executables by base name, resolved on the installed path and never from the argument's own path, each with its switches and a closed value form per switch (none, a pool name, a number, or a closed set of words); only the skill's own readers and supported vendor tools are listed; it ships empty, so only the operator sets a command until entries are added.
Setting `meter.command` (a new pool included) applies the budget caller guard: the operator may set any command; the quartermaster pane may set one only when its first word is allowed and every later word is a switch the entry names or a value of that switch's form, matched exactly; every other caller is refused.
A content refusal reads `the meter command <word> is not on the allowlist; the operator sets it`, names the first failed word or switch, and leaves the policy unchanged.
A command already in the policy is not rechecked on read.

## Lines and Projections

Traces To: R-BUD-011, R-BUD-012

One module computes the lines for the watch, check-in, and gate.
For a percent pool with effective target T:

1. B is the last local midnight, or the window start when later; S is 0 when B is the window start, else the `used` of the pool's `day_start` reading (`late_start` when that reading is over 15 minutes after B).
2. E is the next local midnight or `resets_at`, whichever is first.
3. P is the target's due time, or `resets_at` when none or later than the reset.
4. The weight W of an interval is its length less hours inside `quiet_hours` and whole dates in `quiet_days`; an interval ending before it begins weighs 0; when the whole span B to P has no waking time, W is the plain length, but a part of a span that does have waking time keeps its zero weight.
5. D = S + (T - S) * W(B, min(E, P)) / W(B, P), or T when B is at or past P or S is at or past T; an active `day_target` for the date replaces D.
6. The mark at N is S + (D - S) * W(B, N) / W(B, min(E, P)), limited to D, and D when B is at or past P or S is at or past D.
Pace is `used - mark`: `on the mark` within 1 point, else `over` or `behind`; flags `over_pace` and `behind_pace` use `over_pace_percent` (the gate uses the same key) and `behind_pace_percent`, and an active `ceiling` never raises `behind_pace`.
An amount pool with an active `target` or `ceiling` is paced the same way in its own unit, with `over_pace` and `behind_pace` read as shares of T; it gets no `stop`, `breach`, or `floor`.
The projection range, made at E and at `resets_at`, uses the rate over the last three hours from the `recent` readings (the baseline is the reading in force three hours back, a value holding until the next reading; with none that far back, the earliest reading since the day's start): rate low and high are `(used - baseline -/+ step) / hours` (never below 0), and the projected range is `used + low * remaining` to `used + step + high * remaining`.
`exhausts_at` is when the high projection reaches 100 (the cap, or the target when no cap, for amounts), given only when that is before `resets_at`.
A baseline under three hours states `baseline_hours`; under one hour gives `projection: unknown`.
The result shows `rate_per_hour`, `projected`, and `projected_over`, `projected_miss`, or `on_track` (a range that holds the compared line is `on_track`).
No projection or flag uses two readings alone, except the `jump` alert.
The gate's window mark is `T * (now - start) / (resets_at - start)`, limited to 0 through T, from the same function.

## Check-In

Traces To: R-BUD-013

`fleet-budget check-in` prints, and writes to the pace result file (kind `agent-fleet-pace`, replaced whole; the daemon's hourly `budget_check_in` feature runs it), a document of the keys below after `schema` and `kind`; every record is closed.

- `generated_at` (instant, required).
- `records` (list of budget record, required): every active record, each in the shape of [Budget Records](#budget-records).
- `pools` (list of pool entry, required): one entry per declared pool, in policy order.
- `alerts_today` (list of alert, required, may be empty): each alert of the local day from the watch book, with `at` (instant, the book alert's `created_at`), `kind`, `pool`, `text`, `state`, and `recipients` (list of record `recipient` and `outcome`), all as the [Watch State](#watch-state) states them.

A pool entry holds these keys.

- `pool` (name), `status` (`ok`, `stale`, or `unknown`), `unit` (`percent` or `amount`), and `flags` (list of `over_pace`, `behind_pace`, `reset_mismatch`, `stale`, `unknown`, `early_reset`, `stop_pending`; empty when none), all required.
- `flag` (string, optional): the first of `flags`, present exactly when `flags` is not empty.
- `used` (number, at least 0, in the pool's unit; optional): the last readable value, absent when the pool has never had a readable reading, and never taken as 0.
- `age_seconds` (number, at least 0; optional) and `reason` (optional): the age of the reading behind `used` and why the status is not `ok`; `reason` is `stale`, `no_reading`, or a meter error code (`command_failed`, `command_timeout`, `invalid_output`).
- `window` (record, optional; absent with no readable reading): `state` (`pending-start` or `started`), `start`, `resets_at`, and `read_at` (instants), `length_hours` (number, hours), `expected_hours` (number, hours; absent when the pool has no `window_hours`), `drift` (`mismatch`, `moved`, or `none`), and `early_reset` (boolean).
- `target` (number; the effective target T), `due` (instant; the target's due time resolved against the window in force), `day_target` (number; D), `mark` (number), and `pace` (`on the mark`, `over`, or `behind`), each absent when the pool has no line.
- `late_start` (boolean, only ever `true`): present when S came from a `day_start` reading over 15 minutes after B.
- `rate_per_hour` (record `low` and `high`, numbers at least 0, points per hour) and `projected` (record `day`, the range at E, and `window`, the range at `resets_at`; each a record of `low`, `high`, numbers, and `verdict`, `projected_over`, `projected_miss`, or `on_track`), both absent without a projection.
- `exhausts_at` (instant, optional): present only when the high projection reaches 100 before `resets_at`.
- `baseline_hours` (number, hours, optional): present when the baseline is under three hours.
- `projection` (string, only ever `unknown`; optional): present when the baseline is under one hour, with `rate_per_hour` and `projected` absent.
- `last_window` (record, optional): `at` (instant), `used`, `target`, and `short` (numbers, at least 0).
- `free_resets` (record, optional; present when the meter printed any value): `available` (integer, at least 0), `applicable` (boolean), and `expires_at` (instant), each absent when not printed.
- `shared` (boolean, only ever `true`) and `note` (string, `usage includes use outside the fleet`), present together on a shared pool.
- `budget` (number; the cap's value, else the target's) and `thresholds` (list of record `percent` and `amount`, numbers; empty when there is no budget), on an amount pool.

`stop_pending` marks a pool at or past D whose `stop` marker is unset.
An amount pool with no active `target` or `cap` has none of the day line, mark, pace, `behind_pace` and `over_pace` flags, or projections.

## The Watch

Traces To: R-BUD-014, R-BUD-015, R-BUD-016, R-BUD-017

`fleet-budget watch` is a oneshot that the daemon's `budget_watch` feature runs every five minutes by default ([Features](fleet-monitor.md#features)).
It takes `budget-watch.lock` without waiting; if held, it gives a `skipped_locked` note and exits 0.
Each pool, in policy order, is handled independently: read the meter (stored in the `readings` map when the value changes and at each local day's first tick), compute the window, early and free resets, the lines, then raise alerts, deliver, and write the watch file.
An alert needing a current reading is skipped for a pool with none, and the run exits 1.

- `stop`: at or past D with no marker for the local date, the window in force, and D; sends the stop text and sets the marker only when no delivery is blocked.
  The marker keeps its D; a new D differing by `restop_points` or more arms a new stop.
  A day that began at or past D sets the marker, logs `carried` (`pool`, `used`, `day_target`), and sends nothing.
- `breach`: past the effective cap, or with no cap past D plus `breach_margin_points`; logs `breach`, tells the quartermaster, writes one keyed alert file to the operator inbox named by `quartermaster.operator_inbox` (`class` the event name, `key` the pool, the day, and the cap or D; once per day and cap or D, with the `restop_points` rule), and runs `urgent_push`.
  A day that began past the line raises none.
- Stop recipients, each once: working member seats (the worker text, unless `stop_mode: hard`), the captain of each (found as the hang watch finds it; see [Captain Lookup and Seat Names](fleet-monitor.md#captain-lookup-and-seat-names)), and every live seat in `coordinators`.
  A captain, admiral, or quartermaster of any fleet, or a coordinator, is never counted as a member seat.
  The worker text says it is not the operator and tells the seat to finish its current unit (commit, gate, push, report), take nothing new, then close (for a shared pool, also that usage includes outside use); it goes to working member seats for every `stop` and `amount_stop`, a quiet-mode stop included.
  Captains and coordinators get the stop text, which says it is not the operator, names the pool, usage, and D, says workers and routine subagents stop, leads keep coordinating and open no new seat on the pool, the quartermaster's work is not stopped, and the quartermaster relays a request for a grant (for a shared pool, also that usage includes outside use).
  The quartermaster also gets the recipients and outcomes and relays to the operator.
  With `stop_mode: hard`, every recipient gets the stop text.
- `floor`: a `coordination_only` pool gets no stop; at or past D, once per day and D, the quartermaster alone gets a report with usage, D, T, and the projected range at E and at `resets_at`, saying the range is what coordination alone reaches.
  A `breach` there is raised only against an active cap.
- `jump`: usage rising more than `jump_points` over the previous sample logs `jump` (`pool`, `from`, `to`, `minutes`) and goes to the quartermaster and the captains of working member seats (of every live member seat when none works; the quartermaster alone when no member is live).
  On a shared pool it goes to those of working members, or the quartermaster alone when none works, never to every live member; never a stop; none for amount pools; the previous sample is `last_sample` in the watch state.
- Amount pools: the budget is the active `cap`'s value, else the `target`'s; `amount` (`pool`, `percent`, `spent`) at each alert share of it (the pool's own, else the shared list), `amount_warn` (`pool`, `warn`, `spent`) at a `warn` amount, and `amount_stop` at a `cap` (tells the quartermaster, writes the operator file, sends the stop text); each tells the quartermaster and fires once per window.
  A quiet-mode stop (`stop_scope: all`, or the cap's) goes to the same recipients and says every seat, captains and coordinators included, does only landings, failures, and operator items and opens no new seat on the pool, and that the quartermaster relays a request for more.
  A `target` with no `cap` gets threshold alerts only.
- `spill`: a percent pool with `spills_to` at or past 100 logs `spill` (`pool`, `used`, `spills_to`) once per window and tells the captains of live seats that herdr reports `working` and whose agent entry's `model` is in the pool's `models`, and the quartermaster, whether or not a seat works; the text says further use of those models charges the named amount pool and that the captain moves its seats off them or asks for a grant on that pool.
- `early_reset`: when usage before was above 0, logged once for the ended window (`pool`, `used_before`, `read_at`) and told to the quartermaster with the previous usage and the new `resets_at`; with usage 0 nothing is sent and no marker is set.
  `early_reset` and `window_end` are judged against the watch's `last_sample`, so with no previous sample neither is raised.
  `reset_usable` (percent pools; `pool`, `used`, `available`, `resets`; once per window) when `resets_applicable` and usage is at or past `100 - reset_near_points` (or the high projection at `resets_at` reaches 100); `reset_expiring` (`pool`, `available`, `expires`; once per local day) when `resets_available` is above 0 and expiry is within `reset_expiry_days`; both tell the quartermaster, a meter printing neither value gets neither, and the quartermaster, not the watch, applies a reset.
- `window_end` (the window in force starts later than the previous sample's by more than the tolerance, and the previous window was not pending) logs `pool`, `used`, `target`, and `short` = `max(0, target - used)`.
- `day_end` (percent pools only; the first tick of a new local date) logs `pool`, `used`, and `day_target`.
  Both log the unused share against the T and D kept in the previous sample (an amount pool's `used` is the amount spent), store `last_window`, send to nobody, and are skipped with no previous sample, and a dry run logs neither.
  A pool with no effective target logs no `window_end`.

A pool whose meter is stale or unknown sends one budget alert to the quartermaster, through the delivery below, on the first such run of each local day and on the first run that recovers; a daily marker in the watch state keeps each to one.
Delivery goes through the daemon's sender; the book keys each alert and records each recipient's outcome: `delivered` and `missing` are settled; `blocked` or an error is resent next tick until delivered or the local day ends.
A change of outcome logs one `delivery` (`recipient`, `outcome`, and `pool` and `alert` for a budget alert, `topic` for a native channel; `missing` names a recipient herdr no longer knows); `outcome` is one of `delivered`, `blocked`, `missing`, `refused`, `unknown`, or an error code, for budget and native sends alike; the book and markers keep only today and yesterday.
A budget alert record holds `state` (`pending`, `partly_delivered` once some recipients are reached, `delivered`, or `abandoned` when the alert's age limit, its watch window, passes first; the last two are final), `recipients` (each `recipient`, `outcome`, `exit_code`), and `steps_done` (from `logged` and `inbox`); it is `delivered` only when every recipient is reached and the `logged` and `inbox` steps are done.
A recipient's `outcome` is made from the send outcome: `sent` gives `delivered`, `queued` gives `queued`, `target_missing` and `target_invalid` give `missing`, a refusal gives `blocked`, and any other outcome gives `error`.
The first line of every alert names who was prompted and who relays; the `stop` event holds `pool`, `used`, `day_target`, `cap` (null for none), `prompted` (addresses, empty for nobody), `relays` (the quartermaster's address).
`watch --dry-run` decides everything and sends nothing: it prints `generated_at` and `alerts` (type, pool, values, text, would-be recipients; `already_sent: true` for one sent today), prompts no seat, writes no inbox file, runs no `urgent_push`, logs no alert, keeps `last_sample`, and leaves `budget-watch.yaml` and the record store unchanged.
It stores the readings and `meter` events a tick stores (a stored reading carries `dry_run: true` and is read like any other, except as a jump baseline, which keeps the sample from before the dry run; with no watch state the baseline is `latest_live`), and takes the same lock and exit codes.
`watch` and `check-in` need no unit of their own: they are the daemon's `budget_watch` and `budget_check_in` features, and the setup guide says how to switch over from another watcher.
The setup check reports a policy that declares pools with `budget_watch` off.
The watch state file is defined in [Watch State](#watch-state), and the records file (`agent-fleet-budget-records`) holds `records`; keys are never strings that join several fields.

## Watch State

Traces To: R-BUD-014, R-BUD-016, R-BUD-017

`budget-watch.yaml` (kind `agent-fleet-budget-watch`) holds `schema`, `kind`, and `pools` (map of pool name to pool state, required, empty before the first run).
A pool state is a closed record whose keys are all optional; an absent key is unset.

- `last_sample` (record): `used` (number, at least 0; the amount spent for an amount pool), `read_at` (instant), and `window` (record `state`, `pending-start` or `started`, with `start` and `resets_at`, instants), required; `target` (number; T) and `day_target` (number; D), optional, kept for `window_end`, `day_end`, and the jump baseline.
- `last_window` (record `at`, `used`, `target`, `short`): the same record the pace file shows.
- `down` (boolean, only ever `true`): the meter is marked down; absent reads as not down, as does a state written before failure counts existed.
- `failures` (integer, at least 0): consecutive failed reads; absent reads as 0.
- `book` (list of alert): the book of [The Watch](#the-watch), holding only today and yesterday.
- `markers` (list of marker): the once-only guards of [The Watch](#the-watch), holding only today and yesterday.

An alert holds these keys, all required unless marked optional.

- `kind`: `stop`, `breach`, `floor`, `jump`, `amount`, `amount_warn`, `amount_stop`, `spill`, `early_reset`, `window_drift`, `meter_down`, `meter_up`, `meter_stale`, `meter_unknown`, `meter_recovered`, `reset_usable`, or `reset_expiring`.
- `day` (date; the local date the alert is for) and `created_at` (instant).
- `window` (record `start` and `resets_at`, instants; the window in force).
- `scope` (string, optional): the fleet name when a fleet-scoped record set the line; absent otherwise.
- `line` (number, optional): the D, cap, or threshold the alert fired for, which the `restop_points` rule compares.
- `values` (map of string to number or string): the figures the text states.
- `text` (string) and `worker_text` (string, optional; the worker stop text).
- `recipients` (list of record): `recipient` (address), `role` (`worker` or `lead`; a `worker` gets `worker_text` when present), `outcome` (`delivered`, `queued`, `blocked`, `missing`, or `error`, from the send outcome as stated above), and `exit_code` (integer, optional).
- `steps_done` (list of `logged` or `inbox`).
- `state`: `pending`, `partly_delivered`, `delivered`, or `abandoned`.

A marker holds `kind` (an alert kind that fires once: `stop`, `breach`, `floor`, `amount`, `amount_warn`, `amount_stop`, `spill`, `early_reset`, `reset_usable`, `reset_expiring`, `meter_stale`, `meter_unknown`, or `meter_recovered`), `day` (date; the local date it was last observed), `window` (record `start` and `resets_at`, optional; absent for a once-per-day kind), and `line` (number, optional; D, the cap, the warn amount, or the alert share for `amount`).
A marker tied to a window takes today's date on each tick while that window is still the last sample's window.

## Notional Work Gate

Traces To: R-BUD-018, R-BUD-019

The gate alone opens a notional cloud seat; the watch never opens or closes one.
The watch alerts for directed and notional seats; the gate decides only notional ones.
Rules 1 to 8 are in [Fleet Monitor](fleet-monitor.md#notional-gate).
Budget changes to them: an active `hold` matching the seat's name, model, and effort denies it before rule 3 (reason names the hold id and expiry or `standing`).
Grants come from active grant records whose scope matches the pool and seat, oldest first (a grant's model scope replaces `cheap_models` for rule 6), with status and baseline kept in the monitor state `grants` map under the record id (`grant_start` is an audit copy); rule 8 counts a task as running while `in_progress` or `in_review`, not `blocked` (OQ-17g); rules 5 and 7 accept usage above 100.
Rule 7 uses the gate's window mark and a reset-eve line of `T - reserve_percent`; the rule 4 denial carries `grant_command` (`fleet-budget add grant <pool> <AMOUNT> --until <TIME> --quartermaster-call`); the output adds `cost_hint`, null when no hint exists.

## Seat Start

Traces To: R-BUD-020

`fleet_agents.py agent launch` and `relaunch` check budget before backend allocation.
With no quartermaster named in the policy nothing is checked.
Otherwise the policy and record store are read, and an error reading either refuses the start.
The seat's pools are those whose `members` match its name and kind, leaving out a pool that names the agent among its `coordinators`; an active `hold` matching the agent, its `model`, `effort`, and the fleet refuses the start, and so does a model or effort outside `allowed_models`.
A refusal is exit `budget_refused` (15) naming the pool and rule: a hold names its id and its expiry or `standing`; an allowed-models refusal names the allowed models and efforts, and an agent entry with no `model` counts as outside the list.
The operator outside herdr may pass `--budget-override` to start anyway (each broken rule becomes a `warnings` record and a `budget_override` event with `fleet`, `agent`, `pool`, `reason`); a pane caller that passes it is refused.
A dry run reports the refusal or warnings and starts nothing.
The notional gate applies the same hold and `allowed_models` rules.

## Cost Hints

Traces To: R-BUD-021

`hints POOL` prints, for each model and effort the pool's `cheap_models` or records name, the active `cost_hint` value (`source: record`), else the learned value (`source: learned`; the median of the stored `burn` list, last ten measurements from notional burn checks), else says there is no hint and does not estimate.
Each burn measurement is the rise divided by the seats that ran and the hours of the check period, and logs `burn` (`pool`, `model`, `effort`, `points_per_hour`).
A shared pool has only recorded hints.
The gate shows the hint when it answers, and a captain may run `hints` before declaring a seat.

## Backend Registry

Traces To: R-BND-001, R-BND-002, R-BND-012

The registry `backends.yaml` (kind `agent-fleet-backend-registry`; one top-level `backends` key holding the entry list) is one host-wide file at `$XDG_CONFIG_HOME/agent-fleet/backends.yaml` (default `~/.config/agent-fleet/backends.yaml`), named by `backends.registry` in a fleet policy.
It is private configuration; the public repository ships only `backend-registry-schema.yaml` and `backend-registry-example.yaml`.
No entry, including `notes`, holds credentials or account identifiers.
Each entry is one local backend or one cloud account or plan.

- `name` (unique, `[a-z][a-z0-9_-]{0,31}`), `type` (`local` or `cloud`), `lanes` (required integer, at least 1; most threads at once across fleets), `status` (`available`, `reserved`, `away`, `suspect`; state machine in Backend Status below), `reserved_for`, `away_until`, `suspect_since`, `last_check_at`, `consecutive_failures`, and `set_by` and `set_at` of the last status change.
- Local only: `endpoint` (required), `models` (required, non-empty list of strings), optional `load` (mapping; `type` `prometheus` or `ollama_ps` and `path` required, the path appended to `endpoint`; `metric`, required for prometheus, the gauge whose value is the number of requests in flight).
- Cloud only: optional `tuis` (the TUIs the plan serves).
  Each API key has its own entry, named without the key, and an entry never holds the key.
  An agent with no `backend` counts against the one cloud entry listing its kind; several entries mean the agent's entry must name its backend and validation reports that; an agent counted with no entry or several is `unassigned` and is never guessed from its model.
- Both: optional `notes` (at most 500 characters; read by captains and the quartermaster, acted on by no tool, printed by `usage` and `show`, omitted from wakes) and optional `lane_limits`: list of `holder` (string, unique), `lanes` (integer at least 0; shown in wakes), `agents` (integer at least 0; allocation; default `lanes`; enforced at seat start), and `ruling` (`<log-id>:<number>`, naming the quartermaster's, admiral's, or acting captain's decision log).
The sum of limits need not equal `lanes`.
Budgets stay in the budget pools; the registry holds thread limits only.
A limit or status belongs in its own key, which wins over `notes`.
The number of configured fleets grants a captain no implicit authority.
Load and health checks read a host's status or metrics endpoint and never its system journal or service logs, which can hold secrets such as partial API keys.
Policy keys: `backends.holders` (default the fleet name; the first with a limit wins), `backends.timeout_seconds` (integer at least 1, default 3, bounds each load read).
The `fleet_monitor_policy.py backends` subcommands are removed with no alias.
The policy refuses `seats.local`, with no fallback, no conversion from the old backend list, and no `local` subcommand.
`backend_check.every_seconds` (default 900, at least 60) and `backend_check.limit_seconds` (default 60, at least 1) govern the suspect check below.

## Agent Classification

Traces To: R-BND-003

`backends.local_backend` alone decides local versus cloud.
An agent is local only when its entry's `backend` names a readable `local` registry entry; every other agent (cloud entry, missing entry, unreadable registry, no `backend`, no entry) is cloud, so a fault can only block local notional work.
A backend template lives in the kind's `setting_args`; a cloud `backend` goes to the launch command only when the kind has one, and a local `backend` requires one.
The backend an agent runs on is recorded in `backend-seats.yaml` while it is live; it is the only record of which backend a multi-backend agent runs on.

## Allocation at Seat Start

Traces To: R-BND-004, R-BND-005

The daemon never refuses a dispatch; wakes only inform.
`agent launch` and `relaunch` and the notional gate's local check enforce allocation.

- An entry's `backend` is a name or an ordered list of names, and every backend in the list must serve that agent; with none named, the unique cloud entry listing its TUI is used and several matches refuse; the tool computes, for each `available` backend, the fleet's room (its `agents` allocation minus its live agents recorded there), starts on the backend with the most room (ties: most room across fleets, then list order), and passes it through the kind's `backend` template.
  A backend with no `lane_limits` entry for the fleet is not checked.
- With no room it refuses with exit `target_not_ready` (14) naming each backend's allocation, live agents, and the quartermaster to ask.
  A relaunch onto the backend the agent already uses counts it as there.
- The operator outside herdr may pass `--over-allocation`; the tool logs `over_allocation` (`fleet`, `agent`, `backend`) to the quartermaster's event log.
- If the registry or the live listing cannot be read, a checked start is refused naming what failed and the `--over-allocation` remedy, and `backend-seats.yaml` is unchanged.
- An agent started by other means is still counted, from its entry's single backend, else its kind's one cloud entry, else as `unassigned`, so the wake's `OVER LIMIT` mark shows it.

`backend-seats.yaml` (kind `agent-fleet-backend-seats`, host-wide, in the quartermaster's state folder, locked) holds `seats` of `fleet`, `agent`, `backend`, and `started_at`; every read prunes it against the live listing.

## Seats With No Entry

Traces To: R-BND-006

A live seat that no configured fleet names, as a reserved name, an agents-map entry, or a `backend-seats.yaml` agent, has no entry.
`seat_owner.place`, through `backend_seats.placement`, decides its fleet; the daemon wake, `usage`, and the start check all call it.

- A seat in `temp-agents.yaml` belongs to the recorded fleet; every other fleet's scope drops it.
- Any other seat in a fleet's captain scope (worker workspaces, watched names, watched panes) stays in it.
- Otherwise it belongs to the only configured fleet, or the single fleet that names the other agents in its workspace or holds them in scope, else it is unattributed: no fleet counts it, and wakes and `usage` list it by name.
- A workspace-placed seat takes the fleet that names the other agents in its workspace or holds them in scope, counted only when exactly one fleet results.
- If any fleet's policy, hang watch, agents map, or `temp-agents.yaml` cannot be read, no seat is placed: out-of-scope seats are uncounted, a warning is given in wakes, `usage`, and launch and relaunch stderr, and the start check goes on without placement.

`temp-agents.yaml` (kind `agent-fleet-temp-agents`, beside `backend-seats.yaml`, locked) holds `agents` of `fleet`, `agent`, `pane`, `started_at`; a row matches a seat by both name and pane; every read with a live listing prunes dead rows (read-only `usage` only skips them); a row whose agent has an entry anywhere is ignored; recording again replaces the row, and another fleet's row is replaced only by the quartermaster or operator; any other replacement is refused naming the recorded fleet.
`fleet_agents.py agent temp` refuses a seat that is not live and a seat that has an agents-map entry.
A seat with no entry uses the one cloud entry listing its TUI (else `unassigned`), via `backend_allocation.kind_backends`.

## Counting and Wake Section

Traces To: R-BND-007, R-BND-008, R-MON-028

One `working` agent is one thread; idle uses none.
The working-agent count is the seats plus their running and waiting subagents, read read-only from the TUI's own subagent records ([Generated Commands and TUI Definitions](fleet-config.md#generated-commands-and-tui-definitions)) for every seat in the captain's scope; a kind with no reader, or a record that cannot be read, gives `unknown`, never 0.
Running subagents count for the gate, the alarm, the outcome check, lane use, and refusing a seat start at the lane limit; waiting ones count for the gate, the alarm, and the outcome check only, and stop counting after `subagents.waiting_seconds`; wakes show the split.
A local backend's load is shown beside the count; Ollama's reading is `load unknown (<n> models loaded)`.
An unreadable value is `unknown`, never 0.
Every wake whose reasons include `work_pending` or `routine_duties` carries a `Backends:` section, built from one reading, with a line for each backend the fleet uses or has a limit on, one for `unassigned`, and `unattributed: agents <n> (<names>)` when seats are unattributed, the names comma-separated in herdr order.
The heading says: do not dispatch past a limit, count your subagents, and with no spare thread leave ready work queued, which is not idleness.
Each line shows status, `load x of y` (local), `agents n (m working)`, `limit`, and `spare` (limit minus working, at least 0; `unknown` when unreadable; omitted with no limit; `OVER LIMIT` replaces it; a non-`available` backend shows status and no spare).
Every `Backends:` section starts with the line `Working agents: N, minimum M while ready work remains`, including a section that also has backend lines, and a wake with no backend line keeps only that line.
An unreadable registry gives the degraded warning in place of the section.
`gates.min_other_agents_working` defaults to 1; it is a floor, backend limits come first, and a full fleet below it is not at fault, and the under-dispatch alarm and the captain's own alarm step use the same setting and count no full fleet.
Wake text, the kickoff seed, and the example captain `AGENTS.md` say "within backend limits"; a captain at its limits with ready work asks the quartermaster or escalates and does not exceed the limit.
A fleet is full when it has a limit or assigned worker and every backend it has a limit on or a worker names has no spare or a status other than `available`; the daemon then holds `work_pending` (logged `work-pending: fleet full`, consuming no cooldown), but not routine-duty or hang reasons; the hourly wake still goes out and lists an empty board when applicable.
A held reason fires on the first eligible tick after capacity frees if the captain is idle and the low-work state still holds, and a held backlog review fires once after release when the fleet stays below its minimum with no ready work; a wake delivered for another reason meanwhile does not delay the release.
The low-work wake still goes out when fullness cannot be shown (a worker with no `backend`, an available backend with no limit, or an unreadable limit, count, or registry).
No setting turns this off.

## Registry Tool

Traces To: R-BND-009, R-BND-010

`fleet_backends.py` is the one registry tool.
Read commands: `list [--type local|cloud]` (prints the entries in YAML with limits and notes), `show NAME`, `validate`, `usage [--fleet NAME]`.
The mutating commands are these.

- `add NAME --type --lanes N [--ruling] [--status] [--notes] [--endpoint] [--model ...] [--tui ...]` (`status` defaults to `available`).
- `set NAME KEY VALUE` (`lanes`, `status`, `notes`, `endpoint`, `type`, `models --model ...` replacing the list, `load` with exactly one `--type` plus `--path [--metric]`, `tuis --tui ...` replacing the list; a duplicate `add` name is refused, naming `set`).
- `unset NAME notes|load`.
- `limit NAME FLEET N --ruling`.
- `limit NAME FLEET --remove`.
- `limit NAME --move N --from F --to F --ruling` (atomic, total unchanged; refused when the source fleet has no limit or one below N).
- `remove NAME [--ruling]` (refused while an agent entry names it, listing the agents).
Each mutation validates before an atomic locked write, keeps comments and untouched keys, leaves the registry untouched when invalid, and logs an event (`backend_add`, `backend_set`, `backend_unset`, `backend_remove`, `backend_limit_set`, `backend_limit_move`, `backend_limit_remove`, with old and new values and any `ruling`, never the endpoint) to the `--fleet` fleet's log, else the first fleet with an admiral or quartermaster.
Without a derived fleet or `--registry`, a mutation resolves every configured fleet's registry path: an invalid policy gives exit 16 naming the fleet, differing paths give exit 10 listing each and asking for `--registry` or `FLEET_MONITOR_FLEET`; one path is used, and with no fleet the host default.
Read commands never refuse for that: differing paths are read per file with a `registry` tag, an invalid policy gives `unknown` values and a `warnings` record naming the fleet and its error, and `validate` reports both and exits 1 (`general_error`); an explicit `--registry` read keeps plain output with no tags or warnings, and a placement failure adds `seats_not_placed` with its reason.
`validate` checks the schema and every configured fleet's agent entries for unknown backend names; every command except `add`, `list`, `validate`, and `usage` refuses an unknown backend name and lists the known ones.
Anyone may run the read commands (`list`, `show`, `validate`, `usage`); the caller guard applies only to commands that change the registry.
Caller guard (`HERDR_PANE_ID` against live herdr state; unset or empty is the outside operator): outside herdr is the operator and allowed; otherwise the caller's pane must be the host's quartermaster role holder (the admiral, or the configured quartermaster); any other caller is refused `backend registry changes belong to the admiral or configured quartermaster (<name>)`.
With neither, only the operator may change it, with an `event_not_logged` warning.
The quartermaster changes `status`, `notes`, and `lane_limits` within `lanes`; `add`, `remove`, and `set lanes` need `--ruling LOG:N` unless the operator calls.
`usage` is read-only, reads the registry, every fleet's policy and agent entries, every task board, and the live herdr listing, covers every configured fleet unless `--fleet` names one, and prints, per backend, `lanes`, `working`, `spare` (`max(0, lanes - working)`), load, and per fleet `limit` (null or omitted when unset), `allocation`, `live`, `working`, `spare`, `ready_tasks` (actionable unblocked `pending` tasks), plus `unassigned` and `unattributed` summaries.
Unreadable values are `unknown`.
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
