# Kept Behavior Requirements

## Overview

The owner named these behaviors as fixed and working.
Each SHALL behave after the rebuild as it does today, apart from the output and format changes above.

## Requirements

Each requirement ends with a `Carries:` line, and with an `Amends:` line where it changes an existing requirement.

### R-KEEP-001: Session Naming for the Pi Kind

The kind data SHALL keep the session naming and terminal title form confirmed live on pi 1.12.

Carries: existing behavior, no earlier id (R-FLEET-013 covers kind data).

### R-KEEP-002: An Unnamed Caller is Told How to Name Itself

When the calling pane has no agent name, the tool SHALL say so and SHALL give the command that names it.

Carries: existing behavior, no earlier id (R-FLEET-135 covers who may act).

### R-KEEP-003: Fleet Search

Fleet search and the shared matcher SHALL keep their rg-style switches, their sources, their ranking, and whole cards in every hit.

Carries: R-FLEET-244 through R-FLEET-249.

### R-KEEP-004: Long Output in a Private Folder

Output over the line limit SHALL be saved in a private per-user temporary folder, and saved files older than 30 days SHALL be deleted on each save.

Carries: R-FLEET-182.

### R-KEEP-005: Lane Limits

Lane limits SHALL inform captains, and a fleet's allocation SHALL be enforced only when a seat starts.

Carries: R-FLEET-054, R-FLEET-194, R-FLEET-195.

### R-KEEP-006: Relaunch

Relaunch SHALL keep its session continuity, its checks before the exit, and its move to the configured home.

Carries: R-FLEET-124, R-FLEET-184 through R-FLEET-187, R-FLEET-214, R-FLEET-215, R-FLEET-224, R-FLEET-226 through R-FLEET-229.

### R-KEEP-007: Who May Run an Agent

The rules for who may launch, relaunch, or stop an agent, and the trust switch, SHALL stay as they are.

Carries: R-FLEET-135, R-FLEET-241, R-FLEET-242, R-FLEET-243.

### R-KEEP-008: Kickoff

Kickoff SHALL keep printing one YAML document with the same sections.

Carries: R-FLEET-015.
