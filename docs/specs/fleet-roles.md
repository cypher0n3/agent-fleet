# Fleet Roles

## Overview

This specification defines agent names, roles, harnesses, lifetimes, identities, the armada hierarchy, the envoy, and how senders are named.
Name, role, harness, and lifetime are four separate things: who it is, what job it does, which program it runs, and how long it lives.
Roles are a closed list of fleet roles and every other role is a work role.
The requirements are in [Requirements](../requirements/requirements.md).
The agent-fleet skill refers to another skill's role vocabulary only when that skill is in use.

## Terms

Traces To: R-ROLE-001

- Agent: an individual worker.
- Fleet: agents working toward shared objectives, one per herdr workspace by default, or in several workspaces that the `workspaces` key lists ([Fleet Workspaces](fleet-config.md#fleet-workspaces)).
- Captain: an optional coordinator for one fleet.
- Quartermaster: an optional seat that takes from the admiral the shared-resource duties across fleets: backend capacity, budget pacing, thread limits, the heavy-run lock, model hosts, reallocating inter-fleet shares, repository hygiene counts, seat watching, and the shared repository update relay (each a feature of the one `fleet-monitor` service whose results it reads).
- Admiral: the standing role giving strategic direction (priorities, objectives, competing-priority resolution, resource policy, progress monitoring across fleets, operator-facing status, task forces); it also holds the quartermaster duties unless a separate quartermaster is configured, keeping priority and resource records separate.
- Grand admiral: an optional role above the admirals of several fleets; its instructions win where an admiral's differ; a fleet with another owner follows it only after that owner agrees, and it has no authority over another owner's agents, budgets, or machines, and it grants no escalation.
- Armada: cooperating fleets.
- Task force: a temporary group of seats, from several fleets, for one objective.
- Envoy: an agent role, not a hierarchy level, working with the owner inside one fleet.
One role per agent.
A fleet with no captain is directed by the admiral acting as captain; an armada with no admiral uses configured policy alone; with neither admiral nor quartermaster, fleets keep configured shares and nothing is redistributed.
Shares are configured per fleet; the quartermaster turns the admiral's priorities into caps and redistributes reclaimed points among the working fleets in their priority ratio; with no admiral it applies the last configured shares and redistributes by their ratio.
When a quartermaster is configured, it holds the resource duties and sets no priorities, and the admiral does not move shared resources.
Fleets message each other directly as `<name>@<fleet>`; neither quartermaster nor admiral mediates.
No cross-host messaging ships: across hosts the user picks a channel (a native session channel, an issue board, webhooks).
The admiral is an agent directed by the owner, usually through an envoy; it treats direction from the owner, given directly or through any envoy, as the owner's direction, and it may have its own envoy and workers, directing its own workers only for small jobs or notifications (a larger job needs a task force or a seat in its fleet).
Each fleet plans, dispatches, lands, and reviews its own work, with no other fleet, quartermaster, or admiral directing its day-to-day steps.
The quartermaster is the only role that allocates, reserves, reclaims, and redistributes resources shared across fleets: it moves unused shares in the same wake, notifies both captains, logs the old and new shares and the reason, and cites a ruling for each move; the giving fleet stops dispatching above its reduced share, and a captain never takes another fleet's share.
A task force is formed by the admiral with a brief naming it (lowercase) and its members from several fleets; members are ephemeral seats outside every `agents` map; each captain reads its seats' results; an ephemeral seat drawn from one fleet stays that fleet's seat and forms no task force; on completion the admiral sends the dissolution message and each captain closes its seats.
The former lead is the captain everywhere; an old input name is an old format (see the shared library), and `agent-fleet-migrate` rewrites old names.

## The Role List

Traces To: R-ROLE-002, R-ROLE-003

The fleet roles are a closed list: `captain`, `envoy`, `quartermaster`, `admiral`, and `watcher`.
An agent whose `role` is in that list is handled as a fleet role (a watcher may take action, but that action is generally to notify the captain or admiral); every other role is a work role, eligible for assigned and pool work.
There is no roles file, no `roles` map in the fleet configuration, and no runtime mapping from a role to anything: a tool reads a role only to test membership in the fleet-role list.
`agent-fleet` ships vetted per-role `AGENTS.md` templates used only at setup: `entry add --role X` seeds the agent's home `AGENTS.md` from the template for `X`, else from a generic worker template.
A fleet adds its own baseline as a template file.
Templates ship for the fleet roles and for the work roles `builder`, `reviewer`, `tester`, `writer`, `spec-author`, `feature-author`, `planner`, `researcher`, `architect`, and `investigator`; any other role name is valid and gets the generic worker template.
The agent's home `AGENTS.md` wins over its template where they differ.
A specialization (such as Go for a reviewer) is not a role and has no field; the agent's `purpose` and `AGENTS.md` carry it.

## Name, Harness, and Lifetime

Traces To: R-ROLE-004, R-ROLE-005, R-ROLE-006, R-MON-049

- The name is the `agents` map key: the agent's home, inbox, herdr name, and message sender.
  The role is the `role` field and is never a key or part of the identity; no tool derives one from the other, and the setup only suggests a name.
  Several agents may hold one role; peers of a lane share one role.
  An `agents` map with entries and no `role` key anywhere is an old format, refused as `old_format` (exit 11) with the migrate remedy (Q-ROLES).
- `harness` is the program, a key of the shipped `agent-harnesses.yaml`; the definition's `herdr_kind` (default the harness name) is the herdr `--kind` passed to herdr and `herdr_send.py`, and a fleet-only harness that herdr refuses starts through its `launch` template in that file.
  A herdr harness with no entry in `agent-harnesses.yaml` cannot be used.
- `lifetime` is `persistent` (default for an entry: full entry, home, `AGENTS.md`, inbox) or `on-call`; `ephemeral` is never written.
- On-call: a known agent started on demand by its captain or the admiral and closed by its starter with the ephemeral close checklist; it keeps its entry, home, inbox, and todos; its absence is never an alarm, and the hang watch watches it only while running.
- Ephemeral: one agent in one tab, a herdr pane started by the owning captain for one or two units, with no agents-map entry, home, inbox, or todos; any record of it (a `seats.yaml` row with `temp: true`, its seat's backend) lives only as long as its seat.
  The repository's `AGENTS.md` applies through its worktree; the brief carries harness, model, role, worktree, brief path, and result path.
  The default name is `<harness>-<unit>` lowercase (a short suffix for a second seat, such as `grok-<unit>rev`); the captain may choose another; the tool checks only for collisions with map keys and reserved names.
  Its owner captain is the one whose worker workspaces (ids and resolved labels, [Captain Workspaces](fleet-monitor.md#captain-workspaces)) hold the seat's workspace (a one-captain fleet needs no derivation), and its fleet comes from that workspace.
  The brief names a result file; the seat's last line is `RESULT WRITTEN <path> <verdict>` (free text, read by the captain as a person); the captain reads the result file, never the pane, because an idle pane is not finished; a seat is finished only when the result file exists and its last line is written.
  The daemon watches every live agent in the fleet's workspaces, so an ephemeral seat is watched by default and no watch list is kept.
  The captain counts each ephemeral seat in its budget lines and starts a fresh seat on the same brief instead of compacting.
  Close, in order, reported per step: check the input box (stop and tell the captain if it holds unsent text); close the pane and tab; remove the worktree and its landed branch; remove per-seat trust entries added.
- A `watcher` is normally `persistent` and idle by design; the hang watch never flags its idleness but still flags a missing pane and a watcher stopped mid-task.

## Standalone Captain

Traces To: R-ROLE-007

A standalone captain is a captain with zero seats, not a new role: its `agents` map holds exactly one entry, found by `role: captain` (`standalone_captain` in the shared reader).
It keeps its `name@fleet` identity, inbox, and home.
It does not dispatch, review a board, or wake seats (those duties have nothing to act on), and it may keep an optional local task list with the task-management skill and no fleet board.
The setup check reports the daemon, a missing board, and a missing envoy as `info` (a board that exists is still checked); kickoff treats a missing board as no tasks and omits `evergreen`.
Its duties are rollouts, upkeep of its host's checkouts and its fleet service, directed tasks from the owner or a trusted relay, and reports.
A task force is a set of on-call or ephemeral seats a standalone captain deploys for one piece of work, directed by the owner or by the admiral named in `captains[].admiral` (admiral direction is not routine work).
While deployed the captain runs the full fleet for its whole lifetime, with no lighter supervision mode (normal layout, board, inboxes, monitor policy and unit); teardown closes every seat, stops the monitor unit, and removes the on-call entries, and never moves the captain's folder.
Growing a standalone captain into a full fleet is the same deployment step without the teardown.

## Trusted Relays

Traces To: R-ROLE-008, R-ROLE-012

The optional top-level configuration key `relays` applies to every captain: a map of `name@fleet` (safe names, unique ignoring case) to plain text saying what that agent is authorized to relay.
Unset or empty means only the owner hands the captain work.
Only a cross-fleet agent needs an entry: an envoy of the captain's own fleet, the admiral, and a direct quote of the owner need none.
`relays` does not limit an admiral's task-force direction.
A captain takes from a listed relay, as from the owner, work that falls inside the entry's scope text, and answers everything else from a relay, or any work from an unlisted sender, with "ask the owner"; a relay message is never an approval, and a relay never grants one.
A routine operation is a status report, a read-only check, a written plan, or a skills sync.
The setup check's `names` area reports `relays` as `missing` while absent, asking who may relay and recommending only the owner (`relays: {}`).
Kickoff prints a `relays` section for the captain with the map.
An architect ruling made without an operator decision is recorded on its card as an `interim` ruling (option and reason), never a silent default and never answered by the architect; work may proceed on it within budget pace; a draft spec written from it carries an interim note with the date and no log reference.

## Fleet Identity and Sender Names

Traces To: R-ROLE-009, R-ROLE-010

- A fleet's name defaults to its herdr workspace `label` lowercased (a multi-workspace fleet takes the captain's workspace); the top-level `fleet` key overrides.
- An identity is `<name>@<fleet>` stored lowercase (OQ-12); `@` is forbidden in agent and fleet names (setup replaces it with `_` and notes it); every agent in a fleet's map belongs to that fleet; a bare name works inside one fleet and `<name>@<fleet>` is required across fleets.
- Every tool names the sender from [Derived Values](agent-fleet-lib.md#derived-values) (`identity.caller`: `AGENT_FLEET_AGENT`, then the herdr pane name, then the agent folder; a disagreement is refused): the `agents` map key as written plus the fleet.
  `--from`, `--from-role`, `--role`, `--sender`, `--name`, and `--external-caller` do not exist on the send tools (a usage error naming `AGENT_FLEET_AGENT`).
- The header is `[agent <name>@<fleet> (<role>)@<pane id>, not operator]` with `, reply wanted` before the `]` and `@ext` for the pane when external; the role comes from the map by name, never typed by the sender; a nonprintable role label is refused.
- `fleet-monitor` is reserved and accepted as a sender only outside a pane; `operator` and any name starting with it are reserved for no sender; setup and the config check refuse map keys that are reserved; both compare ignoring case.
- Saved messages store the sender name; `pending list` and `pending drop` take `--target` and `--from NAME`; a name-filtered drop grants nothing beyond `pending drop --target NAME --all`.
- The daemon's unit sets `AGENT_FLEET_AGENT=fleet-monitor` and `FLEET_MONITOR_FLEET`, and its drops filter with `--from fleet-monitor@<fleet>`.
- A saved message that holds a role is an old format; `agent-fleet-migrate` moves such queued messages to `dead`.

## Channels

Traces To: R-ROLE-011

This is the one home of channel choice.
Choose in order for every fleet message (dispatch, reports, coordination, wakes):

1. Native agent-to-agent messaging when sender and recipient support the same reachable native channel (a daemon with no native endpoint cannot use it).
   The sender records a `delivery` event (`recipient`, `topic`, `outcome` of `delivered`, `refused`, or `unknown`); a definite channel-unavailable result permits the wrapper; a refusal or ambiguous delivery never permits duplicate delivery on another route.
2. Otherwise `python3 <skills root>/herdr/scripts/herdr_send.py`.
3. Direct herdr only when the wrapper is missing or demonstrably broken and the last-resort audit is met; a recovery operation, never an automatic fallback.
Inbox files carry only content too long to send inline.
A native message's first line is `<name>@<fleet> (<role>)` and says it is not from the operator; a pane id appears only when known; a native sender uses its map key and fleet; the reserved names apply on both channels; an ephemeral seat uses its herdr name with the fleet from its workspace and the role its brief gave on the first line; a native message is never operator approval; the retried-request check covers `herdr_send` only.

## Envoy

Traces To: R-ENVOY-001, R-ENVOY-002, R-ENVOY-003

The envoy gives the user one clean thread for direction, free of agent chatter.
It has an `agents` entry with `role: envoy`, a `purpose`, a `harness`, and no `captain`; its default name is `Envoy` (setup asks).
Duties: post todos on the board with `todos.py` and tell the captain; record cards and answers with the decision log (`recorded_by.agent` is the envoy); find items needing the owner (open cards, findings from captains and reviewers); grill the owner on each with `grill-me`, one question at a time with lettered options and a recommendation, recording the owner's own words as the evidence.
It owns no shared resource and no cross-fleet priority, does not apply an answer (it tells the captain), and needs no admiral or quartermaster.
The daemon does not hang-watch an envoy, as it does no fleet-role seat ([Hang Watch](fleet-monitor.md#hang-watch)), and no wake rule makes a captain dispatch to it (Q-ENVOY-WATCH).
The dispatch rule is prose in the captain's and envoy's `AGENTS.md`, never enforced: a captain dispatches to an envoy only when the owner said to, or to answer a request in which the envoy said it wants a response.
Other agents (captain, quartermaster, admiral included) message the envoy only for an item for the owner's review, an escalation, a card the owner must answer (cited), or an answer to its request; never routine status.
An envoy that asks another agent for information says in the message that it wants a response; the rule holds on every channel and no tool refuses a message.
The envoy pulls status itself from the board, decision log, work log, and `herdr agent list`.
In a meta fleet the envoy is a meta agent by default and may commit what its `AGENTS.md` allows; the shipped file does not allow pin commits and the captain makes them; no meta work is dispatched to it unless the user approves.
The setup `envoy` step is asked for every fleet: why (agents' chatter fills the user's thread), A yes (recommended for most), B no; yes adds the entry without a `captain`, creates its home and inbox, and adds the dispatch rule to the captain's `AGENTS.md`; no records `setup.envoy: declined` in the fleet configuration, and the check stops asking (Q-ENVOY-DECLINE).
