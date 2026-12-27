# Backend Capacity Requirements

## Overview

This document holds the backend capacity requirements of the agent fleet, which the [Agent Fleet Coordination Requirements](agent-fleet-requirements.md) document no longer holds.
The ids are unchanged.

## Requirements

These requirements extend the backend registry to cloud services, add one validating management tool and cross-fleet capacity view, make load and capacity reporting honest, and define host-scoped resource authority held by the admiral unless a separate quartermaster is configured.
The [Backend Capacity](../specs/backend-capacity.md) specification describes how each requirement is met.

### R-FLEET-140: Backend Registry Covers Local and Cloud

The backend registry SHALL hold the total and per-fleet thread limits of cloud services as well as local backends, and SHALL mark each entry `local` or `cloud` through a required `type` key.
`endpoint` and `models` SHALL be required for `local` entries and refused for `cloud` entries, and `load` SHALL be optional for `local` entries and refused for `cloud` entries.
The fleets on a host SHALL share one registry, at `$XDG_CONFIG_HOME/agent-fleet/backends.yaml` by default, placed by R-FLEET-157.
A cloud entry SHALL represent one account or plan, no entry (including its notes) SHALL hold credentials or account identifiers, and budgets SHALL stay in the budget pools.
Cloud thread limits SHALL be information only, as R-FLEET-054 states for lanes, so nothing leases, locks, or refuses a launch by backend capacity.

Rationale: Tracking local and cloud concurrency limits in one shared host registry lets captains and the quartermaster see all thread limits without conflating them with spend budgets.

### R-FLEET-141: Backend Registry Free-Form Notes

Each registry entry MAY carry optional free-form `notes` of at most 500 characters for captains and the quartermaster to read before placing an agent on the backend.
The read commands (`show` and `usage`) SHALL print `notes`, review wakes SHALL omit `notes` to stay short, and no tool SHALL act on `notes`.
A limit or status SHALL belong in its own key, which SHALL win over `notes`.

Rationale: Short operational notes capture human guidance such as peak-hour slowdowns without turning prose into enforced policy.

### R-FLEET-142: Backend Registry Management Tool

One command-line tool (`fleet_backends.py`) SHALL create, read, update, and delete registry entries and limits, replacing `fleet_monitor_policy.py backends` with no alias, as the registry's only writer apart from the operator's direct edits (R-FLEET-020).
Each mutating command SHALL validate the resulting registry before an atomic write under the shared lock, SHALL leave the file untouched when invalid, SHALL preserve comments and untouched keys, and SHALL log each change to the event log with the old and new values and without endpoints.
`add` SHALL refuse a name that already exists and name `set`; the other commands SHALL refuse an unknown name and list the known names.
`add` and `set` SHALL set a `cloud` entry's `kinds` list (one `--kind` per kind) and SHALL refuse it on a `local` entry.
`remove` SHALL refuse while any agent entry names the backend, listing those agents.
A limit move (`limit NAME --move N --from FLEET --to FLEET --ruling LOG:N`) SHALL lower one fleet's limit and raise the other's in one atomic write so the total never changes.

Rationale: One validating writer prevents drift, preserves operator comments, and keeps limit reallocations atomic.

### R-FLEET-143: Who Changes the Backend Registry

Anyone MAY run the read commands (`list`, `show`, `validate`, `usage`).
Only the admiral (or a configured quartermaster) under R-FLEET-146, or the operator, SHALL run a command that changes the registry, and the tool SHALL refuse other callers by their herdr pane.
The quartermaster role MAY change `status`, `notes`, and `lane_limits` within `lanes` on its own call (with limits under R-FLEET-125), while `add`, `remove`, and `set NAME lanes` SHALL require `--ruling LOG:N` when the caller is not the operator.

Rationale: Structural capacity changes follow the operator's word, while operational status, notes, and reallocations belong to the quartermaster role.

### R-FLEET-144: Cross-Fleet Capacity View

A read-only command (`fleet_backends.py usage [--fleet NAME]`) SHALL read the shared registry, the configured fleets' agent entries and task boards, and the live herdr listing, and SHALL print YAML showing, for every backend and every configured fleet (or the named fleet), the limit, working agents, spare threads, ready tasks (unblocked, unstarted actionable tasks), and `notes`.
The command SHALL store nothing and change nothing.

Rationale: The quartermaster needs one host-wide view of limits, live use, spare capacity, and queued work before moving allocation between fleets under R-FLEET-125.

### R-FLEET-145: Honest Readings and Unknown Values

