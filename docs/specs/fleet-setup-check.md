# Fleet Setup Check

## Overview

The setup check reports local fleet setup and the safe fixes it made; its output drives one setup session with the user.
It covers fleets with or without a meta repository, including names, roles, and the optional envoy.
The captain, quartermaster, and admiral follow [Armada](armada.md).
The check uses the shared fleet reader, check_report, and cli_tolerance rather than duplicating them.
The helpers `check_report`, `triage`, and `cap` all belong to the library (`skills/agent-fleet-lib/scripts/`): `check_report` is the package of [Reporting Every Error](meta-repos.md#reporting-every-error), which supplies the error block and the summary line, and `triage` and `cap` are in `cli_tolerance.output`, as [Agent-Friendly Output](cli-tolerance.md#agent-friendly-output) defines, so the check writes none of them itself.

Requirements: [Fleet Setup Check Requirements](../requirements/fleet-setup-check-requirements.md).

## The Script

Traces To: R-SETUP-001, R-SETUP-004

The script is `skills/agent-fleet/scripts/fleet_setup_check.py`, a thin entry point over a library package in `agent_fleet_lib/`, and it needs only the Python standard library and the shared skill `agent-fleet-lib`.

```text
fleet_setup_check.py [--config PATH] [--fleet NAME] [--dry-run]
```

- The command line is read with `cli_tolerance`, so the usual forgiving forms work, and a usage error prints a corrected example.
- The work root is `AGENT_WORK_ROOT` when set, else the nearest folder at or above the current directory that holds `agents/`.
- The fleet configuration is the file `--config` or `AGENT_FLEET_CONFIG` names, else the per-user file under `${XDG_CONFIG_HOME:-~/.config}/agent-fleet/`, else the tracked file under the work root's `agents/`, as [Discovery and Precedence](fleet-config.md#discovery-and-precedence) defines; the per-user file wins whole.
  A `fleets.yaml` holds one configuration per fleet under its `fleets` map, and `--fleet`, else `FLEET_MONITOR_FLEET`, picks the entry; a file with one entry needs no name.
- The shared reader `fleet_config` resolves layout and configuration discovery; the check adds the setup-specific checks defined here.
- `--dry-run` creates nothing and reports each safe fix as a `would_create` note record.
- `--all`, or `--full`, lists every item, not only the problems.
- It runs every check and keeps going after a failure, collecting findings with the `check_report` library.

Exit status:

- `0`: every item is present and right.
- `1`: one or more setup steps remain, which is the attention convention, or the check itself failed, such as a configuration file that cannot be read or parsed as YAML; the report's `items` and the error record's `code` tell the two apart.
- `10` (`refused_retryable`): no work root and no way to find one, with the error code `work_root_not_found`, because setting `AGENT_WORK_ROOT` or running from a work area clears it.
- `2`: usage error.

## The Report

Traces To: R-SETUP-001, R-SETUP-003, R-SETUP-004

The output is YAML on standard output, then the error block of `check_report`:

```yaml
fleet: example
work_root: /work/example
items:
  - area: envoy
    id: envoy-agent
    status: missing
    detail: no agent named Envoy in the agents map
    step:
      why: >-
        An envoy gives the user one clean thread to direct the fleet.
      question: Do you want an envoy agent?
      options:
        A: Yes, add an envoy (recommended)
        B: No, not now
fine:
  present: 24
  info: 2
notes:
  - {code: created, file: agents/+builders/builder2/_inbox/}
  - {code: created, file: agents/+builders/builder2/_inbox/read/}
  - {code: created, file: agents/+builders/builder2/_inbox/.gitignore}
```

- `items` lists every `missing` or `wrong` check first, then, only with `--all` (or `--full`), every other check, each group in a fixed order by area, each item with `area`, `id`, `status` (`present`, `missing`, `wrong`, or `info`), and `detail`.
  `fine` counts the `present` and `info` items by status, as [Agent-Friendly Output](cli-tolerance.md#agent-friendly-output) describes.
  An `info` item reports something that is not an error, such as an ephemeral seat or a check that was skipped with its reason.
- An item that is `missing` or `wrong` and needs the user carries a `step` with `why`, a `question`, lettered `options`, and the recommended option marked.
  The script suggests the question, and the agent still asks it and never assumes the answer.
- A role step lists every merged role and its purpose, without truncating the catalog, and carries `name_question` and `suggested_name` for the next name question.
  The `name_question` says the name is the operator's choice and `suggested_name` only a default.
  Lettered options continue with `AA` after `Z` when needed.
- `notes` lists each safe fix made, or, with `--dry-run`, each fix that would be made.
  Name repairs replace each `@` in agent and fleet names with `_`, update agent references, and report old and new names; a collision refuses the whole write.
- After the YAML, the error block has one `error: [<area>] <id>: <detail>` line for each `missing` or `wrong` item, and the last line is the summary of Reporting Every Error.
  The summary counts one error per item, so `tail -n <lines + 1>` shows the findings without the YAML.

## Areas

Traces To: R-SETUP-002, R-SETUP-007, R-SETUP-011, R-SETUP-012, R-ROLE-023, R-ROLE-026, R-ROLE-027

Each area uses the tools' own validators; only the documented automatic registration and path repairs write to disk.
The areas are checked in this order:

1. `herdr`: the `herdr` command is installed, and `herdr agent list` answers within the fixed 30 second limit of the fleet specification.
   Report detected persistent agents through [Detected Agents](fleet-config.md#detected-agents), preserving workspace scope and the ephemeral exclusion; nothing is written for them until the operator gives a role.
   Each is a `missing` item with its pane, workspace, and fleet, and the step `entry add NAME --role ROLE --purpose TEXT --tui TUI`.
2. `agent-clis`: for each agent in the `agents` map, the command its kind starts with, from the merged agent kinds, is on the path: the kind's `command` value when it has one, else the kind's name.
3. `names`: the `agents` map has a captain and, when the user wants one, an envoy, each found by its `role` key.
   With no captain, an entry with `role: admiral` acts as captain, as [Armada](armada.md) allows, and the item names the admiral as acting captain; with neither, the item is `missing` and names both a captain and an admiral acting as captain.
   When the fleet has a valid policy, one item per policy captain compares its name with the agents map, as [Policy Captains](#policy-captains) defines.
   A detected persistent agent has no entry and so no role; the `herdr` area's item for it asks which role it should have.
   Every other configured agent also needs one role.
   An entry with a `role` that is not in the merged role list of [Fleet Roles](fleet-roles.md) is `wrong`.
   When the map has no entries for the captain or the envoy, or the user has not yet chosen names, the step asks what to name each agent, as The Setup Flow describes.
   The `relays` item is `missing` while the configuration has no `relays` key, as [Trusted Relays and Routine Work](fleet-roles.md#trusted-relays-and-routine-work) defines.
4. `config`: which fleet configuration files exist and which one is used: the per-user `fleet-config.yaml` and `fleets.yaml` under `${XDG_CONFIG_HOME:-~/.config}/agent-fleet/`, and the tracked `agents/fleet-config.yaml` and `agents/fleets.yaml`, as [Fleet Configuration and Agent File Layout](fleet-config.md#discovery-and-precedence) defines.
   It is `wrong` when the file fails its schema, names another fleet, when the work root tracks both `agents/fleet-config.yaml` and `agents/fleets.yaml`, when both a tracked and a per-user file exist (the tracked one is ignored, and the item says so), or when a `fleet-config.yaml` sits at an old place, the work root itself or `agent_files/`, which nothing reads.
   It is `missing` when none exists, with a step that asks where the file should live: per-user (recommended), or tracked under `agents/`.
5. `work-root`: the work root holds `agents/` and `agents/_data/`.
6. `agent-homes`: each agent has its folder, `agents/<name>/`, or `agents/+<lane>/<name>/` for a peer, as [Peer Agents in Lanes](fleet-config.md#agent-folders-and-lanes) defines; its own `AGENTS.md` is optional.
   It is `wrong` when a `lane` key does not match the folder, when a folder under `agents/` or a lane folder has no `agents` map entry, when a lane name equals an agent name, or when the peers of one lane name different captains.
7. `inboxes`: complete known agents' homes and inbox contents through [Missing Inboxes](fleet-config.md#missing-inboxes) before reporting the home checks.
   The shared reader creates missing homes too and reports each created path once; unknown names receive no paths.
   Refresh layout discovery after repairs so repaired homes are reported present.
   In dry runs, retain the missing findings and print each would-create Note without writing.
   Agent names and `lane` values that are not safe names (`[a-z][a-z0-9_-]{0,31}` in any case) are a `wrong` item of the `config` area, and those entries are left out of every other area, so no path is built from them.
8. `task-board`: `agents/_data/todos.yaml` exists and parses as a task file; for a [standalone captain](fleet-roles.md#standalone-captain) a missing board is `info`.
9. `decision-log`: `agents/_data/decisions.yaml` exists and passes the decision-log skill's validation, when that skill is installed; without it the item is `info`.
10. `work-log`: the work log root, `agents/_data/worklog/`, and its root file `work-log.yaml` with a known IANA time zone, as [Time Zone](fleet-setup-check.md#work-log-root-repair) defines.
   A root that does not exist yet is `present`, since the first entry creates it.
   A root with no day files yet is `present`, since the first entry creates them.
   A root with day files and no root file is `wrong`, with a step that points to the repair of [Root File Repair](fleet-setup-check.md#work-log-root-repair).
11. `daemon`: the fleet monitor unit for this fleet, `fleet-monitor@<fleet>.service` under systemd or the matching launchd job from the skill's templates, is installed, enabled, and running, found with read-only `systemctl --user` or `launchctl` calls.
    A missing unit is a step that names the template and the setup guide, because no tool installs or enables a job.
    With `setup.fleet_monitor: declined` in the configuration, the item is `present` as declined, and neither the unit nor `boot-order` is looked up until the user removes the setting; the step offers that answer.
    For a standalone captain, a unit that is not installed, enabled, or running is `info`, since only a task force needs it.
    A second item, `boot-order`, runs the read-only `systemd-analyze --user verify default.target fleet-monitor@<fleet>.service` and is `wrong` when its output reports an ordering cycle, naming the units in the cycle and the fix in [Boot Order](#boot-order); it is `present` when no cycle is reported, and `info`, not applicable, on any system other than Linux or when `systemd-analyze` is not on the path.
12. `skills-sync`: not carried; the host skills collection owns the skills sync check and reports its state (R-PKG-010), and this setup check neither asks about it nor reports it.
13. `meta`: only when the configuration has a `meta` block or the work root holds a meta repository (a `.gitmodules` file), the script runs `fleet_meta.py check` and lists each of its findings as an item of this area, with the same ids; it does not repeat any of that check's logic, and a missing inbox the meta check creates is reported once.
    The call is in process and skips the meta check's inbox step, because the `inboxes` area already creates the inboxes, as [Meta Repository Needs](meta-repos.md#meta-repository-needs) says.
14. `envoy`: the agents map has an entry with `role: envoy`.
    A fleet with none gets a step that asks whether the user wants one, with the reasons of [Why an Envoy](fleet-setup-check.md#the-report), unless the configuration holds `setup.envoy: declined`; for a standalone captain it is `info`.

The `herdr` area first lists detected persistent agents through [Detected Agents](fleet-config.md#detected-agents), preserving workspace scope and the ephemeral exclusion, and writes no entry for them.
The `herdr` and `agent-homes` areas then list remaining unregistered live seats as informational items with pane, workspace, and fleet; identify an excluded ephemeral seat as ephemeral and a persistent seat awaiting configuration as unconfigured persistent.
These informational items write no seat record and are not errors.

### Seat Scope

Traces To: R-SETUP-003, R-SETUP-010

The fleet's workspaces are the workspace that registration resolves, plus the `worker_workspace_id` of each [policy](armada.md) captain whose `work_area` is the work root.
With no configuration file there is no registration and so no resolved workspace; an unreadable or absent policy adds no captain workspace.

- With at least one fleet workspace, list only the seats in those workspaces, each naming the fleet.
  Add one `info` item, `other-workspaces` in the `herdr` area, when unregistered seats live elsewhere: `N seats in other workspaces (w3, w4) are not this fleet's`.
- With none, list every seat with `fleet unresolved` instead of the fleet name, sorted by workspace, and add a `missing` item, `fleet-workspace` in the `herdr` area, whose step asks which workspace is this fleet's, with one option per workspace naming its seats and a last option for none of them.
  The answer is acted on by labelling that workspace with the fleet name, which the next run resolves.
Decision 10 of [Fleet Roles](fleet-roles.md#decisions) is superseded by the owner's auto-add rule; absence from the map alone does not make an agent ephemeral.

### Policy Captains

Traces To: R-FLEET-222, R-FLEET-223, R-SETUP-007

`fleet_monitor_policy.py check` and the `names` area compare each policy captain's name, without regard to case, with the agents map of the fleet configuration for its `work_area`.
An admiral acting as captain is compared the same way.
For a captain whose `work_area` is this work root, the setup check uses the map it already selected.
The setup check's item is `policy-captains.<N>.name`, or `policy-admiral.name` for an acting captain.

- A name with an entry passes, the default name `captain` included.
- A name with no entry in a map that has entries is an error record in `check`, with exit `1`, and `wrong` in the setup check.
  It names the work area and the fix, `fleet_monitor_policy.py --fleet <fleet> set captains.<N>.name <seat>`, or `set admiral.name <seat>` for an acting captain.
  `<seat>` is the map's own captain when it has one, and the error says when the name is a seeded placeholder (`captain`, `captain2`, and so on).
- With no agents map, a placeholder name is a `warnings` record in `check` and `info` in the setup check, and any other name passes.
- A configuration that cannot be read is also a `warnings` record in `check` and `info` in the setup check.

The comparison is never part of the validation that `set`, the daemon, and other readers share, so a policy can be written before the map exists.

The acting-captain settings are `work_area`, `workspace_id`, and `worker_workspace_id` under `admiral`.
With no captains, the policy is validated by how many of them the admiral has:

- All three: the admiral acts as captain.
- None: the policy is valid and has no captain to wake, and `check` reports a note record of code `no_captains` that says so.
  Sending an [agent note](fleet-notifications.md#agent-notes) is refused, since each note is recorded in a captain's fleet log.
- Some: validation refuses the policy and names the missing ones.

With neither a captain nor an admiral, validation refuses the policy unless it is [budget-only](fleet-budget.md#budget-only-policies).

## Boot Order

Traces To: R-SETUP-011

The `boot-order` item reads only the output of `systemd-analyze --user verify default.target fleet-monitor@<fleet>.service`; it never edits a unit.
A reported cycle is `wrong`, and the item's message names each unit in the cycle and the ordering line that closes it.
The fix is to remove that line, which is a `Before=` on the monitor unit, or an `After=` on `herdr.service` that names the monitor unit, so that the monitor unit stays ordered only `After=herdr.service`, as the monitor unit's own definition says.
The step shows the commands, `systemctl --user edit` on the unit that holds the line and then `systemctl --user daemon-reload`, and the agent runs them only when the operator agrees, because the check only reports.
After the fix the next run reports `present`.

## Work Log Root Repair

Traces To: R-SETUP-002, R-SETUP-003

The check validates the root file's IANA time zone and reports a repair question rather than guessing a zone or rewriting history.
When applying the user's repair answer, preserve a copy first under [Tool-Maintained File Repair](file-repair.md).
Recover a missing or unparsable root from the newest day file by name that supplies a valid `meta.timezone`, write the root with that zone and the current time as `created`, and report a note record of code `created` with the root file in `file`, the zone in `to`, and the day file in `from`.
When no day file supplies a valid zone, ask for the time zone; an installed work-log tool reports its `timezone` command and changes nothing.
An existing root with an unknown IANA zone is an error and is never repaired by guessing.

## The Setup Flow

Traces To: R-SETUP-005, R-SETUP-006, R-SETUP-007

The flow is the one place that says how first-time setup runs, and it applies to a fleet with or without a meta repository.
It is run by the captain or by the agent the user asks, with the `grill-me` skill:

1. Run the check.
   When it exits `0`, setup is done, and the agent says so briefly.
2. Otherwise explain, in a few plain sentences, what the setup is, why the fleet needs it, and what the check found, before asking anything.
3. Ask the `step` questions one at a time, in the order of the report, naming first, each with lettered options, a recommendation, and room for another answer.
   Never assume an answer.
   Skip the later questions that an earlier answer settles, for example the meta questions when the user says the project has no meta repository.
4. When all answers are in, set the system up from them: write the configuration and instruction files, from the examples where they apply, and create the missing folders, showing what changes before writing over anything that exists.
   Record each answer in the selected configuration.
5. Rerun the check, and repeat from step 3 for what remains, until it exits `0`.
   When the same item stays missing or wrong after two reruns, stop and ask the user, and record a decision-log card if no user is present.

The meta repository, envoy, and configuration home questions are the `step` questions of the `meta`, `envoy`, and `config` areas.
The meta area delegates to its tool when installed, and an envoy gives the operator one clean thread for fleet direction.
This flow asks those questions; there is no separate onboarding sequence.

The `names` step asks each agent's name and role together, as [Fleet Roles](fleet-roles.md#setup) says, one question at a time, with a suggested default: the captain (default `captain`), the envoy (default `Envoy`), and each worker lane, such as `Builder` for the workers and `Reviewer` for the reviewer.
Before the first name question it says, in plain friendly words, that unique names make it easier to tell the agents apart, and are colorful and make working with them more fun.
It suggests a name only as a default, never chooses one for the user, and accepts the default on request.
A lane of peers follows [Agent Folders and Lanes](fleet-config.md#agent-folders-and-lanes): ask for the lane and each peer's own free name, without deriving numbered names; each peer gets its own `agents` entry with `lane` set.
The answers are written as the `agents` map keys, with `role` set on the captain and the envoy, so the later steps find them by role.
Names are asked before the questions that use them, so the envoy question and the configuration home question refer to the names the user chose.

## Where It is Called

Traces To: R-SETUP-005

The skill's kickoff wording says to run `fleet_setup_check.py` the first time an agent uses the skill in a work area, and to follow the setup flow when it does not exit `0`.
The kickoff script itself is unchanged and runs after setup is clean.
The Fleet Setup guide points to this flow instead of keeping its own manual steps.

## Integration Points

Traces To: R-SETUP-005, R-SETUP-006, R-SETUP-007

The integration homes are:

- [Fleet Configuration](fleet-config.md#configuration-schema), its schema, and its shared reader.
- [Fleet Roles](fleet-roles.md#project-roles) for the merged role list and the refusal of a role-free map.
- Agent Fleet skill and setup guide for first use.
- The meta repository and envoy onboarding references use [The Setup Flow](#the-setup-flow).

## Decisions

Traces To: R-SETUP-005, R-SETUP-006, R-SETUP-007

1. How the check finds the envoy and the captain.
   Answered by the owner: an optional `role` key on an `agents` map entry, such as `role: envoy` and `role: captain`; a map with entries and no `role` key is an old format, refused with `old_format` (exit `11`) and the remedy of running the `agent-fleet-migrate` skill (Q-ROLES).
2. Whether a declined envoy is remembered.
   Answered by the owner: yes, as `setup.envoy: declined` in the fleet configuration, and later checks do not ask again until the user removes it.
3. Whether the check may start the fleet monitor unit for the user.
   Answered by the owner: no; the check only reports, and the agent shows the commands.
4. Whether other roles get a `role` value.
   Answered by the owner: yes; the roles are the shipped list of [Fleet Roles](fleet-roles.md#the-role-list), and a fleet may add its own.
