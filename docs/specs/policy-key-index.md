# Policy Key Index

## Overview

This specification lists the keys of the fleet monitor policy, moved word for word from [Fleet Monitor Daemon](agent-fleet.md#fleet-monitor-daemon), where the keys act.

Traces To: R-FLEET-001, R-FLEET-009

## Keys

The policy schema reference is at `skills/agent-fleet/references/policy-schema.yaml`.
It is the one definition of the policy keys, and the specification names them where each one acts.
The key paths, with the default where the specification gives one, are these.

- Top level: `tick_seconds`, `captains[]`, `admiral`, `quartermaster`, `work`, `gates`, `stall`, `hang_watch`, `prompting`, `no_idle`, `evergreen`, `schedule`, `backups`, `log`, `notify`, `prompt`, `backends`, and `budget`.
- `captains[]`: `name` and `work_area`, which are required, and `inbox`, `workspace_id`, `worker_workspace_id`, `workspace_label`, `quartermaster`, `quartermaster_inbox`, `admiral`, and `admiral_inbox`, which are optional.
  A captain added by index is seeded with a name and a worker workspace, as above.
- `work`: `todos`, `statuses` (default `pending` and `in_progress`), and `assignee_types` (default `agent`).
- `gates.min_other_agents_working` (integer, minimum 0, default 1; 0 turns the minimum off) and `stall.seconds` (default 1800).
- `hang_watch.min_minutes_between_wakes` and `hang_watch.miss_ticks` (default 3).
- `prompting`: `cooldown_seconds`, `max_prompts_per_hour`, `duty_seconds`, `check_in_delay_bound_seconds`, `stuck_input_ticks` (default 5), `wake_file_ttl_seconds` (default 86400), and `wake_file_retention_days` (default 7).
- `no_idle`: `outcome_window_minutes` (default 10) and `missing_captain_refire_hours`.
- `evergreen.min_units` (default 3), `backups.keep` (default 10), and `log.max_entries`.
- `schedule`: `duties[]` and `quiet_hours`.
  A duty item has `name`, `result_file`, and `max_age_minutes` (integer, minimum 1), which are required, and `every_minutes` (integer, minimum 1) or `at` (a list of local `HH:MM` strings), exactly one of which is required.
  A duty item allows no other key, because an unknown key is an error.
- `admiral`: `name`, `inbox`, `operator_inbox`, and `urgent_push`, which are required, and `work_area`, `workspace_id`, `worker_workspace_id`, and `workspace_label`.
- `quartermaster`: `name` and `operator_inbox`, which are required, and `urgent_push`, `hygiene`, and `event_log.max_entries` (default 2000).
- `urgent_push`: a string, the command line the daemon runs without a shell, split as `shlex` splits it, for a real emergency; absent means no push.
- `hygiene`: a mapping of `branch_cap` and `worktree_cap`, each an integer of at least 1, default 20.
- `notify`: `desktop` (string, `auto`, `on`, or `off`, default `auto`), `urgency` (string, `low`, `normal`, or `critical`, optional), `hung_excerpt` (boolean, default `true`), `quiet_hours`, and `notes`, as [Policy and Environment](fleet-notifications.md#policy-and-environment) defines.
- `watchdog_startup_grace_seconds`: an integer, minimum 0, optional, default two `tick_seconds`; a top-level key.
- The operator-only budget keys, which `set` and `unset` refuse from inside a herdr pane, are `budget.small_adjustment_max_percent` and, under every `budget.pools[]` entry, the whole entry and its `name`, `money`, `meter`, `allowance`, and `fleet_override` keys; `budget.over_pace_percent`, `budget.behind_pace_percent`, and `budget.quiet_hours` are not operator-only.
- The `prompt.*` text keys: `verify_pointer` for every wake, `evidence_pointer` for a wake that carries evidence, `review_pointer` for a wake that carries the backlog review of `routine_duties`, `duties_pointer` for `routine_duties`, `duty:<name>`, and `duty_flagged` wakes, `backend_pointer` for any wake that carries the Backends section, `header`, and `no_idle_violation`.
  The Backends section rides `work_pending` and `routine_duties` wakes.
  `work.todos` resolves against the captain's `work_area`, and so does the board the notional gate reads.
- Also `backends` and `budget` as [Backend Capacity](backend-capacity.md) and [Fleet Budget](fleet-budget.md) define.
