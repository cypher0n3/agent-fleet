# Open Questions

## Overview

This document lists what the requirements and specifications leave undecided, and where the specifications chose a detail that the owner should confirm.
It does not guess at an answer.
The owner's answered questions, including those that were once listed here, are in [Owner Answers](../requirements/owner-answers.md).
Each item names the requirement or specification it blocks.

## Undecided Details

These details are not decided anywhere, and each needs a decision before the code is written.

1. The exact members of every closed list that the requirements name and do not enumerate (R-OUT-012, R-FMT-004):
   the skip codes, the event names, the degraded conditions, the wake `ack` outcomes `read`, `acting`, `deferred`, `declined`, `acted`, `escalated`, and `none_needed`, the notes codes, the error codes, the `evidence_types`, and the send reasons with their retry and stop flags.
   The lists in the specifications are initial lists derived from the code audits, and each must be checked against every place the code writes such a value.
   Each error code must also be classified as retryable or permanent by R-OUT-022.
2. Closed by Q-DYM: the did-you-mean candidates of R-FLEET-253 come from `difflib`, and a single-edit close match is applied as the `close_match` step ([Close Match](cli-tolerance.md#close-match)).
3. Closed by Q-ROLES: the role-free `agents` map fallback is dropped, and such a map is an old format refused with `old_format` (exit `11`).
   R-COMPAT-001 reads only the new formats, so the fallback may be an old format, and the specification keeps it until the owner rules.

## Differences Between Documents

These are places where two source documents disagree, and the specification chose a reading that the owner should confirm or reverse.

1. Closed by Q-P15: P-15's applied-default time is dropped, since R-STATE-050 and the owner's answer 23 remove defaults, and `archived_at` and `followed_up_at` stay.
2. Closed by Q-TYPESRC: the agent types are the file stems of the definitions in dotagents' `agent_sources` folder, plus the five built-in types, as [Addresses and Identities](file-formats.md#addresses-and-identities) says.

## Specification Choices Without a Requirement

These choices fill a gap that the requirements leave, and each can change without changing a requirement.

1. The policy key names `prompting.wake_cadence` and `backend_check`, the event names `wake_delayed` and `backend_check`, and the codes `captain_working`, `delay_bound`, `seat_working`, `no_slot`, and `status_not_allowed`.
2. The names of the switches that the requirements leave open, `--clean` for a clean relaunch and `--supersedes` for a replacement decision card, the closed list of session states `known`, `pending`, and `unknown`, and the decision-log switches `--fleet NAME` and `--strict` with `DECISION_LOG_STRICT`, the codes `session_pending` and `clean_fallback` (R-STATE-073, R-STATE-074).
3. The monitor state file's shape: the keys, the seat record's fields, where each machine's state is stored, with the owning module of each key (R-STATE-040), where the owners listed in [Monitor State File](file-formats-agent-fleet.md#monitor-state-file) are specification choices.
4. The one `ack WAKE_ID [--outcome CODE]` command that writes the stored state of a wake or a check, so that no tool reads an event back (R-STATE-026), where a later different outcome appends a new `ack` event and the latest one is stored, and the same outcome again is an `ignored` note.
5. Confirmed by the owner (Q-WLTZ): the decision that the work log day file stores no time zone name, since its folder suffix gives it (R-FMT-015).
6. Confirmed by the owner (Q-LOAD): the loading mechanism: the two-root lookup, the generated entry bootstrap, and the `require_skill` function (R-PKG-005).
7. The exit mapping of `fleet_notify.py note`: a note that was not shown exits `1`, with `card_written` and the `cause` in the result, where the old tool used its own number `4`.
8. The work log's entry and append field `kind` is renamed `type`, with the switches `--type` and `--append-type`, because OQ-11 says `kind` names only a file format; the identity and seat records' TUI field is `tui`, matching herdr's `--tui` (Q-KIND).
9. Confirmed by the owner (Q-WLTZ): the zone table's `canonical` map, which lets the tool find a root's zone from a day folder's code when the root file is lost, since the day file no longer stores the zone.
10. The convention that a check tool whose result needs attention, such as a stale heartbeat, an open alert, an over-cap repository, or a missing need, exits `1` (`general_error`) with the findings in the document and no error record, as the decision log's `check` does, where each tool used its own number `3` before, and that a bad policy exits `integrity_failure` (16) and a bad fleet name or argument exits `usage_error` (2).
11. The decision log's `set-status` command, which makes the `interim` and `deferred` transitions, and its switches `--supersedes`, `--duplicate-of`, `--revisit-at`, and `--interim-result`, since the requirements name the states and not the commands.
12. The monitor state keys `readings`, `notional`, `notes`, and `send_exceptions`, their record shapes, their owning modules, and the `event_log.py exception` command, which store what the budget gate, the meter reader, the agent notes, and the send-exception audit read back from the event log today (R-STATE-026, R-STATE-040).
13. OQ-11 and Q-KIND imply renames for the other fields called `kind`.
    The agent entry's `kind` and the configuration key `kinds` become `tui` and `tuis`, with `--tui` on `entry add` and a `tuis` list in the backend registry.
    The input box reading's `kind` becomes `state`.
    The notional gate's `--kind` and `data.kind` become `--tui` and `data.tui`, because they hold the TUI.
    The check tool's `--expect-kind` becomes `--expect-tui`.
    The evidence `where`, the output item, and the backend load `kind` become `type`.
    Repair accepts old `kind` keys with a `repaired` note whose `step` is `key_synonym` (File Repair).
14. Closed: the typed reference's `kind`, `ref_kinds`, `card_ref_kinds`, the error code `unknown_ref_kind`, and the switches `--ref-kind` and `--remove-ref-kind` became `type`, `ref_types`, `card_ref_types`, `unknown_ref_type`, `--ref-type`, and `--remove-ref-type`, and old names repair with a `repaired` note whose `step` is `key_synonym` (item 13, File Repair).
    The data file `agent-kinds.yaml` is now `agent-tuis.yaml`, the legacy name stays only where the old-format refusal names it, and herdr's own `--kind` switch is not renamed.
15. Closed: the exit reason `approval_required`, status `17`, and the error code `force_required` come from the maintainer's direction, and the exit table of [Output Contracts](output-contracts.md#exit-codes) now lists them.
16. The event names are the key `event_names` of `closed-lists.yaml`, so the one file holds every closed list.
17. The `wake_read` event, with `data.wake_id` and `data.reason`, records every move of a wake file to `read/`.
18. The data keys of the lane, rename, backend, seat, watch, and alert events, as [Event Data Keys](file-formats-agent-fleet.md#event-data-keys) lists them.
19. The notifier's degraded conditions `notifier_missing`, `notifier_failing`, and `notifier_session_unreachable`.
20. The check record fields `outcome`, `flagged`, and `reset_outcome`, written by `ack`, and the field-level co-ownership of the `wakes` and `checks` keys.
21. `absent` is an entry source and never a listed state, and the watch list's removal ends in the new final state `forgotten`.
22. The one `delivery` event, with `data.recipient`, `data.outcome`, and optional `data.pool`, `data.alert`, and `data.topic`.
23. The `ack` outcomes `read`, `acting`, `deferred`, and `declined` belong to a captain wake, and `acted`, `escalated`, and `none_needed` to a duty wake.
24. The names of the TUI definition keys `ready`, `title`, `naming`, `quit`, and `trust`, with `trust.form` from `claude_json`, `codex_toml`, `grok_toml`, `cursor_marker`, and `trusted_list`, as [TUI Definitions](fleet-config.md#tui-definitions) defines them.
25. The retryable error `template_unconfirmed`, exit `refused_retryable` (10), for a launch of a TUI that is not `verified`.
26. Readiness counts `depends_on`: a task is ready when it is `pending` and each task it depends on is `done`, and `todos.py list --ready` is the one filter that decides it (R-TODOS-113, R-TODOS-114).
27. A hang watch entry for a seat with no herdr name is the `pane` record, shown as `pane:<id>` on the command line, with its miss counter in the seat record keyed `pane:<id>@<fleet>`.
28. The stuck-input card key is `stuck-input:<captain>:<first 12 hex of the draft hash>`, with the draft hash the SHA-256 of the visible screen lines, as the code does.
29. A missed duty is the warning code `duty_missed`, with the duty name as `subject` and `<duty>: missed` as `message`.
30. Board-unparsable episodes have their own `board_unparsable` group in `episodes`, keyed by the captain name, in place of borrowing `hung_pane` with a `board:<captain>` key.
31. The board-unparsable card offers A `Inspect it` (recommended) and B `Leave it`, and its question states that the daemon keeps checking, as wording only, because R-STATE-050 removed stored silent defaults.
32. Closed by Q-REG: detected agents that are not in the agents map are handled as ephemeral and recorded in `temp-agents.yaml`, never written to the map, and R-FLEET-172 to R-FLEET-175 are amended.
33. The setup check exits 1 for remaining steps and for a failed check, and 10 with `work_root_not_found` for no work root.
34. `fleet-monitor-policy prompt [KEY]` is a read-only listing of the effective prompt text and its source.
35. `urgent_push` is a command line run without a shell; `hygiene` holds `branch_cap` and `worktree_cap`; a duty item allows no extra key; and the captain keys required are `name` and `work_area`.
36. The operator-only budget keys are `budget.small_adjustment_max_percent` and every pool entry key (`name`, `money`, `meter`, `allowance`, `fleet_override`); the pace percentages and `budget.quiet_hours` are not.
37. The seat watcher's command is `seat_watch.py --fleet FLEET [--lease-minutes N]` with fixed intervals.
    Only the daemon writes `watch.state` and `watch.misses`, `seat_gone` carries `reason`, and the seat-watch service log events are a closed list.
    `normalize` takes its screen, process, and task inputs in `overrides`, and `identity_invalid` exits 2.
    The `prompt` keys are `header`, five pointer keys, and `no_idle_violation`, with the built-in texts in the daemon code and their wording still to be quoted from it.
38. `tool_failed` exits 1 and is not retryable by itself, and a pane that cannot be moved into the agent's home is `target_not_ready` (14) and retryable, in place of the code's `target_error`.
39. No tool installs the daemon unit, the watchdog service and timer, or the launchd agents: the skill ships templates in `assets/units/` and the setup guide, `agent_fleet_skill/unit_templates.py` renders them, and an agent installs them when the operator chooses.
    The launchd plists are built; the daemon unit and the watchdog service and timer templates are not built yet, and integration adds them to `assets/units/`.
40. The backend registry schema and example ship in `references/`.
    `ruling` is an optional key of the backend events, and `set_by` and `set_at` of a backend are present only once its status has changed.
    With no role holder only the operator changes the registry, with an `event_not_logged` warning.
    `gates.min_other_agents_working` has minimum 0, the hygiene worktree count includes the main worktree, and the hygiene result file has kind `agent-fleet-hygiene`.
41. The search output reports cut hits as `left_out`, the field of the shared `cap` helper, in place of `omitted`.
42. A sole captain with no `worker_workspace_id` is watched in its own `workspace_id`, and the seat watcher's service log has an `error` event for a failed list edit or event write.
43. Duty wakes keep `duty_wakes.<duty>.last_wake_at` per duty, ignore the captain cooldown and hourly cap, and use the check keys `duty:<holder>` and `admiral_duty:<holder>`.
    A flagged duty is the reason `duty_flagged`, the alert classes are `duty_no_outcome` and `duty_pane_hung`, the skip code is `role_missing`, and a relative `result_file` is under `$XDG_STATE_HOME/quartermaster`.
44. The meta tool exits by the shared table, its finding codes are a closed list, the landing output key is `landing`, a unit with no children lands as `ready_to_pin` and the pin refuses it, `gate_evidence` is a task field, and the kickoff has a `summary` mapping and no `Summary` string.
    The meaning of `meta_missing` and `instruction_file_missing`, and the three user-wide instruction paths, are my choices to confirm against the code.
45. The wake log entry has `held`, the pointer keys ride the wakes named in the policy key index, a rerun of detected-agent recording returns `returned_existing`, an unrecordable name is a `note` event once per episode, `agent check` records only with a fleet selected, a quiet-hours card notice is a `notify` event with result `skipped`, and the notional gate reads the board from the captain's `work_area`.
    The pointer mapping is from the spec's wake body, not from the code, so check it against `wake_text`.
    The unbuilt setup guide file is not named by the spec, which says only the skill's setup guide.

## Carried Material

1. The carried specifications were rewritten to the new formats where this pass found old ones, and the carried text may still hold an old form that a search did not find.
   Where a carried section disagrees with a new specification, the new one governs, and the disagreement is a defect to fix.
2. The backend capacity requirements moved into their own document to keep the agent fleet requirements within the document length limit.
   No id changed.
3. R-FLEET-118 is a removed requirement that keeps its number, so no specification traces to it, and the not-carried requirements of [Moved Requirements](../requirements/moved-requirements.md) are traced in [Moved Specifications](moved-specifications.md).

## Agent Fleet Tool Inventory

Traces To: R-FLEET-130

This is a snapshot of the scripts that the agent-fleet specifications define, and which origin branches hold them, taken on 2026-12-27.
The branch `feat/agent-fleet-daemon-extras` does not exist on origin, so nothing is marked for it.
The abbreviations are `fleet` for `feat/agent-fleet`, `state` for `feat/agent-fleet-state`, and `budget` for `feat/agent-fleet-budget`.
Every script is under `skills/agent-fleet/scripts/` unless it says otherwise.

These scripts are present.

- `agent_mail.py`, with its library `mail.py` and the `mail` shim: [Agent Mail](agent-mail.md); on fleet, state, and budget.
- `event_log.py`: [File Formats](file-formats-agent-fleet.md#event-log) and [Agent Fleet](agent-fleet.md); on fleet, state, and budget.
- `fleet_agents.py`: [Fleet Configuration](fleet-config.md); on fleet, state, and budget.
- `fleet_monitor.py`, the daemon: [Agent Fleet](agent-fleet.md); on state and budget.
- `meter_reader.py`: [Agent Fleet](agent-fleet.md#meter-reader); on state and budget.
- `fleet_budget.py`: [Fleet Budget](fleet-budget.md); on state and budget.
- `fleet_notify.py`: [Fleet Notifications](fleet-notifications.md); on budget only.

These scripts are missing from every branch.

- `fleet_monitor_policy.py`, the policy tool with its `set`, `check`, `watch`, and `notional-gate` commands: [Agent Fleet](agent-fleet.md).
  The notional gate's command line lives here as `fleet-monitor-policy notional-gate`, and the module `notional_gate.py` of the package `agent_fleet_skill` has the gate's logic on state and budget, but no script calls it.
- `seat_watch.py`, the seat watcher: [Agent Fleet](agent-fleet.md#fleet-monitor-daemon).
- `fleet_monitor_watchdog.py`, the outside watchdog: [Agent Fleet](agent-fleet.md).
- `fleet_setup_check.py`, including the finding for a pool with no running watch timer (R-FLEET-193): [Fleet Setup Check](fleet-setup-check.md).
- `kickoff.py`: [Agent Fleet](agent-fleet.md).
- `fleet_backends.py`: [Backend Capacity](backend-capacity.md).
- `fleet_meta.py` and `repo_hygiene.py`: [Meta Repositories](meta-repos.md).
- `fleet_search.py`: [Fleet Search](fleet-search.md).
- `skills_sync.py` and `fleet_unit_move.py` are not scripts of this repository.
  The host skills collection takes the skills sync (R-PKG-010), and the `agent-fleet-migrate` skill takes the old-path move and its helper (R-MIG-001), as [Moved Specifications](moved-specifications.md) keeps their text.

The scripts of the other skills, `herdr_send.py`, `todos.py`, `decision_log.py`, `work_log.py`, and `refresh_timezone_codes.py`, belong to their own skills and branches and are not in this list.
