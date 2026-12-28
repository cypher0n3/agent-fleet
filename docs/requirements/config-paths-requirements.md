# Configuration Folder Requirements

## Overview

These requirements put fleet configuration under one folder, with one file per area and one folder per fleet, while shared CLI settings sit directly in that folder.
The [Fleet Configuration Folder](../specs/config-paths.md) specification describes how each requirement is met.

## Requirements

Each requirement below carries the next free `R-FLEET` number, continuing the [Agent Fleet Coordination Requirements](agent-fleet-requirements.md) and the [Command Input Requirements](cli-input-requirements.md).

### R-FLEET-157: Fleet Configuration Folder

Configuration SHALL use `${XDG_CONFIG_HOME:-~/.config}/agent-fleet/` for the user-wide `fleet-config.yaml` or `fleets.yaml`, the host-shared backend registry `backends.yaml`, and one folder per fleet at `fleets/<fleet>/` holding that fleet's policy, policy schema, hang watch list, and launchd plists, and, directly in that folder, the shared `cli.yaml` and the task tool's `todos-config.yaml`.
Each file SHALL be optional, and a missing file SHALL mean every default.
Project file placement and selection follow [R-FLEET-070](agent-fleet-requirements.md#r-fleet-070-fleet-configuration-discovery-and-precedence); `--config` and `AGENT_FLEET_CONFIG` remain explicit overrides.

Rationale: One folder per program is where a user looks for its settings, and one file per area keeps each small.

### R-FLEET-158: Old Paths Move on First Read

Not carried: this requirement is compatibility code, which the `agent-fleet-migrate` skill holds and this repository does not (R-MIG-001, R-MIG-002), with its text kept in the [moved requirements](moved-requirements.md).

### R-FLEET-159: Installed Launchd Jobs Keep Their State Through a Move

Not carried: this requirement is compatibility code, which the `agent-fleet-migrate` skill holds and this repository does not (R-MIG-001, R-MIG-002), with its text kept in the [moved requirements](moved-requirements.md).

### R-FLEET-160: Systemd Units Need No Move

The systemd unit templates SHALL name no path inside a fleet's configuration folder, so a move SHALL need no `systemctl` call.

### R-FLEET-161: Old Path Fallback

Not carried: this requirement is compatibility code, which the `agent-fleet-migrate` skill holds and this repository does not (R-MIG-001, R-MIG-002), with its text kept in the [moved requirements](moved-requirements.md).
