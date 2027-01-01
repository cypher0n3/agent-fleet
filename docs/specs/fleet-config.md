# Fleet Configuration

## Overview

This specification defines `fleet-config.yaml`, the `fleets.yaml` pointer file, the configuration folder, the fleet folder, the agents map, harness definitions, the agent tool (launch, relaunch, stop, rename), folder layout and lanes, and the inbox helper.
The requirements are in [Requirements](../requirements/requirements.md).
Shared rules are in [Shared Library](agent-fleet-lib.md).
Moving a fleet folder from an old path is the work of `agent-fleet-migrate`.

## Configuration Folder

Traces To: R-CFG-001, R-CFG-026, R-CFG-027

Configuration lives under `${XDG_CONFIG_HOME:-~/.config}/agent-fleet/` (a blank variable reads as unset), one file per area, every file optional with defaults:

- `fleets.yaml` (kind `agent-fleet-fleets`) is a thin pointer file and the one stable place every fleet's files are discovered from; each entry names the fleet's folder and nothing else.
- `backends.yaml` (host registry, see [Fleet Budget and Backends](fleet-budget.md)).
- `cli.yaml` holds `stdin_wait_seconds` and `exit_bound_seconds` (default 30; the exit bound of the launch, relaunch, stop, and session-move waits); `todos-config.yaml` (kind `agent-fleet-todo-settings`) holds default ref types and trackers for the task tool.
- `.fleet-rename.yaml` is a fleet rename record in progress (kind `agent-fleet-fleet-rename`, keys `old`, `new`, `started_at`).

`config_paths` names these folders and resolves the XDG config, state, and data bases.

