# Fleet Budget

## Overview

This specification defines how the fleet records, reads, paces, and enforces the budget of each usage pool: one append-only record store for the operator's pacing and cost rules, one reading of each pool's window, day lines and projections that respect whole-percent meters, and a five-minute watch that alerts the right agents.
It builds on the existing [Meter Reader](agent-fleet.md#meter-reader), [Notional Work Gate](agent-fleet.md#notional-work-gate), fleet event log, inbox paths, and sender, and adds no second reader, log, or delivery path.
The requirements are in [Budget Records and Watch Requirements](../requirements/fleet-budget-requirements.md#budget-records-and-watch-requirements).

Traces To: R-FLEET-101 through R-FLEET-117, R-FLEET-188 through R-FLEET-193, R-FLEET-196 through R-FLEET-202, R-FLEET-204 through R-FLEET-206, R-FLEET-219

The quartermaster manages budget.
The operator relays pacing and cost rules to the quartermaster, who records them with the operator's words as the source, and the operator never edits budget files.
No other agent makes a budget decision.

## Tool and Files

The tool is `skills/agent-fleet/scripts/fleet_budget.py`, called `fleet-budget` here.
It is Python with the standard library only, and its logic lives in the agent-fleet skill's own package beside the script.
Pools are declared once, in the policy of the quartermaster's own fleet, since a vendor pool is an account shared by the fleets one quartermaster manages and a fleet is a scope and a set of seats, not a pool's owner.
The tool reads the quartermaster's policy and the pools in it, and one `watch` runs per quartermaster.
Every subcommand takes `--fleet <name>`, which names the quartermaster's fleet and defaults to `$FLEET_MONITOR_FLEET`, and every budget line goes to the quartermaster's event log, so the budget history has one source.
That covers `meter`, `burn`, `notional_start`, `grant_start`, `budget_add`, `budget_end`, and every watch alert, including the lines a captain fleet's notional work gate produces, as an audit trail only: no tool reads a value back from them, and the gate reads its readings, burn-check starts, and burn measurements from the `readings` and `notional` maps of the monitor state file, and its grant baselines from the `grants` map ([Monitor State File](file-formats-agent-fleet.md#monitor-state-file)).
Its subcommands are:

- `add TYPE POOL [VALUE]`: append one record.
- `end ID`: end one record.
- `list`: print the records under a `records` key, with `--all`, or its synonym `--full`, for the whole history and the default of the active ones, then a `summary` field, as [Agent-Friendly Output](cli-tolerance.md#agent-friendly-output) says.
- `check-in`: print the budget result of [Check-In](#check-in) and write it to the pace result file.
- `watch`: run one tick of [The Watch](#the-watch), or with `--dry-run` show what it would send, as [Dry Run](#dry-run) states.
- `window POOL`: print the pool's [window object](#window-objects).
- `hints POOL`: print the [cost hints](#cost-hints) of the pool.

Vendor pools are accounts shared by the fleets one quartermaster manages, so the two state files are host-wide, in the quartermaster's own XDG state directory (`~/.local/state/quartermaster/` by default), and the lock beside them:

- `budget-records.yaml`: the record store, written only by `add` and `end`.
- `budget-watch.yaml`: the watch's state, keyed by pool, written only by `watch`.
- `budget-watch.lock`: held without waiting for the length of a tick.

Both YAML files are tool-maintained files in the sense of [Tool-Maintained File Repair](file-repair.md), so each command that reads one repairs unambiguous drift as that specification states, and an ambiguity is an error that leaves the file unchanged.
Neither file is written by hand or by another command.
Exit reasons follow the shared [exit-code table](output-contracts.md#exit-codes): `0` for success, `1` (`general_error`) when `check-in` or `watch` finds a pool stale or unknown, with the pool results in the document, `usage_error` (2) for a bad fleet or argument, `integrity_failure` (16) for a bad policy, and `refused_retryable` (10) for a refused caller.

## Pools in Policy

The `budget.pools[]` entries of the quartermaster's policy ([Budget Allowance Policy](agent-fleet.md#budget-allowance-policy)) are the only declarations of a pool.
A captain fleet's policy refers to a pool by name only, and where the fleet lowers an allowance it keeps a `fleet_override` entry.
The quartermaster's policy is found by the name the captain's policy already gives its quartermaster: it is the one policy at `$XDG_CONFIG_HOME/agent-fleet/fleets/*/policy.yaml` (default `~/.config/agent-fleet/fleets/*/policy.yaml`) whose `quartermaster` section has that name.
None, or several, is an error that names the candidates, and so is a pool name that policy does not declare; the gate and `add` read the pool's meter, allowance, and window from it.
A declaration gains these optional keys, set once with `fleet-monitor-policy set` and not part of the pacing rules the records carry:

- `unit`: `percent` (default) or `amount`; an amount pool is a pool of credit or money whose meter reports an amount.
- `money`: boolean, default false; marks a pool paid for with money, such as extra usage, API credit, or a paid plan, whose spending limits only the operator sets, as [Writing Records](#writing-records) states.
  It applies to a percent pool and an amount pool alike.
- `window_hours`: number, minimum 1; the expected length of the pool's window, which [Window Objects](#window-objects) checks.
- `meter.step`: number, minimum 0, default 1; the smallest change the meter reports, such as one whole percent, and 0 for a continuous meter.
- `members`: list of mappings, each with `name_pattern`, a regular expression matched against the seat's whole herdr name, `tui`, the TUI that herdr reports for the seat, or both; the seats that spend this pool.
  A seat is a member when any one entry matches it, and an entry with both keys matches only when both do.
- `coordinators`: list of herdr agent names, default empty; the captains and other lead seats that are told of every stop on the pool, in or out of this fleet.
- `coordination_only`: boolean, default false; true when only captains and the quartermaster spend the pool and no worker seat does.
- `shared`: boolean, default false; true when bots or people outside the fleet also spend the pool, so its usage can rise with no fleet seat working.
  A shared pool learns no cost hints, as [Cost Hints](#cost-hints) states, sends a jump only where [Jumps](#jumps) states, and its `stop` text and check-in entry say that its usage includes use outside the fleet.
- `spills_to`: string, optional; the name of a declared amount pool that is charged once this pool reaches 100, such as paid overage after a weekly limit for one model inside the account's main limit.
- `models`: list of model names, required and non-empty with `spills_to` and refused without it; the models whose use this pool limits, matched against the `model` of the seat's agent entry in its fleet configuration.
- `allowed_models`: list of mappings, each with `model` and an optional `efforts` list; when present, the only models, and for an entry with `efforts` the only efforts, any seat on the pool may use, directed or notional, as [Seat Start](#seat-start) states.
- `stop_scope`: `workers` (default) or `all`; with `all`, every stop on the pool is a quiet-mode stop, as [Amount Pools](#amount-pools) states.
- `stop_mode`: `finish` (default) or `hard`; with `hard`, a stop tells worker seats they are stopped now instead of to finish their unit, as [Stops and Breaches](#stops-and-breaches) states.
- `amount_alert_percents`: list of numbers; the pool's own alert shares, in place of the shared `budget.amount_alert_percents`.

The shared `budget` mapping gains:

- `breach_margin_points`: number, minimum 0, default 1; the points past the day's target at which the watch sends a `breach`.
  This and the next two keys are the quartermaster's tuning through `fleet-monitor-policy set`, and the defaults come from the quartermaster's practice.
- `jump_points`: number, minimum 0, default 5; the rise between two watch readings that counts as a jump.
- `restop_points`: number, minimum 0, default 0.5; how far the day's target must move, up or down, to arm a second `stop` or `breach` on the same day.
- `meter_down_reads`: integer, minimum 1, default 3; the number of failed reads in a row after which the watch reports a pool's meter down (R-FLEET-205).
- `amount_alert_percents`: list of numbers, default `[50, 90]`; the shares of an amount pool's budget at which the watch alerts.
- `reset_near_points`: number, minimum 0, default 5; how close to 100 a pool must be for a free reset to be worth applying, as [Early and Free Resets](#early-and-free-resets) states.
- `reset_expiry_days`: number, minimum 0, default 3; how many days before an available reset expires the watch starts to remind the quartermaster of it.
- `quiet_days`: list of local dates, optional; days on which the pool is not expected to spend (speculative, see [Optional Parts](#optional-parts)).

`budget.quiet_hours` is unchanged and now also shapes the day line.
`budget.grants` and the `fleet-monitor-policy grant` commands are replaced by grant records, and `fleet-monitor-policy set` keeps refusing any key under `budget.grants`.

### Budget-Only Policies

A host with no fleet keeps its pools in a quartermaster policy at the same path, found the same way and edited with `fleet-monitor-policy set`.
A policy with a `quartermaster` section, no `captains` entries, and no `admiral` section is a budget-only policy: the fleet keys the schema otherwise requires, such as `captains`, `work`, `gates`, and `stall`, are optional, and missing ones take their defaults.
`fleet_budget.py --fleet <name>` (or `$FLEET_MONITOR_FLEET`) runs records, `check-in`, and `watch` from it with the same store, watch state, and log lines, and the `quartermaster-budget-watch@<name>` and `quartermaster-budget-check-in@<name>` timers and their setup check serve it as they serve a fleet.
With no captains, the watch's own quartermaster is a lead recipient of each stop.
It is not a fleet for any rule that counts fleets, such as the one-fleet `quartermaster_captain` rule, so it does not turn a one-fleet host into two.
A captain fleet's policy refers to its pools by name as above, so a later fleet policy needs no change to the budget-only one.

## Budget Records

The store is one host-wide YAML mapping with a `records` list in the order written.
Each record is a mapping with:

- `id`: string, `<pool>-<type>-<compact local time of set_at>`, with `-2`, `-3` added when two records of the same pool and type are set in the same second; assigned by `add`, never reused.
- `pool`: string; a pool name in `budget.pools`.
- `type`: `target`, `day_target`, `cap`, `ceiling`, `grant`, `hold`, `cost_hint`, or `warn`.
- `value`: number; required for every type but `hold`.
  A value may be above 100 for a percent pool.
- `scope`: mapping, empty by default, with optional `agent` (string), `model` (list of strings), and `effort` (string).
  The kinds take `fleet` (string) as well, the name of one fleet; a record with no `fleet` applies in every fleet, which is how one credit pool is split between fleets with one scoped record each.
- `until`: local-offset timestamp, optional; the expiry.
- `due`: optional, for a `target` or `ceiling` on a percent pool; the time by which the pool should reach the value, as a local-offset timestamp, or as `start+<hours>h` from the start of the window in force, which holds for every later window.
- `day`: local date, required for a `day_target` and absent for every other type.
- `source`: mapping with `text`, the operator's words verbatim as one line, or `quartermaster call`, and `date`, the local date the words were given.
- `set_by`: mapping with `address` (`name@fleet`), `role` (`quartermaster`, `admiral`, or `operator`), and `pane`, the caller's `HERDR_PANE_ID` or null outside herdr.
- `set_at`: local-offset timestamp.
- `supersedes`: string, optional; the id of the record this one replaces.
- `stop_scope`: `all`, optional, for a `cap` only; the stop at this cap is a quiet-mode stop, as [Amount Pools](#amount-pools) states.

The kinds mean:

- `target`: the usage the pool should reach by the end of its window; it stands for every later window until superseded, such as 100.5.
- `ceiling`: a target for the weeks, or days, in which the lines are limits and not goals, so using less is not a miss; it applies while active and the target applies again after it.
- `day_target`: the line for one local day only, on a percent pool; it replaces the computed line for `day`, and the next day's line starts from what was actually used.
  Its `until` is the end of `day`, set by `add`.
- `cap`: a hard cap on usage; for an amount pool it is the amount budget.
- `grant`: permission for notional seats on the pool to spend `value` more than the pool's usage at the grant's first use, with the gate's rules of [Notional Work Gate Changes](#notional-work-gate-changes); `until` is required.
- `hold`: no seat opens in the scope, notional at the gate or directed at [Seat Start](#seat-start); `value` is absent, and with no `until` the hold stands until `end` ends it.
- `cost_hint`: the points of the pool one seat of the scope's model and effort spends in an hour; the scope names exactly one `model` and may name `effort`.
- `warn`: on an amount pool only, the amount spent at which the watch warns the quartermaster, a fixed point such as 25 of a 30 allowance.

`target`, `day_target`, `cap`, `ceiling`, and `warn` take only the `fleet` scope key, since they describe the pool; `grant`, `hold`, and `cost_hint` take every scope key.
A fleet's gate and the watch's alerts for that fleet's seats apply the records whose `fleet` is absent or is that fleet, and a record with the fleet applies in place of an unscoped one of the same type.

A record is active at a time when no record names it in `supersedes` and its `until` is absent or later than the time.
A record that expired or was superseded is history and stays in the file.
An expiry needs no command, since activity is computed from the clock on every read.
At most one record of a pool, a type, and a scope is active for `target`, `cap`, `ceiling`, `hold`, `cost_hint`, and `warn`, because `add` supersedes the active one of the same pool, kind, and scope.
`add` supersedes a `day_target` only for the same `day`, so a later day's line can be set ahead, and any number of grants may be active.

The pool's effective target is its active `ceiling`'s value, else its active `target`'s value, else 100 for a percent pool, and an amount pool has none unless a `target` or `cap` names one.
The due time comes from the same record as the effective target.
The effective cap is the active `cap`'s value, or none.
No value is clamped to 100.

## Writing Records

`add` and `end` follow the guard of [Budget Allowance Policy](agent-fleet.md#budget-allowance-policy) for writing a grant, in the same four steps and with the same refusal text, `budget decisions belong to the admiral or configured quartermaster (<name>)`.
Step 3 is skipped, so every pane caller is refused, for a `cap`, and for a `target`, `day_target`, `ceiling`, or `grant` on a pool with `money: true`.
Other kinds on a money pool, a `hold`, a `cost_hint`, and a `warn`, follow step 3, since none raises spending.
The guard is a protection against mistakes and not a security boundary, as it is there.

`add` takes:

- `--source TEXT` and `--source-date DATE`: the operator's words, folded to one line with a note record as [Single-Line Text](cli-tolerance.md#single-line-text) defines, and the local date, defaulting to today with a note record of code `defaulted`.
- `--quartermaster-call`: records the source `quartermaster call`; the command refuses it, and names the operator's words as the remedy, for anything but:
  - a `hold`, a `cost_hint`, a `warn`, or a `grant` on a pool that is not a money pool;
  - a `target` or `ceiling` within `budget.small_adjustment_max_percent` points (default 2) of the pool's current effective target, with the due time unchanged;
  - a `day_target` for today within the same number of points of today's computed line.
- `--until TIME`: a timestamp form or duration of [Timestamps](cli-tolerance.md#timestamps), or `reset`, which stands for the `resets_at` of the pool's last readable reading and is refused when there is none, or `reset:<pool>`, the same for another declared pool, since paid overage usually lasts until the plan pool resets.
- `--stop-scope all`: on a `cap` only, sets the record's `stop_scope`.
- `--warn AMOUNT`: on a `cap` of an amount pool only; `add` also appends a `warn` record with the amount and the cap's scope, `until`, and source, and logs a `budget_add` event for each.
- `--due TIME`: the due time of a `target` or `ceiling`; a timestamp form or duration of [Timestamps](cli-tolerance.md#timestamps), or `start+<duration>`, stored in whole hours.
- `--day DATE`: the local date of a `day_target`, defaulting to today with a `defaulted` note; a past date is refused.
- `--scope-fleet NAME`, `--agent NAME`, `--model NAME` (repeatable), `--effort NAME`: the scope.

A caller outside herdr may leave out both source flags, and `add` then records the source `operator command line` and today's date with `defaulted` notes, since the caller is known to be the operator.
A pane caller that leaves out both is refused, because the source cannot be derived.

`add` applies the golden rule of [Tolerant CLI](cli-tolerance.md#golden-rule):

- A new record of a type that has one active record of the same pool and scope supersedes that record, and `add` reports a note of code `dropped` with the superseded id in `from`.
- A `value` above 100 on a percent pool is accepted without comment, and a value with a trailing `%` is read without it with a `normalized` note.
- A pool, type, or value that does not exist, or a scope key the type does not take, is an error that names the candidates, never a guess, and no name is matched by similarity.

`end ID` appends a record of the same pool, type, and scope with `supersedes` set to the id and `until` set to now, which makes the old record history at once.
`end POOL TYPE` is accepted when exactly one active record matches, and otherwise errors with the matching ids.

Each write appends one event to the fleet event log: a `budget_add` event with the `data` fields `id`, `type`, `pool`, `value`, and `name`, or a `budget_end` event with the `data` fields `id` and `name`.
`list` and `check-in` are open to every caller.

## Windows and Readings

The [Meter Reader](agent-fleet.md#meter-reader) changes in these ways.

- `used_percent` may be any number from 0 to 1000, so a meter may report above 100.
- An amount pool's meter prints `used_amount`, a number of at least 0, in place of `used_percent`, or `balance_amount`, a number of at least 0, from which the watch takes the amount spent as the pool's first balance of the window minus the current balance.
  The reading's `type` is the key the meter printed, one of the closed list `used_percent`, `used_amount`, and `balance_amount`, and its `used` is that key's value; a `balance_amount` reading keeps its type, and the watch converts it to the amount spent when it reports an amount pool.
  The `meter` event carries whichever value applies in `data.used`.
- The reader accepts `used_percent` that is lower than the previous one, and a meter whose vendor interface returns alternating windows is made reliable by its own command, which samples more than once and prints the highest reading of the window it reports.
- A meter whose vendor reports no reset for a window that has not started prints the read time as `window_start` and the read time plus the window's length as `resets_at`.
- Two window times that differ by no more than the window tolerance are the same time, since a vendor may compute them anew on each request; the reader writes a `meter` event for a change of window only past that tolerance, and not for the moving times of a [pending window](#window-objects).
- A meter may also print `resets_available`, an integer of at least 0, the free resets the account can still apply itself; `resets_applicable`, true when one can be applied now, given as a boolean or as a whole-number count of at least 0 of the resets that apply now, read as false at 0 and true above 0; and `resets_expire_at`, a timestamp with a time zone, when the first available reset expires.
  Each is optional and stands alone, and a value of the wrong type makes the reading unreadable.
  The `meter` event carries them in `data` as `free_resets` (an integer), `applicable` (a boolean), and `free_expires` (a local-offset time), each only when the meter printed it, and a change in any of them is a change of the reading.
- A reading that is unreadable or stale stays visible, as [Unreadable and Stale Pools](#unreadable-and-stale-pools) states.

### Window Objects

A pool's window is derived from its current reading and the pool's `latest_settled` reading in the monitor state `readings` map, called the previous reading here, and is printed by `window`:

```yaml
pool: example
state: started
start: 2026-12-08T12:00:00-05:00
resets_at: 2026-12-15T12:00:00-05:00
length_hours: 168
expected_hours: 168
read_at: 2026-12-13T10:00:00-05:00
drift: none
early_reset: false
```

The window tolerance is one hour, or a tenth of `window_hours` when that is less, or of the reported length when the pool has no `window_hours`; every comparison of window times below uses it.

`state` is `pending-start` when usage is 0 and `start` is no more than 15 minutes before the read time, and `started` otherwise.
A pending window is one whose vendor starts the clock at the first use, so its times move with every reading until then.
It has no drift, and its line runs from the read time to `resets_at` and takes effect when the window starts.
A window that has just reset on a fixed schedule also reads as pending for its first minutes, which changes nothing, since its usage is 0.

`early_reset` is true when `start` is later than the previous reading's `start` by more than the tolerance while the read time is more than the tolerance before the previous reading's `resets_at`.
It is not drift: the new window is in force at once, and [Early and Free Resets](#early-and-free-resets) reports it.

`drift` is the closed-list state `none`, `moved`, or `mismatch`, and it is the first that holds of these, `none` when neither does; `early_reset` is not a drift state and is its own field of the window:

1. `mismatch`: `resets_at` minus `start` differs from `window_hours` by more than the tolerance; this is how a meter that reports another window than the pool's is found.
2. `moved`: `resets_at` differs from the previous reading's by more than the tolerance while `start` does not.

A pool with no `window_hours` skips `mismatch`.
A drift is an alarm: the watch records a `window_drift` event with the fields `pool`, `drift`, `start`, `resets` once for each distinct drift and sends it to the quartermaster, and the pace flag `reset_mismatch` is set on the pool until a reading shows `none`.

A drift never leaves a pool without a line (R-FLEET-189).
While it lasts, the window in force is that of the pool's `last_no_drift` reading, until its `resets_at` passes.
After that, or when there is none, it is `window_hours` long and ends at the reported `resets_at`, or is the reported window when the pool has no `window_hours`.
`check-in` prints the window in force with the drift beside it.

### Unreadable and Stale Pools

A pool whose newest reading is unreadable, or whose last readable reading is older than `meter.max_age_seconds`, has `status: unknown` or `status: stale` in the check-in and the watch result, with its last readable `used`, the age of that reading, and the reason.
The last readable reading is the newer of the pool's `latest_ok` reading in the monitor state `readings` map and its `last_sample` in `budget-watch.yaml`, since a live watch tick moves `last_sample` while it stores no new reading for an unchanged value.
The pool is never dropped from a result, and its usage is never taken as zero or as the last value without the marker.
The watch counts each pool's failed reads in a row in `budget-watch.yaml`, and a readable, fresh reading sets the count to 0.
When the count reaches `meter_down_reads`, the watch records a `meter_down` event with the fields `pool`, `reason`, tells the quartermaster, and marks the pool down, once for each outage (R-FLEET-205).
Failed reads before that, and after it while the pool is marked down, send nothing.
The first readable reading after a `meter_down` records a `meter_up` event with the fields `pool`, tells the quartermaster, and clears the mark, so each outage gets one of each; a readable reading of a pool not marked down sends nothing.
Watch state written before failure counts existed is read as not down.
When a pool's tick fails before its alerts are queued, the watch saves the pool's state as it was when the tick began, so the down mark and the failure count stay as they were, and the next good tick sends the `meter_up` (R-FLEET-216).
The watch waits for each pool's meter for its `meter.timeout_seconds` ([Meter Reader](agent-fleet.md#meter-reader)), which the operator sets for each pool (R-FLEET-206).
A pool that omits `meter.timeout_seconds` takes a default: when every entry of its `members` names the same `tui`, compared without regard to case, and that TUI in the built-in TUIs has `meter_timeout_seconds`, the default is that value; otherwise it is 10 (R-FLEET-219).
A pool with no members, or with a member that names no kind, takes 10.
Only the built-in agent kinds supply this default, since a pool can be shared by fleets whose configurations merge different kinds.
<<<<<<< HEAD
Alerts that need a current reading are skipped for a pool that has none, and the run exits `budget_refused` (15).
=======
Alerts that need a current reading are skipped for a pool that has none, and the run exits `1` (`general_error`) with the finding in the document.
>>>>>>> origin/docs/rebuild-requirements

## Lines and Projections

One module computes the lines for the watch, the check-in, and the gate, so no two of them can disagree.

### Day Lines

A day line is computed for a percent pool with an effective target T and a window in force, in this order:

1. The day's start B is the last local midnight, or the window's start when that is later.
   The day's start value S is `0` when B is the window's start, and else the `used` of the pool's `day_start` reading, which the reader stores at the first reading of each local day.
   When that reading is more than 15 minutes after B, the result is marked `late_start`.
2. The day's end E is the next local midnight, or the pool's `resets_at` when that comes first.
3. The aim P is the target's due time, or `resets_at` when there is no due time or it is later than the reset (R-FLEET-188).
4. The weight W of an interval is its length less the hours inside `budget.quiet_hours` and the whole of any date in `budget.quiet_days`.
   When the whole span from B to P has no waking time, every W is the plain length instead, so a part of a span that does have waking time keeps its zero weight.
   An interval that ends before it begins has weight 0.
5. The day's target D is `S + (T - S) * W(B, min(E, P)) / W(B, P)`, and is T when B is at or past P.
6. An active `day_target` for the date replaces D with its value (R-FLEET-191).
7. The mark at a time N is `S + (D - S) * W(B, N) / W(B, min(E, P))`, limited to D, and is D when B is at or past P.
   Because W skips quiet hours, a pool is on the mark at 06:00 if it spent nothing overnight.

When S is already at or past T, D is T, and when S is at or past D the mark is D.
A due time of `start+95h` with a target of 99 is the rule "25 points a day from the window's start, up to 99", and it holds across an early reset because it is counted from the window in force.
This is the midnight rebase: each day starts from what was actually used, so a miss is spread over the days left and not carried as an old gap.

A pool's pace is `used - mark`, and it is `on the mark` within 1 point, `over` above it, and `behind` below it.
The result raises `over_pace` or `behind_pace` against `budget.over_pace_percent` (default 5, the one key the gate uses too) and `budget.behind_pace_percent` (default 15), and an active `ceiling` never raises `behind_pace`.

### Projections

A projection is a range for the pool's usage at E and at `resets_at`, from the rate over the last three hours:

- The baseline is the reading in force three hours ago, taken from the pool's `recent` readings, since a reading is stored whenever the value changes and a value holds until the next one; when `recent` has no reading that far back, it is the earliest reading since the day's start.
- The rate range is `(used - baseline - step) / hours` to `(used - baseline + step) / hours`, with `step` from `meter.step`, because a meter that shows a whole percent can hide up to one step either way.
  A rate below 0 is 0.
- The projected range is `used + low * remaining_hours` to `used + step + high * remaining_hours`.
- The result adds `exhausts_at`, the time the high projection reaches 100, when that is before `resets_at`.
- A baseline shorter than three hours is used with `baseline_hours` stated, and one shorter than one hour gives `projection: unknown`.

The result prints `rate_per_hour: {low, high}` and `projected: {low, high}` and compares them with D and T as `projected_over`, `projected_miss`, or `on_track`, treating a range that holds the line as on track.
No projection or flag uses the change between two readings alone, except the jump alert of [Jumps](#jumps), which is an alert about a rise and not a projection.

The old pace result's `recent_pct_per_hour` from a single sample at least ten minutes old is not a source for a projection.

### Window Mark for the Gate

The gate keeps its own window mark, because it asks how much headroom the whole window leaves and not what today's line is.
The mark becomes `T * (now - window_start) / (resets_at - window_start)`, limited to 0 through T, with T the pool's effective target; with the default of 100 it is the existing mark.
The shared function takes T as an argument, and the check-in and the gate call the same function for it.

## Check-In

`fleet-budget check-in` prints this YAML and writes the same text to the pace result file at the XDG state path of [Routine Duties](agent-fleet.md#routine-duties), replacing the hourly pace check that the quartermaster reads; the same hourly timer runs it:

```yaml
generated_at: 2026-12-13T10:00:00-05:00
records:
  - id: example-target-20261208T120000-0500
    type: target
    pool: example
    value: 100.5
    scope: {}
    until: null
    source: {text: "...", date: 2026-12-08}
    set_by: {address: quartermaster@demo, role: quartermaster, pane: "w9:p1"}
pools:
  - pool: example
    status: ok
    used: 61
    window: {state: started, start: ..., resets_at: ..., drift: none}
    target: 100.5
    due: null
    day_target: 66
    mark: 60.2
    pace: on the mark
    rate_per_hour: {low: 0.4, high: 1.1}
    projected: {low: 71, high: 96}
    flags: []
    free_resets: {available: 1, applicable: false, expires_at: 2026-12-19T19:00:00-05:00}
alerts_today: []
```

- `records` lists every active record with its expiry, so every quartermaster check-in shows the rules in force.
- `pools` has one entry for every pool in the policy, with `status` `ok`, `stale`, or `unknown`, and `flags` from `over_pace`, `behind_pace`, `reset_mismatch`, `stale`, `unknown`, `early_reset`, and `stop_pending`.
- `shared: true` and `note: usage includes use outside the fleet` are present for a shared pool.
- `last_window` is the pool's `last_window` of the watch file, the shortfall of [Shortfall Lines](#shortfall-lines), as `{at, used, target, short}`, or null when none has been recorded.
- `free_resets` is present when the pool's last readable reading reports any of the free reset values, with `available`, `applicable`, and `expires_at`, each null when the meter did not print it.
- `stop_pending` is set for a pool at or past D whose `stop` marker the watch has not set, so a blocked or failed delivery shows in the next check-in as an action.
- `alerts_today` lists the alerts the watch logged today, with each one's recipients and outcomes.
- An amount pool has `used`, `unit`, its budget, and its thresholds.
  With an active `target` or `ceiling` it also has the day line, mark, pace, `behind_pace` and `over_pace` flags, and projections of [Amount Pools](#amount-pools), in its own unit; without one it has none of them.

The result is read at the quartermaster's wake like the other duty results and reported when older than its `max_age_minutes`.

## The Watch

`fleet-budget watch` is a oneshot run by a systemd user timer every five minutes, installed with the other duty timers.
It takes `budget-watch.lock` without waiting; when the lock is held, it reports a note of code `skipped_locked` and exits 0 without a tick.
It reads the policy and the records, then handles each pool in policy order, so one failing pool never ends the run.

The tick order for one percent pool is:

1. Read the meter through the meter reader, which stores the reading in the monitor state `readings` map when the value differs from the stored `latest` and at the first tick of each local day whatever the value, so the day's start value is always stored, and writes a `meter` event as the audit copy.
   An unreadable or stale pool follows [Unreadable and Stale Pools](#unreadable-and-stale-pools) and ends the pool's tick.
2. Compute the window object, then [Early and Free Resets](#early-and-free-resets) and the drift alarm.
3. Compute the effective target, cap, and the day line of [Day Lines](#day-lines).
4. Raise the alerts below in order, each once as stated.
5. Deliver, record the outcomes in the book, and write `budget-watch.yaml`.

### Stops and Breaches

- `stop`: when usage is at or past D and the pool has no `stop` marker for the day and D, the watch sends the stop text to the pool's recipients and sets the marker only when no delivery is still blocked.
  The marker is keyed by local date and the window in force, and keeps the D it was set for.
  A D that differs from the marker's by `restop_points` or more, raised or lowered, arms a new stop, and a smaller difference does not, so a reset time that shifts by seconds sends nothing twice.
  When the day began at or past the computed D, the watch sets the marker, records a `carried` event with `data.pool`, `data.used`, and `data.day_target`, and sends nothing, since the pool is already paused.
- `breach`: when usage is past the effective cap, or, with no cap, past D plus `breach_margin_points`, the watch records a `breach` event, sends it to the quartermaster, and writes one keyed file to the operator inbox that `quartermaster.operator_inbox` names.
  The file is an alert file of [Alert File](file-formats-agent-fleet.md#alert-file) whose `class` is the event name and whose `key` names the pool, the day, and the cap or D, as the watchdog does, once for each day and cap or D, with the same `restop_points` rule.
  A `breach` also runs the role holder's `urgent_push` when it is not empty, as [Urgent Push](#urgent-push) states.
  A day that began past the `breach` line raises none.

Recipients of a `stop` are, each once:

- the live member seats whose herdr status is `working`;
- the captain of each such seat, found as the hang watch finds it;
- every live seat named in the pool's `coordinators`, whether or not a member seat is working (R-FLEET-190).

A seat that is a captain, the admiral, or the quartermaster of any fleet on the host, or a coordinator of the pool, is never counted as a member seat, so a `tui` entry does not stop a lead as a worker.
The text says that it is not the operator, names the pool, usage, and D, and says the stop covers workers and routine subagents only, that captains and coordinators keep coordinating and open no new seat on the pool, that the quartermaster's work is not stopped, and that the quartermaster relays a request for a grant.
The quartermaster is told the same alert with the recipients and outcomes, and is the one who relays to the operator.

The working member seats, the workers, get the worker text in place of the stop text, unless the pool's `stop_mode` is `hard` (R-FLEET-217).
The worker text keeps the alert's first line, says that it is not the operator, and tells the seat to finish its current unit (commit, gate, push, report), take nothing new, and then close; for a shared pool it also says that usage includes use outside the fleet.
Captains, coordinators, and the quartermaster get the stop text as above.
This holds for every `stop` and `amount_stop`, a quiet-mode stop included.
With `stop_mode: hard`, every recipient gets the stop text.

### Urgent Push

`urgent_push`, under `admiral` or `quartermaster`, is the argv of the command that reaches the operator at once; it is optional, and a missing key or an empty list turns it off.
The watch runs it without a shell, with the alert's text added as the last argument, and ends it after 30 seconds.
A run that fails is recorded in the delivery book under the recipient `operator` and tried again on the next tick like any other blocked delivery.
The inbox file is written whether or not the command succeeds.

### Floors for Coordination-Only Pools

A pool with `coordination_only: true` gets no `stop`.
At or past D, once for each local day and D, the watch sends the quartermaster, and only the quartermaster, a `floor` report with usage, D, T, the projected range at E and at `resets_at`, and the plain statement that the range is what coordination alone reaches.
A `breach` on such a pool is raised only against an active cap.

### Jumps

When usage rises by more than `jump_points` between the watch's previous sample and this one, the watch records a `jump` event with `data.pool`, `data.from`, `data.to`, and `data.minutes`, and sends it to the quartermaster and to the captain of each live member seat that is `working`, or of every live member seat when none is working, and to the quartermaster alone when no member is live.
The previous sample is the `last_sample` kept in the watch state, so a rise that arrives after a long unchanged stretch is judged against the tick before and not against the old `meter` event.
A rise is an alert only and never a stop, and an amount pool has none.
On a shared pool the jump goes to the captains of the working member seats and the quartermaster, and to the quartermaster alone when no member seat is working, since the rise may come from outside the fleet; it never falls back to every live member seat.

### Amount Pools

An amount pool's budget is its active `cap`'s value, or its `target`'s.
At each share of the pool's `amount_alert_percents`, or else the shared one, of the budget the watch records an `amount` event with `data.pool`, `data.percent`, and `data.spent` once for each window and tells the quartermaster.
At or past an active `warn` record's amount, it records a `amount_warn` event with the fields `pool`, `warn`, `spent` and tells the quartermaster, once for each window.
At or past a `cap`, it records a `amount_stop` event, tells the quartermaster, writes the operator inbox file, and sends the stop text to the pool's recipients, once for each window.

A stop is a quiet-mode stop when the pool's `stop_scope` is `all`, or, for an `amount_stop`, when the active cap's is.
It goes to the same recipients, and its text says in place of the usual coverage that every seat, captains and coordinators included, now does only landings, failures, and operator items, and opens no new seat on the pool, and that the quartermaster relays a request for more.
A pool with a `target` and no `cap` spends in full and gets the threshold alerts only.

An amount pool with an active `target` or `ceiling`, such as a monthly credit that does not roll over, is paced like a percent pool, alongside its cap stop:

- Its window is the window in force of [Window Objects](#window-objects), from its meter's times and checked against `window_hours` when the pool has it.
- Its day line, mark, and pace follow [Day Lines](#day-lines) with T the target's or ceiling's value and every usage the amount spent, so S, D, and the mark are amounts.
- Its projections follow [Projections](#projections) on the amounts spent, and `exhausts_at` is the time the high projection reaches the cap, or the target when there is no cap.
- `over_pace` and `behind_pace` compare the pace with `budget.over_pace_percent` and `budget.behind_pace_percent` taken as shares of T, and an active `ceiling` never raises `behind_pace`.

The watch sends no `stop`, `breach`, or `floor` for an amount pool; the line is for the check-in.

### Spills to Paid Use

When a percent pool with `spills_to` is at or past 100, the watch records a `spill` event with `data.pool`, `data.used`, and `data.spills_to` once for each window and sends it to the quartermaster and to the captain of each live seat that herdr reports `working` and whose agent entry's `model` is in the pool's `models`, as the hang watch finds the captain.
The text says that further use of those models now charges the named amount pool, and that the captain moves its seats off those models or asks the quartermaster for a grant on that pool.
A captain whose seats on those models are idle is not told; the quartermaster is told whether or not any seat is working.

### Early and Free Resets

When the window object reports `early_reset` and the previous reading's usage is above 0, the watch records an `early_reset` event with `data.pool`, `data.used_before`, and `data.read_at` once for the window that ended and tells the quartermaster, naming the usage the pool had before the reset and the new `resets_at`.
This replaces the daily early-reset check, since the watch sees it within five minutes.
The quartermaster decides the spend-before plan.
An early reset with usage 0 sends nothing: the watch stores the new window as it does on any tick, and no marker is set (R-FLEET-204).

A free reset the meter reports as available is the account's own to apply, so the watch tells the quartermaster when one is worth using:

- `reset_usable`: when `resets_applicable` is true on a percent pool and usage is at or past `100 - reset_near_points`, or the high end of the pool's projection at `resets_at` of [Projections](#projections) reaches 100, the watch records a `reset_usable` event with the fields `pool`, `used`, `available`, `resets` and tells the quartermaster, once for each window.
- `reset_expiring`: when `resets_available` is above 0 and the meter reports `resets_expire_at` no more than `reset_expiry_days` days ahead, the watch records a `reset_expiring` event with the fields `pool`, `available`, `expires` and tells the quartermaster, once for each local day.

A meter that reports neither value gets neither alert, and the quartermaster, not the watch, applies a reset.

### Shortfall Lines

The watch records how much of each window and day was left unused, since unused quota can count as a miss:

- `window_end`: when the window in force of a pool starts later than the one of the watch's previous sample by more than the window tolerance, at a normal or an early reset alike, and that previous window was not pending, the watch records a `window_end` event with `data.pool`, `data.used`, `data.target`, and `data.short`, with `used` the usage of that previous sample, `target` the effective target in force at it, and `short` the larger of 0 and the target minus the usage.
- `day_end`: at the first tick whose local date differs from the previous sample's, the watch records a `day_end` event with `data.pool`, `data.used`, and `data.day_target` for a percent pool, with `used` the usage of that previous sample and `day_target` the day's target in force at it.

The watch stores each `window_end` result as the pool's `last_window` in the watch file.
The `early_reset` and `window_end` events are judged against the watch's `last_sample`, so with no previous sample neither is raised.
The previous sample keeps the T and D in force when it was taken, so each event states the rule the window or day was judged by.
An amount pool's u is the amount spent, and a pool with no effective target logs no `window_end`.
Both lines are log lines only, sent to nobody, and a dry run logs neither.

### Delivery Book

Every message the watch sends goes through the daemon's sender, as every other herdr prompt does, and its outcome is recorded in `budget-watch.yaml` under the alert's key and the recipient: `delivered`, `blocked`, `missing`, or the error code.
A `delivered` or `missing` outcome is settled and is not sent again.
A `blocked` or other error outcome is sent again on the next tick until it is delivered or the local day ends.
A change of outcome is recorded once, as a `delivery` event with `data.recipient` (an address) and `data.outcome`, and with `data.pool` and `data.alert` when a budget alert was sent, and `data.topic` when a native channel carried a message, and `missing` names a recipient herdr no longer knows.
The `data.outcome` of a `delivery` event is one of `delivered`, `blocked`, `missing`, `refused`, `unknown`, or an error code, which is the one list for both the budget book and a native channel send.
The state keeps the book and the markers of today and yesterday only.

### Dry Run

`watch --dry-run` decides everything a tick decides and sends nothing, so the watch can be compared with another watcher before it takes over (R-FLEET-192).
It prints one YAML mapping with `generated_at` and `alerts`, each alert with its type, pool, values, text, and the recipients it would prompt, and marks an alert the watch has already sent today as `already_sent: true`.
It prompts no seat, writes no operator inbox file, runs no `urgent_push`, logs no alert line, and leaves `budget-watch.yaml` and the record store as they are.
It stores the readings a tick stores and writes the `meter` event a tick writes, since they are readings and not alerts, and a day line needs the day's first one.
It does not move the watch state's `last_sample`, so the next live tick judges a jump from the sample before the dry run, and a rise seen first by a dry run is still alerted.
A reading a dry run stores carries `dry_run: true`, and every reader takes it as a reading like any other, except for the jump baseline below.
With no watch state, a jump is judged against the pool's `latest_live` reading, so a rise a first dry run records is still alerted by the next live tick.
It takes the same lock as a live tick and uses the same exit codes.

### Log Lines

The first line of every alert names who was prompted and who relays:
a `stop` event with `data.pool`, `data.used`, `data.day_target`, `data.cap` (null for none), `data.prompted` (a list of addresses, empty for nobody), and `data.relays` (the quartermaster's address).
The `breach`, `floor`, `jump`, `amount`, `amount_warn`, `amount_stop`, `early_reset`, `reset_usable`, `reset_expiring`, `spill`, `window_end`, `day_end`, `window_drift`, `meter_down`, `meter_up`, `carried`, `delivery`, and `budget_add` lines are written through the event log writer like every other line.

### Timers and Setup

The skill ships systemd and launchd templates for `watch`, every five minutes, and for `check-in`, every hour, beside the other duty timers, and `fleet-monitor-setup.md` says how to install them and how to switch over from another watcher.
The setup check reports a finding for a policy that declares pools when no budget watch timer is active for its fleet (R-FLEET-193).

## Notional Work Gate Changes

The gate stays the only authority that opens a notional cloud seat, and the watch never opens or closes one.
The watch alerts about every seat on a pool, directed or notional, and the gate decides only about notional seats, so neither takes the other's job.
These changes apply to the rules of [Notional Work Gate](agent-fleet.md#notional-work-gate):

- Before rule 3, an active `hold` whose scope matches the seat's name, model, and effort denies the seat, with the hold's id and its expiry or `standing` in the reason, even when a grant would otherwise open it, and so does a model or effort outside the pool's `allowed_models`.
- Rule 3 takes grants from active grant records of the pool whose scope matches the seat, the oldest `set_at` first, and not from `budget.grants`, and a policy that still has that key fails validation with an error that names `fleet-budget add grant`; a grant's `model` scope replaces the pool's `cheap_models` as rule 6 says for a grant's models, and its `value` is the amount.
  The grant's status and baseline are the entry of the monitor state file's `grants` map under the record id, and the `grant_start` line is only the audit copy of the first use.
- Rule 8 counts a task as running while it is `in_progress` or `in_review` and not while it is `blocked`, so burn tracking pauses and resumes with the status (OQ-17g).
- Rule 5 and rule 7 accept usage above 100.
- Rule 7 takes the mark from [Window Mark for the Gate](#window-mark-for-the-gate), and the reset-eve line is `T - reserve_percent` with T the effective target, which is 100 when there is no target.
- The denial of rule 4 carries `grant_command` as `fleet-budget add grant <pool> <AMOUNT> --until <TIME> --quartermaster-call`, with the pool filled in; the request follows [Safe-Send Integration](agent-fleet.md#safe-send-integration).
- The output gains `cost_hint`, the points per hour of [Cost Hints](#cost-hints) for the declared model and effort, or `null`.

## Seat Start

`fleet_agents.py agent launch` and `agent relaunch` check the budget rules before the backend allocation of [Allocation at Seat Start](backend-capacity.md#allocation-at-seat-start):

1. When the fleet's policy names no quartermaster, the seat start checks nothing here; otherwise it reads the pools of [Pools in Policy](#pools-in-policy) and the record store, and an error reading either refuses the start.
2. The seat's pools are those whose `members` match the agent's name and the kind of its entry, the same rule the watch uses, leaving out a pool that names the agent among its `coordinators`.
3. For each such pool, an active `hold` whose scope matches the agent's name, its entry's `model` and `effort`, and the fleet refuses the start, naming the hold's id and its expiry or `standing`.
4. For each such pool with `allowed_models`, a `model` that no entry names, or an `effort` outside the matching entry's `efforts`, refuses the start, naming the pool and the allowed models and efforts; an agent entry with no `model` counts as outside the list, since the tool cannot tell which model the runtime picks.
5. A refusal is an error record with the exit reason `budget_refused` (15) and starts nothing.
   A caller outside herdr, the operator, may pass `--budget-override` to start anyway: the tool reports each broken rule as a `warnings` record and records a `budget_override` event with the fields `fleet`, `agent`, `pool`, `reason` to the quartermaster's event log.
   A pane caller that passes it is refused.
6. A dry run reports the refusal or the warnings and starts nothing.

The [Notional Work Gate Changes](#notional-work-gate-changes) apply the same hold and `allowed_models` rules to a notional seat, through the same functions.

## Cost Hints

A `cost_hint` record states the points of the pool one seat of a model and effort spends in an hour.
`hints POOL` prints, for each model and effort the pool's `cheap_models` or records name, the active record's value when there is one, and else the learned value, with `source: record` or `source: learned`.
The learned value is the median of the pool's stored `burn` list for that model and effort, the last ten measurements; the burn check of rule 8 appends one measurement to that list each time it measures one, using the rise divided by the seats that ran and the hours of the check period, and writes a `burn` event with `data.pool`, `data.model`, `data.effort`, and `data.points_per_hour` as the audit copy.
A model and effort with no record and no stored measurement has no hint, and the output says so and does not estimate.
A shared pool has no learned value, because its rises include use outside the fleet, so only its `cost_hint` records give hints.
The gate shows the hint when it answers, and a captain may run `hints` before it declares a seat.
Learning from directed seats needs a seat to pool attribution that the fleet does not have, so only the burn check of notional seats feeds the learned value.

## Event Log Rotation

The quartermaster's event log carries every fleet's budget lines as an audit trail, and no tool reads a value from it, so a rotation never turns a rule in force into a lost one.
Every value that a budget rule needs is stored: the readings, the burn-check starts and measurements, and the notional seats in the monitor state file, the grant status and baseline in its `grants` map, the active records in the record store, and the watch's markers and book in `budget-watch.yaml`.
The rotation therefore carries no budget line forward, and a rotation changes no decision of the gate or the watch.

## Meter Commands

A pool's `meter.command` is run as the user on every tick, so who may set it is limited:

- The allowlist is `skills/agent-fleet/references/meter-allowlist.yaml`, shipped with the skill and never written at run time.
  Each entry names an executable by its base name, resolved on the installed path and never from the argument's own path, and the switches the executable accepts, each with its value form (none, a pool name, a number, or one of a closed set of words).
  It holds the skill's own meter readers and the supported vendor command-line tools, and nothing else.
  The skill ships no meter reader yet, so the file ships with no entries: until one is added, only the operator sets a meter command, and the setup reference says so.
- `fleet-monitor-policy set` on a `meter.command` key, which also covers a new pool, applies the guard of [Writing Records](#writing-records), split by caller:
  a caller outside herdr, the operator, may set any command; the quartermaster's pane may set a command only when its first word is on the allowlist and every later word is a switch the entry names or a value of the form that switch names; every other caller is refused with the message `budget decisions belong to the admiral or configured quartermaster (<name>)`.
- A command the quartermaster is refused only for its content gets the message `the meter command <word> is not on the allowlist; the operator sets it`, naming the first word or switch that failed, and the file is unchanged.
  A switch is matched exactly, never by prefix or similarity.
- Every change of a meter command, including one the operator makes, appends `meter_command` event with the fields `pool`, `name` to the quartermaster's event log through the event log writer, with each argument shown as a single-line word.
- A meter command already in the policy is not rechecked against the allowlist when read, so an operator's command keeps running.
  The check applies to each write by the quartermaster.

## Optional Parts

These parts are speculative, and each can be cut without touching the rest:

- `quiet_days` in [Pools in Policy](#pools-in-policy) and its weight in [Day Lines](#day-lines).
- The learned value of [Cost Hints](#cost-hints) and the stored `burn` measurements; the manual `cost_hint` record stays.
- `balance_amount` in [Windows and Readings](#windows-and-readings); an amount pool then reports `used_amount` only.
- `--until reset` in [Writing Records](#writing-records).
- The `moved` drift of [Window Objects](#window-objects).
- The jump alert's fallback to every live member seat.

## Traceability

- [R-FLEET-101: Budget Rules Live in One Append-Only Record Store](../requirements/fleet-budget-requirements.md#r-fleet-101-budget-rules-live-in-one-append-only-record-store)
- [R-FLEET-102: A Record Carries the Operator's Words](../requirements/fleet-budget-requirements.md#r-fleet-102-a-record-carries-the-operators-words)
- [R-FLEET-103: Only the Quartermaster or the Operator Records](../requirements/fleet-budget-requirements.md#r-fleet-103-only-the-quartermaster-or-the-operator-records)
- [R-FLEET-104: Records Expire and Are Shown](../requirements/fleet-budget-requirements.md#r-fleet-104-records-expire-and-are-shown)
- [R-FLEET-105: Targets Above 100 Are Supported Everywhere](../requirements/fleet-budget-requirements.md#r-fleet-105-targets-above-100-are-supported-everywhere)
- [R-FLEET-106: A Pool's Window Carries the Vendor's Reset](../requirements/fleet-budget-requirements.md#r-fleet-106-a-pools-window-carries-the-vendors-reset)
- [R-FLEET-107: A Pool Whose Meter Is Stale or Unknown Is Loud](../requirements/fleet-budget-requirements.md#r-fleet-107-a-pool-whose-meter-is-stale-or-unknown-is-loud)
- [R-FLEET-108: Day Lines Rebase at Midnight and Follow Waking Hours](../requirements/fleet-budget-requirements.md#r-fleet-108-day-lines-rebase-at-midnight-and-follow-waking-hours)
- [R-FLEET-109: Projections Respect Whole-Percent Steps](../requirements/fleet-budget-requirements.md#r-fleet-109-projections-respect-whole-percent-steps)
- [R-FLEET-110: A Five-Minute Watch Alerts Once Per Day and Records Delivery](../requirements/fleet-budget-requirements.md#r-fleet-110-a-five-minute-watch-alerts-once-per-day-and-records-delivery)
- [R-FLEET-111: A Jump in Usage Is Alerted](../requirements/fleet-budget-requirements.md#r-fleet-111-a-jump-in-usage-is-alerted)
- [R-FLEET-112: A Pool Used Only for Coordination Gets a Floor Report](../requirements/fleet-budget-requirements.md#r-fleet-112-a-pool-used-only-for-coordination-gets-a-floor-report)
- [R-FLEET-113: A Money Pool Is Tracked as an Amount](../requirements/fleet-budget-requirements.md#r-fleet-113-a-money-pool-is-tracked-as-an-amount)
- [R-FLEET-114: An Early or Free Reset Is Detected](../requirements/fleet-budget-requirements.md#r-fleet-114-an-early-or-free-reset-is-detected)
- [R-FLEET-115: Cost Hints Are Shown When a Seat Is Offered](../requirements/fleet-budget-requirements.md#r-fleet-115-cost-hints-are-shown-when-a-seat-is-offered)
- [R-FLEET-116: Budget Reuses the Existing Mechanisms](../requirements/fleet-budget-requirements.md#r-fleet-116-budget-reuses-the-existing-mechanisms)
- [R-FLEET-117: A Pool's Meter Command Is Limited to an Allowlist](../requirements/fleet-budget-requirements.md#r-fleet-117-a-pools-meter-command-is-limited-to-an-allowlist)
- [R-FLEET-203: A Host With No Fleet Keeps a Budget](../requirements/fleet-budget-requirements.md#r-fleet-203-a-host-with-no-fleet-keeps-a-budget)
- [R-FLEET-188: A Target May Be Due Before the Reset](../requirements/fleet-budget-requirements.md#r-fleet-188-a-target-may-be-due-before-the-reset)
- [R-FLEET-189: A Pool Always Has a Stop Line](../requirements/fleet-budget-requirements.md#r-fleet-189-a-pool-always-has-a-stop-line)
- [R-FLEET-190: A Stop Reaches Every Coordinator of the Pool](../requirements/fleet-budget-requirements.md#r-fleet-190-a-stop-reaches-every-coordinator-of-the-pool)
- [R-FLEET-191: One Day's Line Can Be Set](../requirements/fleet-budget-requirements.md#r-fleet-191-one-days-line-can-be-set)
- [R-FLEET-192: The Watch Can Be Compared Before It Takes Over](../requirements/fleet-budget-requirements.md#r-fleet-192-the-watch-can-be-compared-before-it-takes-over)
- [R-FLEET-193: A Pool Without a Running Watch Is Reported](../requirements/fleet-budget-requirements.md#r-fleet-193-a-pool-without-a-running-watch-is-reported)
- [R-FLEET-196: A Free Reset Still Available Is Reported](../requirements/fleet-budget-requirements.md#r-fleet-196-a-free-reset-still-available-is-reported)
- [R-FLEET-197: A Paid Overage Stop Can Quiet Every Seat](../requirements/fleet-budget-requirements.md#r-fleet-197-a-paid-overage-stop-can-quiet-every-seat)
- [R-FLEET-198: An Amount Pool to Be Spent in Full Is Paced](../requirements/fleet-budget-requirements.md#r-fleet-198-an-amount-pool-to-be-spent-in-full-is-paced)
- [R-FLEET-199: Each Window's and Day's Unused Share Is Recorded](../requirements/fleet-budget-requirements.md#r-fleet-199-each-windows-and-days-unused-share-is-recorded)
- [R-FLEET-200: A Pool Shared Outside the Fleet Is Marked](../requirements/fleet-budget-requirements.md#r-fleet-200-a-pool-shared-outside-the-fleet-is-marked)
- [R-FLEET-201: A Model Limit That Starts Billing Is Alerted](../requirements/fleet-budget-requirements.md#r-fleet-201-a-model-limit-that-starts-billing-is-alerted)
- [R-FLEET-202: Seat Start Honors Holds and Allowed Models](../requirements/fleet-budget-requirements.md#r-fleet-202-seat-start-honors-holds-and-allowed-models)
- [R-FLEET-204: A Reset With Nothing Used Is Not Reported](../requirements/fleet-budget-requirements.md#r-fleet-204-a-reset-with-nothing-used-is-not-reported)
- [R-FLEET-205: A Meter Is Reported Down Only After Repeated Failures](../requirements/fleet-budget-requirements.md#r-fleet-205-a-meter-is-reported-down-only-after-repeated-failures)
- [R-FLEET-206: The Operator Sets Each Meter's Timeout](../requirements/fleet-budget-requirements.md#r-fleet-206-the-operator-sets-each-meters-timeout)
- [R-FLEET-216: A Failed Tick Keeps a Pool's Outage Open](../requirements/fleet-budget-requirements.md#r-fleet-216-a-failed-tick-keeps-a-pools-outage-open)
- [R-FLEET-217: A Stopped Worker Finishes its Unit](../requirements/fleet-budget-requirements.md#r-fleet-217-a-stopped-worker-finishes-its-unit)
