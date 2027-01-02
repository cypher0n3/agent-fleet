# Specifications

## Overview

This folder holds the technical specifications of the agent fleet suite.
Each section starts with a `Traces To:` line that cites the [requirement](../requirements/requirements.md) ids it implements.
Each shared rule (file envelope, output, exit codes, repair, locks, times, state machines) is stated once in the shared library specification and only referenced elsewhere.
Skill migration belongs to `agent-fleet-migrate`, and skills sync belongs to dotagents; neither is specified here.

## Specification List

- [Shared Library](agent-fleet-lib.md): loading, the gate, the file envelope and its models, output, exit codes, derived values and the caller, tolerant input, repair, the YAML and schema subsets, the tool header on every YAML file a tool writes, locks, live configuration, and state machines.
- [Safe Send](herdr.md): the checks, tiers, steering, retries, saved messages, and outcomes of the send tool.
- [Decision Log](decision-log.md), [Work Log](work-log.md), and [Task Management](task-management.md): the three tools that keep shared records.
- [Agent Fleet](agent-fleet.md): layout, content placement, kickoff, mail, search, fleet rename, and the setup check.
- [Fleet Configuration](fleet-config.md): configuration, the agents map, harness definitions, and the agent tool.
- [Fleet Monitor](fleet-monitor.md): the one daemon service with its features and built-in liveness, wakes, dispatch and its queue, the no-idle ladder, the quartermaster, notifications, and the monitor files.
- [Fleet Budget and Backends](fleet-budget.md): pools, records, the watch, backends, and seat allocation.
- [Fleet Roles](fleet-roles.md): roles, lifetimes, identities, the armada, channels, and the envoy.
- [Meta Repositories](meta-repos.md): the meta repository pattern, the pin, worktrees, and checks.
- [Pi Plugin](pi-plugin.md): the package files, the agent folder test, the kickoff run and its delivery, and the skills link.