Any capacity, load, or board value that cannot be read SHALL be reported as `unknown`, never `0`.
One agent that herdr reports as `working` SHALL count as one thread in use, idle agents SHALL use none, and review-wake lines SHALL say `agents` because herdr does not report subagents inside an agent's session.
A loaded-model count (such as Ollama's `/api/ps`) SHALL NOT be reported as requests in flight; it SHALL be reported as `<n> models loaded` with the load as `unknown`.

Rationale: Reporting unreadable values as zero or loaded models as active requests misleads captains into oversubscribing or avoiding healthy backends.

### R-FLEET-146: Host-Scoped Resources and Admiral Resource Duties

The quartermaster's tooling SHALL cover fleets on one host and SHALL NOT provide cross-host messaging or a cross-host relay.
The admiral SHALL hold the quartermaster duties and authority unless a separate quartermaster is configured, including non-money budget grants (R-FLEET-098), registry changes (R-FLEET-143), and timed check results, while keeping strategic priorities and resource moves in separate records.
Tools SHALL accept that admiral wherever they accept a configured quartermaster, a policy SHALL be valid with an admiral block holding the quartermaster settings and no quartermaster block, and wakes SHALL name the role actually held by that agent.
Operator-only actions, including money, hard caps, allowances, reserves, reset-eve windows, and R-FLEET-036, SHALL stay the operator's.
An agent SHALL retain one role; holding the quartermaster duties SHALL NOT make the admiral a second role, and a policy naming one agent as both admiral and quartermaster SHALL be refused with the remedy to omit the quartermaster.

Rationale: An armada can run without a dedicated quartermaster while preserving separate strategic and resource records.

### R-FLEET-147: Low-Work and Independent Duty Wake Triggers

Captain wakes SHALL follow R-FLEET-008 and [Wake Triggers](../specs/backend-capacity.md#wake-triggers).
An old policy containing `prompting.backlog_review_seconds`, `prompting.review_seconds`, or `gates.running_review_max_agents` SHALL load, and policy `check` and the daemon log SHALL name each as ignored.
The captain outcome check SHALL open only after a delivered wake below the minimum and not full, and its second window SHALL start on delivery of the reminder.

### R-FLEET-148: No Idleness Within Backend Limits

A captain SHALL NOT dispatch past its fleet's backend limit, counting its own subagents, and ready work waiting for a thread SHALL NOT count as idleness, amending R-FLEET-044 and R-FLEET-054.
The wake reminder, kickoff seed, and example captain instructions SHALL state that dispatch stays within backend limits.
Limits SHALL stay information only: tools SHALL NOT block dispatches.

### R-FLEET-149: Minimum Working Agents in Wakes

Every dispatch-encouraging wake SHALL show the number of working agents beside the minimum set by `gates.min_other_agents_working`, even with no backend lines.
The default SHALL be 1, and existing policies SHALL keep their explicit value.
The minimum SHALL be a floor, not a target, and a full fleet SHALL NOT trigger an under-dispatch alarm or a captain outcome miss.

### R-FLEET-150: Full Fleets Hold Low-Work Wakes

The daemon SHALL hold both `work-pending` and `backlog-review` while every backend the fleet can use is full or unavailable, and SHALL allow these wakes when fullness cannot be shown.
The tick log SHALL name each held reason as `work-pending: fleet full` or `backlog-review: fleet full`.
A held reason SHALL consume no cooldown and SHALL fire on the first tick after a thread frees when the captain is idle and the low-work state still holds; a released backlog review SHALL fire once.
Hourly duties and hang reasons SHALL keep their cadence, and the hourly wake SHALL list an empty board when applicable even while full.
A full fleet SHALL collect neither an under-dispatch alarm nor a captain outcome miss.

### R-FLEET-220: Seats With No Entry Are Counted by Kind

A live seat with no agents-map entry and no backend record SHALL be counted, in wakes and capacity views, on the one cloud registry entry whose `kinds` lists its detected agent kind, as R-FLEET-052 counts an entry that names no `backend`, and SHALL be counted as `unassigned` when no entry or more than one lists it.
A seat with a temporary-agent record (R-FLEET-221) SHALL belong to the recorded fleet.
Any other seat a fleet's worker workspaces or watched names already hold SHALL stay with that fleet.
Any other such seat SHALL belong to the only configured fleet when the host has one, else to the one fleet of the other agents in its herdr workspace.
A seat with no such fleet SHALL be reported as `unattributed`, by name, and SHALL NOT be counted against any fleet.
When a fleet's policy or agents map, or the temporary-agent records, cannot be read, no seat SHALL be placed by these rules, the reason SHALL be shown as a warning, and a start check SHALL go on as if no seat were placed rather than refuse.

Rationale: Temporary seats run with no entry, and counting them as `unassigned` hides real use of a cloud plan that their kind can only have come from.

### R-FLEET-221: Temporary-Agent Records

`fleet_agents.py agent temp NAME` SHALL record a live seat with no agents-map entry in the fleet as that fleet's temporary agent, with its fleet, agent name, herdr pane, and start time.
Only a caller allowed to launch the fleet's agents (a captain of the fleet, the quartermaster, the admiral, or the operator outside herdr) SHALL record one, and no agent SHALL record itself.
The record SHALL be kept in local state on the host, never in the fleet configuration.
A record SHALL match a live seat only by both agent name and pane, and every read that has the live herdr listing, except the read-only capacity view, SHALL remove, on disk, each record with no such seat, so the record ends with its seat and a later seat reusing the name is not held by it.
A seat with an agents-map entry in the fleet, or a seat that is not live, SHALL be refused.
A seat already recorded for a different fleet SHALL be refused unless the caller is the quartermaster or the operator.

Rationale: A captain knows which fleet a temporary seat serves, and a record that lives only as long as the seat keeps that knowledge out of committed files.