A fleet's folder is the path its `fleets.yaml` entry names, the `{root}` folder under the work root (`paths.agents`, `agents` by default).
It holds every authored, reviewed file of the fleet, all tracked: `fleet-config.yaml`, `policy.yaml` and `policy-schema.yaml` (next to the fleet configuration), the shared and per-agent `AGENTS.md` files and homes, and `_data/` (the board, the decision log, and the work log).
The preference is that a meta repository tracks the folder; not tracking it is the user's choice.
The folder holds no run-time state.
Machine state, including the generated launchd plists (`launchd/`), stays under `${XDG_STATE_HOME:-~/.local/state}/agent-fleet/<fleet>/` and is never tracked; lock files and last good copies of fleet files live where [Locked Writes](agent-fleet-lib.md#locked-writes) puts them, outside every tracked location (Q-LOCK-PATH).
The `fleet-monitor@<fleet>` unit template names no path in a fleet's folder (its instance name gives `FLEET_MONITOR_FLEET`), so moving the folder needs only a new `fleets.yaml` entry and no `systemctl` call.

## File Format

Traces To: R-CFG-002, R-CFG-003, R-CFG-028, R-CFG-029, R-CFG-030, R-CFG-034, R-MON-033, R-MON-034, R-MON-035

The format is one Pydantic model in `contracts/`, generated to the schema `assets/fleet-config-schema.yaml` of the `agent-fleet` skill (see [File Envelope](agent-fleet-lib.md#file-envelope)); this section is the contract the model states, and every tool validates against the generated schema first.
Types are string, integer, number, boolean, instant, date, list of X, and map of X to Y.
Absent means unset: no field is ever stored as null, and no field of this file is an instant or a date, and the only number that is not an integer is `host_load.min_free_gb`.
A string is never empty; a list or map may be empty, and an empty one is stored only where its entry below says it differs from absent.
A name is a string matching `[a-z][a-z0-9_-]{0,31}` in any case (see [Agent Folders and Lanes](#agent-folders-and-lanes)); a path is a nonempty string.
The harness definitions are not part of this file: they are the shipped `agent-harnesses.yaml` ([Harness Definitions](#harness-definitions)).
An unknown key anywhere in the file, except a key of a map of names, is a configuration error naming the key.
`fleets.yaml` starts with the envelope (kind `agent-fleet-fleets`), then holds `fleets` (map of fleet name to an entry whose only key is `folder`, a path to the fleet's folder: absolute, starting `~/`, or relative to the directory holding `fleets.yaml`); the selected fleet's `fleet-config.yaml` is validated as below.

The top-level keys, in the order a tool writes them:

- `schema`: integer, required, `1`.
- `kind`: string, required, `agent-fleet-config`.
- `fleet`: string, optional; the fleet name, a nonempty string with no `@` (see [Fleet Identity and Sender Names](fleet-roles.md#fleet-identity-and-sender-names)); when set it equals the fleet's `fleets.yaml` key.
- `paths`: map, optional; repoints a standard path, closed key set, each key optional: `agents`, `todos` (default `{root}/_data/todos.yaml`), `inboxes` (a template, default `{root}/{name}/_inbox/`; placeholders in [Configuration Schema](#configuration-schema)), `work_log` (default per [Work Log](work-log.md)), `decision_log` (default `{root}/_data/decisions.yaml`), `backend_registry` (default `backends.yaml` in the configuration folder).
  `agents` is the fleet's agents folder, the `{root}` of every default here; its default is `agents`, and it is relative to the work root, never absolute or escaping it.
  A value other than `agents` and `inboxes` is absolute, starts `~/`, or is relative to the work root.
  This is the one place any standard path is repointed; no other file holds a path setting for these.
- `workspaces`: a nonempty string, or a nonempty list of nonempty strings, optional; the herdr workspace labels of the fleet, under [Fleet Workspaces](#fleet-workspaces).
- `agents`: map of agent name to agent entry, optional; absent means no entries.
- `relays`: map, optional; each key `name@fleet` (two names, unique ignoring case) and each value the plain text scope that agent is authorized to relay; absent and `{}` differ (see [Trusted Relays](fleet-roles.md#trusted-relays)).
- `meta`: map, optional; absent means a plain fleet.
- `setup`: map, optional; keys `envoy`, `fleet_monitor`, `agent_relaunch`, each string with the one allowed value `declined`; a key is absent until the user declines the step, and a closed key set.
- `host_load`: map, optional; the one block of this host's load limits, with a closed key set, each key optional:
  - `work_hours_max_working`: integer, at least 1; during the policy's `work_hours` the captain is told the fleet is full at this many working agents, and the limit lifts outside `work_hours`; unset means no limit.
  - `heavy_run_lock`: boolean; true allows one heavy test run at a time during `work_hours`; unset or false means no lock.
  - `min_free_gb`: number, at least 0; the memory-pressure hold's second trigger on this host (see [Fleet Monitor](fleet-monitor.md#wake-preconditions-and-reasons)); unset means no floor.

An agent entry is a map with this closed key set; each field is optional unless stated, and a field is removed with `entry unset` rather than emptied (rules in [Agents Map](#agents-map)):

- `purpose`: string, required, 1 to 300 characters.
- `harness`: string, required; a key of the shipped harness definitions.
- `role`: string, optional; any role name (see [The Role List](fleet-roles.md#the-role-list)).
- `lifetime`: string, optional, `persistent` (default) or `on-call`.
- `captain`: name, optional.
- `lane`: name, optional.
- `model`: string, optional.
- `effort`: string, optional.
- `backend`: string, or list of unique strings; optional; each a backend registry name.

The `meta` map (meaning in [Fleet and Configuration](meta-repos.md#fleet-and-configuration)) has this closed key set:

- `path`: path, required; relative to the work root, never absolute.
- `worktree_layout`: string, optional, `child-worktrees-in-meta` (default) or `siblings`.
- `gates`: map of child name to string (a command), optional, default empty.

## Harness Definitions

Traces To: R-CFG-012, R-CFG-013, R-CFG-024, R-CFG-031, R-CFG-032, R-CFG-033

The shipped file `agent-harnesses.yaml` (kind `agent-fleet-harnesses`, one top-level `harnesses` map of harness name to definition, validated by its generated schema) is the only home of harness definitions; the fleet configuration holds none, and an agent entry names its harness.
A definition ships only once its live check passes, proven by a test fixture or CI.
A harness definition (meaning in [Generated Commands and Harness Definitions](#generated-commands-and-harness-definitions)) is a map with this closed key set, every field optional:

- `command`: string, default the harness name.
- `herdr_kind`: string, the name herdr knows the harness by, default the harness name; the value of `--kind` for `herdr agent start` and `herdr_send.py` (Q-HERDR-DRIFT).
- `goal`: map with `command` (string, required), `requires` (string), and `probe` (list of string, an argv): how a task is sent as a goal (Q-GOAL-DISPATCH).
- `launch`: map with `command` (list of string, required), `env` (map of string to string), `final_args` (list of string).
- `start_args`, `session_args`: list of string.
- `setting_args`: map with `model`, `effort`, `backend`, each a list of string; a missing key means it cannot be set.
- `ready`, `title`: string (a regex; a pattern with `{name}` and `*`).
- `naming`: string, the command that names the session (such as `/name {name}`).
- `model_command`: string, a slash-command template with `{model}` that changes a running seat's model; it starts with `/` and contains `{model}`.
- `effort_command`: string, a slash-command template with `{effort}` that changes a running seat's effort; it starts with `/` and contains `{effort}`.
- `quit`: string.
- `quit_line`: string, a regex with group `id`.
- `herdr_session_ids`: boolean; `false` distrusts herdr's session ids, absent trusts them.
- `exit_prompt`: string (a regex).
- `blocked_pattern`: string (a regex over the visible screen); a ready seat whose screen matches it is `blocked` ([State Machines](agent-fleet-lib.md#state-machines)).
- `current`: map holding either `file` (path), `model`, and `effort` (strings, field names), or `screen` (string, a regex with groups `model` and `effort`), never both; `effort` is the one thinking or effort level.
- `trust`: map with `step` (`none`, `prompt_per_folder`, or `trusted_workspaces`, required), `record` (path), and `form` (`claude_json`, `codex_toml`, `grok_toml`, `cursor_marker`, or `trusted_list`).
- `stall_ignore`: list of string (a regex whose matches the stall check removes from the output tail before hashing).
- `compacting`: string (a regex over the visible screen that shows the seat is compacting).
- `session_scope`: string, `start_folder` or `global`.
- `session_files`: map with `transcripts` and `running` (paths, required) and `memory` (string, a folder name).

## Configuration Schema

Traces To: R-CFG-002, R-CFG-003

The generated schema fixes the keys, types, the 300-character `purpose` limit, and the closed key sets of [File Format](#file-format), and every tool validates against it first; an unknown key is a configuration error.
The `{root}` and `paths.inboxes` values are relative to the work root.
Rules needing another file or a key comparison stay in code: names differing only in case, whether `harness`, `captain`, and `backend` exist, whether a harness has a template for each value the entry sets, `fleet` equal to the `fleets.yaml` key, and lane checks.
`fleet_agents.py entry validate` runs the schema and those checks and names the key and rule for each error.
The agents file of an agent is fixed at `{root}/{name}/AGENTS.md`.
`paths.inboxes` placeholders: `{Name}` (as written), `{name}` (lowercase), `{root}`; any other token, an absolute path, or a path escaping the work root is an error naming the key.
It needs exactly one name placeholder filling a whole component of its directory part (a custom template is discovered by matching its directory components under the work root, the name component alone or with a `+<lane>/` folder before it); the inbox keeps a fixed `read/` subfolder.

## Names, Paths, and Discovery

Traces To: R-CFG-004, R-CFG-005, R-CFG-006

Names (agent, lane, folder, herdr, assignee, address, sender filter) match case-insensitively and keep their configured or detected spelling; names differing only in case are an error naming both spellings and are rejected before an identity is chosen; message bodies, pane ids, and workspace ids are never changed to match a name; the title pattern of a harness is matched the same way.
To resolve an agent's path: find its folder and lane; expand placeholders (`{root}` first; the agents file is `{root}/{name}/AGENTS.md`), inserting `+<lane>/` before the name component for a peer; join to the work root; walk each component matching existing entries case-insensitively (a missing component and the rest stay as expanded; two matching entries are a hard error naming both).
The home is the directory part of the resolved agents-file path.
Kickoff infers the agent from the working directory with no naming option: the nearest ancestor that is an agent home (a lane folder may precede the name) matched case-insensitively to the `agents` map, failing with the known agents when none; a subdirectory identifies the same agent; a lane or data folder is not a home.
Discovery walks the agent root one level and `+<lane>/` folders one more, skipping `_` folders, inferring nothing from names.
The agent root resolves the same way as the home, so an existing directory whose name differs only in case is the one used.
The work root is `AGENT_WORK_ROOT`, else the nearest ancestor holding `agents/fleet-config.yaml` or the agent root; a named config alone gives `W` from `<W>/agents/...` (a named file in the work root itself, not under `agents/`, also makes that directory the work root); none found is an error naming `AGENT_WORK_ROOT`; running inside `agents/` finds its parent.
The configuration file is the first of `--config`, `AGENT_FLEET_CONFIG`, the `fleet-config.yaml` in the selected fleet's folder (the `folder` of its `fleets.yaml` entry), then built-in defaults; the selected file is read whole; a missing named file or one failing validation is an error record, exit 1.
A `fleets.yaml` entry whose folder holds no `fleet-config.yaml` gives the setup check's `config` finding; a removed `agent-kinds.yaml` is an old format refused as `old_format` (exit 11) with the `agent-fleet-migrate` remedy; there is no `agent_files/` fallback.
Fleet name, highest first: `FLEET_MONITOR_FLEET`, the `fleet` key of the loaded configuration, else the key of a `fleets.yaml` that names one fleet (one naming several and no key names none); a defaulted name is a `note_default`, and a name taken from the configuration also names the file it came from.
Kickoff reports an unusable name as `fleet name or configuration unusable` and goes on; with none the tool fails naming `FLEET_MONITOR_FLEET` to set; `agent_mail.py` keeps its own order.
A tool that has loaded its configuration, such as one given `--config`, reads the key from it and never looks the file up again from the working directory.
The board path is `paths.todos` else `{root}/_data/todos.yaml`; the registry path is `paths.backend_registry` else `backends.yaml` in the configuration folder.
The shared reader (`fleet_config` in the shared library) returns the work root, the effective agents folder (`paths.agents`), `paths`, the `host_load` block, the shipped harness definitions, and the selected `agents` map; every tool gets homes, lanes, identities, and inboxes from it.
`ToolContext` loads the configuration once for a tool that keeps its own file (decision log, work log) and locates the file from the tool's flag, its environment variable, its path in the fleet, then `${XDG_DATA_HOME:-~/.local/share}` (strict mode refuses the last).
`FleetConfig.entry_key(name)` and `agent_at(cwd)` are the lookups.
The decision log reads only paths, the `agents` map, and lane folders (never harness definitions or launch settings), and a configuration error reaches the caller as that tool's own error class.
The decision log's file is `paths.decision_log` else `{root}/_data/decisions.yaml` and its `recorded_by.agent` is the agent at the working directory; a captain's inbox is the `paths.inboxes` template resolved for the captain's name with the captain's `work_area` as the work root.

## Agent Folders and Lanes

Traces To: R-CFG-007, R-CFG-008, R-CFG-023

A lane groups peers doing one type of work (`builders`); a peer is one agent in it (`builder1`).

```text
<repo root>/agents/
  AGENTS.md              (optional, every fleet agent)
  fleet-config.yaml  policy.yaml  policy-schema.yaml
  _data/ todos.yaml  decisions.yaml  worklog/
  captain/ AGENTS.md  _inbox/read/
  +builders/ AGENTS.md  builder1/ AGENTS.md  _inbox/read/
```

Every agent has its own home and inbox; peers never share one.
A direct folder under the root is an agent folder unless it begins with `+` (a lane: shared instructions plus one folder per peer, never another lane) or `_` (reserved for data such as `_data`, `_inbox`); a leading `-` is refused.
Agent names and lane values match `[a-z][a-z0-9_-]{0,31}` in any case; unsafe values are configuration errors and never build paths; names are otherwise free (no numbering rule); a lane name equal to an agent name (ignoring case) is refused naming both.
An agent folder is its lowercase name; a peer resolves to `agents/+<lane>/<name>/`.
Kickoff prints instruction paths least to most specific, skipping missing files, the later winning a conflict: user-wide `AGENTS.md`, repo-root, `agents/AGENTS.md`, `agents/+<lane>/AGENTS.md` (peers), the agent's own.
Each peer has its own entry with its own purpose, harness, and settings; peers differ in everything except their captain and role (`lead` stays a permanent input alias for `captain`); the check reports differing captains or roles (role values compare exactly, captains ignoring case, including a missing value beside a supplied one).
`lane` must equal the containing folder's lane in lowercase (derived from the folder when absent; set outside a lane or different from the folder is an error naming agent, key, and folder); changing it does not move the peer.
A peer folder with no map entry is reported.
`fleet_agents.py entry lane --from --lane [--peer] [--add N] [--dry-run]` turns an agent into a lane, keeping the plan, checks, and writers shared with entry rename.
The peer folder is named by `--peer`, else the agent's own name; the home moves with its `AGENTS.md` and whole inbox, so unread messages, `read/`, and `.gitignore` arrive unchanged.
The entry gains `lane` and keeps its role and captain; a different peer name renames the agent everywhere `entry rename` does.
`--add N` makes the lane hold at least N peers besides the converted agent, each with its own entry copied from the converted one, its own home, and its own inbox; a new peer is named from the peer name without its trailing digits plus the lowest unused number from 1, and the lane counts every entry whose `lane` names it, so a repeat with the same `--add` adds no one.
Every check runs before any change and refuses, changing nothing, naming the cause: a running agent, unreadable agent or herdr state, a lane name equal to an agent name, an invalid, reserved, or taken peer name, an existing peer folder, or a rename that would move an `in_progress` claim the agent holds (its captain releases it first); closed tasks keep the name they were recorded with.
The conversion never writes a lane's shared `AGENTS.md`; when `agents/+<lane>/AGENTS.md` is missing, a note with code `would_create` names it as the place for shared instructions.
The output is a mapping of `agent`, `lane`, `peer`, `dry_run`, and `steps` (one line per step; an empty `steps` means nothing to do and a repeat changes nothing); a failure after the map write leaves the earlier steps done and names the failed step, and rerunning finishes the rest.
Turning a lane back into one agent is not supported.

## Inboxes

Traces To: R-CFG-009, R-CFG-025

A known agent is a key of the `agents` map.
Agents name only the other agent; tools resolve every folder from the configuration.
`inbox.ensure` (agent-fleet, via `require_skill`) takes a known agent's existing home and creates, in order, whatever is missing: `_inbox/`, `read/`, and `.gitignore` holding `*`; it reports a `created` note per path (`would_create` on a dry run, creating nothing).
Only `entry add`, `entry rename`, `entry lane`, and the setup repair also create the home folder (a peer's goes in its lane folder), by asking `inbox.ensure` to; every other caller that finds the home missing refuses, retryable, naming the setup check as the remedy.
It validates every path before creating anything and refuses an escape from the agent root, including by symlink; existing files stay unchanged; a file where a folder belongs is left for the caller; a path created concurrently is neither an error nor noted; a custom `paths.inboxes` for a missing peer uses the same lane folder; an unknown agent is refused; a lane has no inbox.
Kickoff, `herdr_send.py`, `agent_mail.py`, wake writes, setup, and the meta check use it.
`entry validate`, `agent check`, and kickoff's raw-herdr audit only report, running it as a dry run for every known agent.
A report-only command notes a missing known-agent home with `would_create` and does not also report it as an error.

## Fleet Workspaces

Traces To: R-CFG-034, R-CFG-035, R-CFG-036, R-CFG-037, R-SEND-025

A fleet's herdr workspaces are named by the optional top-level key `workspaces`: one label or a list of labels, each a nonempty herdr workspace label.
A string is a list of one, labels compare ignoring case, and a label repeated in another case counts once.
Without the key the list is the fleet's name, so a configuration that names one label or none keeps its meaning.

One shared label resolver reads `herdr workspace list` and matches each label, ignoring case, to a workspace id; it returns the matched workspaces by id with the label each matched, and the labels that matched none.
The daemon's captain and worker labels use the same resolver ([Captain Workspaces](fleet-monitor.md#captain-workspaces)).

Setup, the agent check, and `herdr_send.py` resolve each label through it, then look a seat up by herdr agent name across all the resolved workspaces:

- Setup and the agent check register detected agents from every resolved workspace ([Agents Map](#agents-map), detection) and list the unregistered seats of every one as the fleet's ([Setup Check](agent-fleet.md#setup-check), seat scope).
- A label that no herdr workspace carries registers nothing, and the labels that resolve still register.
  A label of an explicit `workspaces` list adds the `workspace_not_found` note (`from` the label); the default label, the fleet's name, stays silent; no fleet is inferred from unrelated live agents.
- Setup and the agent check refuse a detected name found in two listed workspaces, ephemeral names included, as a usage error (exit 2) that names both workspaces, and write nothing.
- `herdr_send.py` follows [Target Lookup](herdr.md#target-lookup).
- The daemon keeps its own per-captain workspace settings, which [Captain Workspaces](fleet-monitor.md#captain-workspaces) defines.

## Agents Map

Traces To: R-CFG-010, R-CFG-011, R-CFG-035, R-CFG-036, R-CFG-037

The `agents` map records how each named agent is meant to run; herdr cannot report intent, so it is not a roster of live state (no panes, tabs, sessions, status, or tasks are stored); an absent key means no entries; a live agent with no entry counts as cloud.
The entry keys and types are in [File Format](#file-format); any other key, including `home`, is an error.
Rules beyond the types:

- `purpose`: the agent's `AGENTS.md` wins a disagreement.
- `role`: any name; a role in the closed fleet-role list ([The Role List](fleet-roles.md#the-role-list)) is a fleet role and every other role a work role; an agents map with entries and no `role` key anywhere is an old format (`old_format`, exit 11; Q-ROLES).
- `captain`: absent means the entry is a captain or the fleet has one.
- `model`, `effort`: passed as written; absent leaves the runtime default; a setting the harness has no template for is an error naming harness and setting (a value is never dropped).
- `backend`: a registry name or list of names (see [Fleet Budget and Backends](fleet-budget.md)); a cloud `backend` is passed only when the harness has a `backend` template.
`{home}` in a launch template is the agent's home and starting directory, created with missing parents before a tab opens or `cd` is sent, and must be inside the configured agent root (any other path is an error naming it).
Detection (in `fleet_monitor.py`, `fleet_setup_check.py`, and `agent check`; the raw-send audit does not read herdr): register only agents in the resolved fleet workspaces (each captain's workspaces and its worker workspaces, matched by id or label as [Captain Workspaces](fleet-monitor.md#captain-workspaces) states).
Setup and check resolve each of the selected fleet's [workspace labels](#fleet-workspaces) ignoring case and ignoring the caller's `HERDR_WORKSPACE_ID`, which counts only when no fleet is selected and the fleet configuration sets no `workspaces`, and kickoff compares the same way for its caller marker and captain-only sections.
An unresolved label registers nothing from it ([Fleet Workspaces](#fleet-workspaces)), a fleet is never inferred from unrelated live agents, and `agent check` records detected agents only when a fleet is selected, taking the raw named herdr rows before it filters panes back at a shell (the filter stays for the live-difference report).
The ephemeral pattern is a case-insensitive full match of the seat's herdr harness name, a hyphen, then `[a-z0-9][a-z0-9_-]*` (`codex-u12` for a `codex` seat; `coder-u12` is not; the unit token has no length limit and is checked before persistent names are validated); unnamed seats and seats in unlisted workspaces are ignored.
An unsafe persistent name, a missing herdr harness name, or detected names differing only in case are rejected before recording.
A detected name matching an existing key keeps that entry unchanged.
Any other detected name is handled as ephemeral and never written to the map (Q-REG): it is recorded as a `seats.yaml` row with `temp: true` (fleet, herdr spelling as the agent, pane, start time, under the lock, pruned when its seat is gone), the setup check lists it as an `info` ephemeral finding with the step `entry add NAME --role ROLE --purpose TEXT --harness HARNESS`, and a rerun finding the same fleet, agent, and pane returns it with a `returned_existing` note and writes nothing.
A name the daemon cannot record is logged once to the system log until it clears.
Detection writes no configuration; only an explicit `entry add` writes the selected file.
`entry add` (shared helper) writes only the existing selected configuration: it creates neither a configuration nor agent paths when none is selected.
It locks the file (the lock file lives in the fleet's state folder), reloads, checks names and schema, and validates lane semantics and the new agent's planned paths, then completes the paths with a `created` note; setup dry runs give `would_create` notes.
A name clashing with a lane is refused without creating its home, and a missing root is allowed while planning.
An existing non-directory or unreadable configured root stays an error.
Absent peers' declared lanes group and clash, and a declared lane is compared to a folder only when that home exists.
For `fleets.yaml` only the selected fleet changes.
Backend source: an agent's entry alone names its backend and the registry's `type` says local or cloud; the daemon finds each captain's entries through its `work_area`, matches them to the live listing by lowercase herdr name, and rereads on change; with the file missing or invalid it counts that area's agents as cloud and names the error in the next wake; nothing about the match is stored in fleet state.
Changes: the operator edits the file directly or any captain or the operator uses the tool; the tool logs each change to the system log (`agent_entry_change`: `agent`, `key`, `old`, `new`); an entry grants nothing (budget, allocation, and lane rules still apply); a captain moving an agent to another model for longer than a task updates the entry in the same step; a captain launches, relaunches, and stops with `fleet_agents.py agent` and runs `agent check` at kickoff; roster files stay banned.

## Generated Commands and Harness Definitions

Traces To: R-CFG-012, R-CFG-013, R-CFG-024, R-CFG-031, R-CFG-032, R-CFG-033

The tool generates every launch and relaunch command from the entry, the harness, and the live herdr listing; nobody writes or stores one, and `relaunch_command` is refused.
Most harnesses use `herdr agent start <name> --pane <pane> --kind <herdr kind> -- <start_args> <session_args> <setting_args>` (name lowercase); `<herdr kind>` is the harness's `herdr_kind`, else the harness name.
A harness with a `launch` template (for one herdr refuses) runs `herdr pane run` of `launch.command` with `launch.env`, the session and setting arguments, and `launch.final_args`, then polls `herdr agent get <pane>` (retrying only `agent_not_found`, within the start bound; any other read error is the failed-step report) until an agent registers in that pane, then runs `herdr agent rename`; a timeout names the pane and leaves the rename and the commands after it in `remaining`.
Each argument is shell-quoted.
Placeholders: `{session_uuid}`, `{model}`, `{effort}`, `{backend}`, `{home}`; any other is an error naming template and token.
The harnesses are the shipped `agent-harnesses.yaml` ([Harness Definitions](#harness-definitions)); no code hardcodes a harness value, and the harness definition maps `model`, `effort`, and `backend` to arguments.
The pi entry has the naming command `/name {name}` (it prints `Session name set: NAME` and titles the terminal `π - NAME - DIR`), the title pattern `π - {name} - *`, the exit command `/quit`, the session arguments `--session {session_uuid}`, the `goal` record `command: /goal-direct`, `requires: npm:pi-goal-x`, and `probe: [pi, list]`, the `model_command` `/model {model}`, and the `effort_command` `/thinking {effort}`.
The grok entry has the `model_command` `/model {model}` and the `effort_command` `/effort {effort}`.
Meaning of the fields in [File Format](#file-format) that need more than their type:

- `start_args` are fixed, first on every start and resume (a harness's own trust flag may go here); `session_args` resume, with `{session_uuid}`; `setting_args` map `model`, `effort`, `backend` to argument lists, and no entry means it cannot be set (grok has none).
- `ready` is a regex over the visible screen for a finished start with the input box ready; absent within the start wait limit means `failed`.
  `naming` absent means `herdr agent rename` alone; `exit_prompt` is a prompt the exit opens (only claude sets it).
- `current` says where to read the running agent's current model and reasoning level: a `file` path with `~` and the `model` and `effort` field names there, or a `screen` regex with groups `model` and `effort`.
- `trust`: a `none` step with no flag in `start_args` has neither `record` nor `form`; a harness whose trust flag sits in `start_args` has step `none`, and its seats belong only in folders of a repository the operator already trusted; no harness has a trust flag passed only under `--trust`, and the start echo the tool matches includes `start_args`.
- A definition ships only after a live check on a fresh start and a resume, which also records `current`; a test fixture or CI proves it.
- `herdr_kind` is where the `agent-fleet` skill maps a harness to herdr's `kind`: the `herdr` skill and `herdr_send.py` speak only of kinds, and every call that passes a kind to herdr or to `herdr_send.py` takes this value.
- `goal.command` is the text placed before the task when dispatch sends it as a goal (`/goal-direct` for pi), and `goal.requires` names the plugin that provides it (`npm:pi-goal-x` for pi); a harness with no `goal` record does not support goals.
  `goal.probe` is the command that lists installed plugins (`["pi", "list"]` for pi); the setup check runs it without a shell and passes `requires` when a trimmed output line equals it, optionally followed by `@<version>` (Q-GOAL-PROBE); with no `probe` the plugin is `unverified`, not a failure ([Setup Check](agent-fleet.md#setup-check)), and dispatch with `--goal` ([Dispatch](fleet-monitor.md#dispatch)) uses the record.
- `model_command` and `effort_command` change a running seat's model or effort, not its launch command; the generated schema requires each to match its pattern, a leading `/` and then its placeholder (`^/.*\{model\}` and `^/.*\{effort\}`), so a value without either is a configuration error naming the harness and key.
  The quartermaster fills the placeholder and sends the command as one slash command on its own ([Quartermaster](fleet-monitor.md#quartermaster)); a harness with no such command has no running change for that setting.
- `herdr_session_ids` is `false` for a harness whose session ids herdr must not supply ([Seat Session](#seat-session)).

Subagent records are read by the tool, not set by a harness field: for claude the tool reads `~/.claude/sessions/<pid>.json` and the session's `subagents/agent-<id>.jsonl` and `agent-<id>.meta.json`, read-only.
A subagent is running when its `agent-<id>.meta.json` lacks `finished: true`, its session process is alive, and it was active since that process started; a last record that is an unanswered tool call stays running however quiet.
It is waiting when `finished: true` is set but a background command it started has no completion notice; any other subagent does not count.
Every other harness reports subagents as `unknown`.
A harness with no definition in `agent-harnesses.yaml` cannot be used.
A template exists only for a setting a live check confirmed on a fresh start and a resume: codex has no `effort` template, agy and xorc have no flag templates, and cursor has no effort flag (an `effort` value on a cursor entry is an error); grok's trust flag sits in `start_args` and it has no `session_files` because it keeps its folder in its own databases.

## Agent Tool

Traces To: R-CFG-014, R-CFG-015, R-CFG-016

`fleet_agents.py` prints YAML and accepts names in any case.

- `agent launch NAME [PANE]`, `agent relaunch NAME [--clean] [--session ID]`, `agent stop NAME` (exits the agent and leaves its tab open), `agent temp NAME` (records a live no-entry seat as a temp agent and prints the row it wrote; run by the callers `agent launch` allows; another fleet's row is moved only by the quartermaster or operator), and `agent check [--all]` (faults first, the rest counted unless `--all`).
  Launch and relaunch take `--over-allocation`, `--budget-override`, `--trust`, `--dry-run`, and `--wait SECONDS` (waits for the turn to end; nothing interrupts a turn); `agent stop` takes `--dry-run`, and a dry run of launch, relaunch, or stop prints the generated commands and the check results and changes nothing.
- The entry commands are these.
  - `entry list [--captain NAME] [--all]` (each entry with its resolved home and inbox; at most 20, with the count left out and the rerun remedy).
  - `entry show NAME` (the entry with its resolved home and inbox; every command naming one agent refuses an unknown name and lists the known ones).
  - `entry add NAME --purpose --harness [--model --effort --backend --captain --lane --role --lifetime]` (refuses an existing name, naming `entry set`).
  - `entry set NAME KEY VALUE`.
  - `entry unset NAME KEY`.
  - `entry remove NAME` (the entry only).
  - `entry validate`.
  - `entry rename OLD NEW [--dry-run]`.
  - `entry lane` (see [Agent Folders and Lanes](#agent-folders-and-lanes)).
Every change validates before an atomic write that keeps comments and untouched keys; `lifetime: ephemeral` refuses the whole write; project subagent definitions resolve from the work root.
The caller's herdr pane decides who may run a command: an agent's configured captain, the quartermaster, the admiral, or the operator may launch, relaunch, and stop it; only the quartermaster, admiral, or operator may for a captain; an agent acts on itself only to relaunch itself, through [Self Relaunch](#self-relaunch); the refusal names each allowed actor and gives the command `fleet_agents.py agent ACTION NAME`; the guard prevents mistakes and is not a security boundary.
`agent launch`, in order:

1. Refuse an already running agent, a budget refusal, or no backend with room (a start with no allocation room is `allocation_refused`, reason `target_not_ready`, exit 14).
2. Use PANE (at a shell prompt), else the agent's tab, else a new tab named for it.
3. Read the trust step: a `trusted_workspaces` harness whose record lacks the home is refused (error names home, record, step); `none` starts unchecked (the tool writes nothing except under `--trust`).
   A `prompt_per_folder` harness whose record lists the home starts without waiting on dialog chrome (an up relaunch reads this record before it waits for the turn and before it sends anything) (codex counts the home or any ancestor up to the git root, or only the home with no git root; Cursor's slug is the resolved path with each non-alphanumeric run as one hyphen, trimmed).
   With no record the tool starts the agent and on the dialog stops with `needs_trust`, reason `target_not_ready` (exit 14), leaves the agent up, includes in its report the command the operator runs after accepting the dialog, and sends no naming line (idle alone is not ready until the dialog or the ready screen shows within the bound; a timeout names the pane and last lines).
4. Wait within the exit bound until the pane's shell is the foreground and the old name is gone from the agent list (before every start, and after every exit, a stop included; after a stop, a relaunch, and a custom template); start in the home; wait a bounded time for ready; a non-zero start with `agent_not_ready` is not a failed start (treated as the dialog or not ready yet).
5. Name the session through the harness's `naming` with `--no-handoff` and `--again` (not `--disable-working` or `--wait 0`); only `result: sent` counts; a refused or queued send is a failed step with the remaining command; the naming line is sent once more when it does not take, and a failure after that names the naming command; the title check uses the harness's `title` (`{name}` matches exactly, `{name} | *` matches a continuation).
A launch records the seat's session as [Seat Session](#seat-session) states.
A pane is at a shell prompt when `herdr pane process-info` reports equal `shell_pid` and `foreground_process_group_id` (a busy pane or an unreadable record stays unverified); a herdr row at a confirmed shell prompt counts as down even when its agent field is still set; `agent check` inspects every row, and single-agent waits filter by target name first.
The ready wait requires a verified empty input box for every harness (herdr idle is not enough); a harness with no `ready` fails at once; a start the agent rejects at once (returns to the shell, prints `No conversation found`) fails with the pane text without waiting.
`agent relaunch`, in order (a failed pre-exit check exits non-zero and changes nothing):
6. Read the pane and the live session from herdr (a down relaunch whose recorded pane is not at a shell prompt, with no tab at a prompt, is an error naming the pane and saying it is not at a prompt).
7. Run the pre-exit checks: the agent is idle or done (working is refused); its input box is empty (via the safe-send profile); no dialog is open.
   For a `prompt_per_folder` harness the trust record covers the home (`trusted` (for a harness whose record only shows that a file exists, the file existing), `running in the home` when another seat of the harness runs there, or `not checked` when the record names no readable file; otherwise refused even in a dry run, with the manual-start remedy, or `agent stop` then `agent relaunch` when the start shows no dialog).
8. Log `agent_relaunch` with outcome `pending` to the system log, and record the seat's session as [Seat Session](#seat-session) states.
9. Send the exit through `herdr_send.py` and wait within the exit bound until the pane is at a shell and `herdr agent get` answers `agent_not_found` (a bound that runs out is the timed-out report with last step `exit sent`; before moving anything it reads both conditions again and stops with `NAME is not offline in PANE`, naming `agent stop NAME` then `agent relaunch NAME`).
10. Start in the same pane with the session arguments that [Seat Session](#seat-session) gives (none for a clean start) and finish as launch does from the ready wait.
Every exit send counts only a `herdr_send` report of `result: sent` (a queued exit is not a successful exit), waits for a verified empty box first, passes `--no-handoff --wait 0 --disable-working`, and after sending requires the exit text on a new line or the process to leave.
When both fail within a short bound while the agent is still foreground, it resends once with `--again` (every other fleet resend also passes `--again` and never depends on the exit text being at least 20 characters), then fails with the last pane lines and the remaining command; the exit is not typed once the shell is foreground; a refused exit drops its message by id and reports nothing closed.
The sends derive their sender; outside a pane the caller sets `AGENT_FLEET_AGENT=fleet-agents`.
A harness with `exit_prompt` watches new screen lines (lines present before the exit do not count) and herdr `blocked` status on every poll; when the prompt shows the tool stops with last step `exit sent`, quotes the line, and says to keep the session open, names the prompt, the agent, and its pane, lists the remaining commands, tells the operator to let the background work finish or stop it, and says to rerun; it types nothing more.
The quit-line resume reads the id after the last shell echo of the start command this tool ran in that pane (the echo ends its line, apart from trailing spaces, quoted as at start; a fresh echo omits the session arguments; with no echo in the pane history the exit has no resume line).
A prior echo or a longer line does not count; the echo may follow a shell prompt (any prefix other than ASCII letters, digits, underscore, space and `,.:;!?'*-`-only text, or text holding `$` plus more) while the quit pattern matches anywhere after the anchor.
A fresh start requires a quit line after its echo; the last echo line is the anchor even when it is also a quit line, and a line already on the pane before the exit send does not count as the exit or the rename.
Down relaunch (no trust refusal; it stops at the dialog as launch does): no exit; waits for the shell and released name as launch does; a stopped process alone does not prove the name released, and a failed wait reports without starting.
The tool never answers a trust or permission dialog, kills a process, or closes a tab.
When an agent does not exit or start in time, or a later command fails, it stops, reports the last step that worked, and prints the remaining commands with `old_session` and `new_session`; a send running past its bound is the same report.
The relaunch log line (written to the system log) has `action`, `outcome` (`ok`, `failed`, `pending`), `session_type` (`resumed`, `clean`), `old_session`, `new_session` (`pending` while the exit line is awaited at step 8), `pane`, and `step` (one of `start`, `stop`, `exit_sent`, `recorded`, `checked`; never raw command text).
Every launch and relaunch result prints `old_session` and `new_session`, with the values [Seat Session](#seat-session) gives.
A seat in `exiting` returns to `running` on `exit_not_confirmed`.
A preview or a real run is chosen by `--dry-run` alone; no setting changes it.
`agent check` differences with their settling command: `unlisted` (live in an agent home with no entry), `not_running` (information only), `wrong_harness`, `wrong_home`, `unmapped` (a folder with no entry, with its `folder`; reported without stopping; settled by `entry add NAME --purpose TEXT --harness HARNESS` or by moving the folder aside); model and effort are listed `unverified`; exit 1 for `unlisted`, `wrong_harness`, `wrong_home`, or `unmapped`, else 0.

## Seat Session

Traces To: R-CFG-015

The seat's `session` in the monitor state holds the best-known id of the agent in that seat (OQ-17a): `known` with an `id`, `pending` with a `since` time, or `unknown`.
A harness trusts herdr's session ids unless its `herdr_session_ids` is `false` (absent means trusted); a harness that does not trust herdr never uses herdr's ids, live or new, so herdr gives it none (the quit line still applies).
Learning a real id is never a loss, so each id learned is stored at once as `known`: herdr's live id, a quit-line id read after the exit, and the id a resume was given.
The most recently learned real id wins, for every command: a quit-line id B replaces a stored A in the record, in the id to resume, and in `old_session`.
Nothing else replaces a known id before a start is confirmed (ready and named).
`pending` is stored only when no id is known and only while the tool waits for the exit line; `--clean` and `--session` never store it, and a down relaunch never does (it has no exit).

The id to resume is the first of these that gives one: `--session ID`, the quit-line id read after the exit, herdr's live `agent_session`, then the stored `known` id; `--clean` reads no quit line and resumes nothing.
A relaunch, up or down, with no id starts clean as `--clean` does, and its result carries the `clean_fallback` note (names agent, pane, last lines, and both remedy commands); it is not refused.
A launch never resumes: it is a fresh start with no session arguments, so a confirmed launch replaces the old session as a confirmed clean start does.
A confirmed clean start replaces the old session, so the record becomes herdr's new id, or `unknown` when herdr gives none, and any earlier id is stale.

Case values (before the start; start confirmed; start stops first or fails):

- `agent launch`, no known id: `unknown`; herdr's new id as `known`, or `unknown`; `unknown`.
- `agent launch`, known id: the known id as `known`; herdr's new id as `known`, or `unknown`; the known id as `known`.
- `agent relaunch` that resumes an id: the id as `known`; the id as `known`; the id as `known`.
- `agent relaunch --clean`, or with no id found: herdr's live id as `known` when one is read, else the record as it stands (the known id as `known`, or `unknown`); herdr's new id as `known`, or `unknown`; the record before the start.

- A start stops first on `needs_trust`, a ready timeout, a failed naming send, or `agent_not_ready`; a failed or stopped start keeps the record as it stood just before the start, so an id learned during the exit stays.
- An up relaunch with no id known, no `--clean`, no `--session`, and a harness with a quit line stores `pending` before the exit and resolves it on every path: to the quit-line id as `known` when the exit line names one, else to its prior record (`unknown`) when the exit line names none, the exit fails, an `exit_prompt` stops the tool, the exit times out, the stop `NAME is not offline in PANE` occurs, or the seat returns on `exit_not_confirmed`.
- The pre-exit checks and the refusals run first and change nothing; only a launch or relaunch that goes on to act resolves a `pending` older than the exit bound (`exit_bound_seconds`) to its prior record, and a younger one is refused with `session_pending` (exit 10, nothing closed, nothing logged), with the remedy to rerun once the exit resolves.
- `agent stop` stores herdr's session when it gives one, else the quit-line id, else leaves the record unchanged.
- A refused launch or relaunch (including a failed pre-exit check) changes nothing and prints no session fields.
- A dry run changes nothing and prints `old_session` as the stored record, and `new_session` as the id it would resume, `pending` when only the exit line would give it, or `unknown` for a clean start or a launch, and a relaunch dry run prints `session_type` as the start would attempt it; a dry run that finds a younger `pending` prints the `session_pending` refusal with no session fields.
- Every other launch and relaunch result, and the stopped or timed-out report, prints `old_session` (the record just before the start, so after a quit line the quit-line id) and `new_session` (the record after the start is confirmed); each is an id (`known`), or `unknown`, and `pending` only in a dry run, never null; they are equal when the start keeps the record or fails.
- A relaunch result also prints `session_type`, which reports what the start attempted (`resumed` when it used an id, else `clean`); a failure shows in the outcome.

## Self Relaunch

Traces To: R-CFG-020, R-CFG-021, R-CFG-022

`agent-relaunch` is a thin Python entry point of the `agent-fleet` skill (Linux and macOS) that gives a user the same agent back with a clean context: the user types `! agent-relaunch` in the agent's pane.
It takes no arguments and asks nothing, and it works in any named herdr agent pane, in a fleet or not.
It finds the caller from `HERDR_PANE_ID`, takes the agent's name, harness, and fleet entry from the configuration when one exists (else from herdr's pane, harness, and name), reads the current model and reasoning level from the record the harness's `current` definition names, and starts, in a detached new session, `fleet_agents.py agent relaunch <self> --clean` with that model and reasoning level, so the relaunch survives the exit of the agent that started it.
It prints one line before the quit (a clean relaunch, the model kept, and the log path) and writes a log under `${XDG_STATE_HOME:-~/.local/state}/agent-fleet/relaunch/`.
When any step fails, the pane is left at a shell prompt with the reason printed and logged.
A harness with no `current` record cannot keep its model: the command refuses before quitting, naming the harness, and changes nothing.
Every supported harness runs `! cmd` at its prompt, so the command needs no fallback text.
The agent tool lets an agent relaunch itself through this entry point only; the caller guard of [Agent Tool](#agent-tool) otherwise stands.
The setup check asks whether to install the command and, when the user agrees, installs it into `~/.local/bin`; it is optional and nothing else depends on it.

## Trust, Relaunch Into Home, and Rename

Traces To: R-CFG-017, R-CFG-018, R-CFG-019

`--trust` (off by default; logic in `trust_grant.py`, `trust_repo.py`, `trust_records.py`, `trust_file.py`) decides before any exit or start; a refusal changes nothing.
A trust grant never passes a flag that skips permissions.
It reads only the harness's own record; a `none` harness with no flag in `start_args` reports `none needed`.
The proof: the harness's record must list the main checkout itself (the first entry of `git worktree list --porcelain` against the common directory; the home's top-level must itself be an entry; a bare repository, no repository, failed git, or no git has no main checkout; an ancestor does not count) and a missing, unreadable, or unparsable record is no proof (the error names the main checkout, kind, and record).
Per record: `~/.claude.json` `projects."<main>".hasTrustDialogAccepted` true; `~/.codex/config.toml` `[projects."<main>"]` `trust_level = "trusted"`; `~/.grok/trusted_folders.toml` `[folders."<main>"] trusted = true` (the home check is skipped, the flag passes).
Each record class returns one trust state, never stored because the record belongs to the agent's own tool: `trusted`, `untrusted` (no record covers the home), `refused`, `unknown` (the record cannot be read), or `unwritable` (the suite cannot write a record; the operator fixes its location or permission).
The git command runs in the home with `--show-toplevel --path-format=absolute --git-common-dir`, never through the home's own `.git`, and a `.git` file that only names another repository grants that repository's trust to nothing; `~/.cursor/projects/<slug>/.workspace-trusted` for the main checkout's slug; `trustedWorkspaces` holding the main checkout.
The grant: already trusted reports `already trusted`; an exact codex entry for the home with another value is refused (change it by hand); a claude entry with `hasTrustDialogAccepted: false` counts as no entry; a harness whose `start_args` pass `--trust` (grok) reports `flag` and gets nothing more; claude sets `projects."<home>".hasTrustDialogAccepted` true.
Codex appends `[projects."<home>"]` with `trust_level = "trusted"` only if absent (the new text must parse and equal the old plus that entry); `trusted_workspaces` appends the home; cursor and any other record form are refused (the tool writes no guess; the operator accepts the dialog once); the key written is the resolved home, never its parent or the repository.
The write follows a symlink to the real file, changes only the one entry, writes a same-mode temporary file in the same directory and flushes it, rereads just before replacing and retries from new content up to three times then refuses, replaces with `os.replace`, and removes the temporary file on failure.
JSON is parsed strictly and refused on a repeated key or wrong shape and rewritten with its indent.
The write happens after every check, before any exit, and before the start log line, so a refused turn writes nothing.
`--dry-run` stops before it.
The system log gets `agent_trust` (`agent`, `home`, `record`) before the start, and the result carries `trust_grant` (an up relaunch with a granted trust write skips the trust refusal and shows `trust_grant` in place of `trust`) (`action` `none needed`, `already trusted`, `flag`, or `write`, `home`, `main_checkout`, `record`); a `needs_trust` stop, an untrusted-home relaunch refusal, and a `trusted_workspaces` refusal name `--trust` only when the proof and grant would now succeed.
Relaunch into the configured home (an up relaunch that resumes, not `--clean` or down):

1. Read the seat's `cwd` from `herdr agent list`; a move is planned when `session_scope` is `start_folder`, the `cwd` is set and differs from the home; a planned move for a harness with no `session_files` stops before the exit, saying nothing was closed and naming `agent relaunch NAME --clean`; dry runs show `session_move` (`from`, `to`, and `source` when the id is known).
2. When the id is known before the exit, the id and source checks run before anything is sent (for a `start_folder` harness with `session_files` even when no move is planned); a failure stops with nothing sent, recorded, or closed and names the path at fault and the remedy; an id from the exit line is checked after the exit.
3. After the exit and the old process is gone (checks that passed before the exit run again): the id must be a UUID (8-4-4-4-12 hex); the source is `<id>.jsonl` (and an `<id>/` folder) in the old folder's `transcripts` (else exactly one match across every folder the `transcripts` template names, none or several stopping with each match named); the target is the same names in the home's `transcripts`; a source equal to the target needs no move; an existing target stops.
   The tool creates the target, renames the file then the folder (renaming the file back on failure), then starts; after ready and a taken naming, it polls within the exit bound for a `running` record whose `sessionId` is the id and whose `cwd` resolves to the home.
4. A stop after the exit appends `agents stop NAME pane=PANE session=ID` first; a later `agent relaunch NAME` resumes as down without moving files; no session file is overwritten or deleted; a confirmed resume adds `moved` (`from`, `to`).
   An unconfirmed start leaves the seat's session as [Seat Session](#seat-session) states, logs the same `old_session` and `new_session` as the result, reports `session_type: resumed` with a failed outcome, and exits 14 with remedy `agent relaunch NAME --session ID`.
`session_scope` is `start_folder` or `global`; `session_files` has `transcripts`, `running`, and optional `memory` (the name of the memory folder inside the transcripts directory; a leading `~` is the user home; `{folder}` is the resolved folder with every non-alphanumeric character as `-`).
Memory copy (only a relaunch of a running agent, with or without `--clean`, of a harness with `session_files.memory`, claude only) runs after the old process is gone and any move, before the start; `{folder}` is the main checkout of the repository holding the folder (or the folder itself outside a repository); the target is that folder for the home; sources are that folder for the live `cwd` and the memory folder beside a moved transcript.
Sources equal to the target (also through a link) or absent are skipped; the tool creates each copied file with its times and mode, never writes an existing file, keeps (reporting when content differs) an existing target file, skips links and special files, removes a partial copy and reports a failed file while copying the rest, and never changes sources; dry runs show `memory_copy`.
The result adds `memory` (`from`, `to`, `copied`, and `kept`, `failed` paths) with notes at copy time.
`entry rename OLD NEW [--dry-run]` renames one agent everywhere, sharing plan, checks, and writers with `entry lane`.
Checks first (nothing written): load and resolve `OLD`; refuse a new name that fails the rule, is reserved, is held, or equals a lane, and a new home that exists while the old exists; refuse a running agent (naming `agent stop OLD`; a renamed agent is stopped, and its lane is kept) or unreadable herdr or agent state; refuse an `in_progress` task claimed by the agent; validate the map change as `entry set` does.
Plan steps in order (skipping those already in their end state): rename the home folder (carrying `AGENTS.md` and `_inbox/`); write the map under its lock (key and `captain` values; the folder is renamed back if this fails); move a configured inbox outside the home and complete the paths.
Set every policy field that names the agent through the policy setter (a captain's name and its `admiral` reference, the `quartermasters` list, and the admiral name); rewrite the assignee of open tasks and subtasks.
Log `agent_rename_move`, `agent_rename_map`, `agent_rename_policy`, and `agent_rename_board` to the system log (each with `old`, `new`, `count`).
Output: `agent`, `new_name`, `dry_run`, `steps`, `relaunch` (`fleet_agents.py agent launch NEW`), and for a `start_folder` harness `sessions` (the old and new transcript folders, saying launch moves and copies nothing and the operator moves or links the old folder to keep them; a harness with no `session_files` is told its sessions stay under the old folder).
Verification: tests cover each schema rule and cross-check, every create, read, update, and delete command, refused changes leaving the file untouched, name case, and launch, relaunch, and stop for every harness against real herdr in a throwaway named session with inert programs; use the installed herdr or a container (build the test image locally, never publish it).
Skip with a reason once per class when neither is available, but `FLEET_REQUIRE_REAL_HERDR=1` fails instead; a fake only where the real dependency cannot produce the failure, with the reason stated; a live run on scratch agents confirms each shipped template applies model and effort on resume and fresh start.
