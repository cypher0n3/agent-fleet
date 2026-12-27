# Fleet Configuration Folder

## Overview

Fleet configuration lives under `${XDG_CONFIG_HOME:-~/.config}/agent-fleet/`, with one file per area and one subfolder per fleet.
Shared CLI settings and the task tool's settings sit directly in that folder.
Moving a fleet folder from an old path is compatibility code, which the `agent-fleet-migrate` skill holds, and the moved sections are kept in the [moved specifications](moved-specifications.md).
The requirements are in [Configuration Folder Requirements](../requirements/config-paths-requirements.md).

Traces To: R-FLEET-157, R-FLEET-160

## Layout

The configuration folders hold these files, each optional:

```text
~/.config/
  agent-fleet/
    fleet-config.yaml       # selected whole file; or fleets.yaml for several fleets
    backends.yaml           # host-shared backend registry
    fleets/<fleet>/
      policy.yaml
      policy-schema.yaml
      hang_watch.yaml
      launchd/
  cli.yaml                  # shared CLI settings, from Command Input
  todos-config.yaml         # task tool ref kinds and trackers
```

`~/.config` stands for `${XDG_CONFIG_HOME:-~/.config}` throughout, and `XDG_CONFIG_HOME` counts when it is set and not empty.
Each file is optional, and every setting in it has a default, so a missing file means every default.
Each fleet keeps its own folder because the daemon reloads a fleet's policy on its own.

- `cli.yaml` holds `stdin_wait_seconds`, the wait of [Reading Standard Input](cli-tolerance.md#reading-standard-input).
- `todos-config.yaml`, kind `agent-fleet-todo-settings`, holds the user's default ref kinds and trackers for the task tool, under a board's own settings, as [Settings](task-management.md#settings) describes.
- `backends.yaml` is the host-shared registry of [Backend Capacity](backend-capacity.md), so it sits beside the fleet folders and not in one; a fleet's policy can still name another file in `backends.registry`.
- `fleets/<fleet>/launchd/` holds a fleet's manually started launchd plists on macOS, as Fleet Monitor Setup places them.

The shared helper `skills/agent-fleet-lib/scripts/config_paths/` names the fleet folder and shared CLI settings path, resolves the XDG config, state, and data base folders with a blank variable read as unset, so every tool finds the same files.

## Installed Units

Traces To: R-FLEET-160

The systemd unit templates name no path in a fleet's folder: each `ExecStart` passes `--fleet <fleet>` and no `Environment` line names the folder, and the unit files live in `~/.config/systemd/user/`, outside it.
So a change of the folder's location needs no `systemctl` call.

## Changes Elsewhere

Every specification, skill, reference, template, and test names the new paths.
Tracked configuration lives at `agents/fleet-config.yaml` or `agents/fleets.yaml`, never both.
Selection, whole-file precedence, and creation exclusivity follow [Fleet Configuration and Agent File Layout](fleet-config.md#discovery-and-precedence); `--config` and `AGENT_FLEET_CONFIG` remain explicit overrides.

## Out of Scope

- Data and state folders under `XDG_DATA_HOME` and `XDG_STATE_HOME`, which a later draft can align the same way.
- Configuration that belongs to other programs, such as herdr, systemd, or the agent tools.
