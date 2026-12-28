# Specifications

## Overview

This folder holds the technical specifications for the agent fleet suite.
Each specification says how the [requirements](../requirements/README.md) are met, and starts each section with a `Traces To:` line that cites the requirement ids it implements.
The carried specifications describe the tools as they are today, and they trace to the carried ids.
Where a carried specification disagrees with a new one, the new one governs, and [Open Questions](open-questions.md) lists the carried sections that need a rewrite.
The specifications are a draft for the owner's review until the owner approves them, and [Open Questions](open-questions.md) lists what is undecided.

## Specification List

- [Packaging and Shared Code Loading](packaging.md): the repository layout, the install source, how a tool finds `agent-fleet-lib` and its sibling skills, and the gate.
- [State Machines](state-machines.md): the rules for defining, storing, refusing, and publishing a state machine, with the shared machines.
- [Agent Fleet State Machines](state-machines-agent-fleet.md): the monitor, wake, check, alert, backend, and budget machines.
- [Herdr State Machines](state-machines-herdr.md): the send outcome, the saved message, and background delivery.
- [Decision Log State Machines](state-machines-decision-log.md): the decision card.
- [Task Management State Machines](state-machines-task-management.md): the task status and the task claim.
- [File Formats](file-formats.md): the header, closed lists, time form, addresses, counters, and schemas, with the file documents below.
- [Agent Fleet Files](file-formats-agent-fleet.md), [Herdr Files](file-formats-herdr.md), [Decision Log File](file-formats-decision-log.md), [Task File](file-formats-task-management.md), and [Work Log Files](file-formats-work-log.md): each file's fields, closed lists, and examples.
- [Output Contracts](output-contracts.md): the output document, result, error, and note records, and the exit-code table.
- [Old-Format Refusal](old-format-refusal.md): how an old file is told from a new one and refused.
- [Safe-Send Behavior](safe-send.md): the checks, tiers, and saved messages of the send tool.
- [Kept Behaviors](kept-behaviors.md): the behaviors that stay as they are.
- [Agent Fleet Coordination](agent-fleet.md), [Policy Key Index](policy-key-index.md), [Fleet Configuration and Agent File Layout](fleet-config.md), [Backend Capacity](backend-capacity.md), [Fleet Budget](fleet-budget.md), [Fleet Notifications](fleet-notifications.md), [Fleet Search](fleet-search.md), [Fleet Rename](fleet-rename.md), and [Fleet Configuration Folder](config-paths.md): the carried fleet specifications.
- [Agent Mail](agent-mail.md), [Fleet Roles](fleet-roles.md), [Armada](armada.md), [Envoy Agents](envoy-agents.md), [Fleet Setup Check](fleet-setup-check.md), and [Meta Repositories](meta-repos.md): the other carried fleet specifications.
- [Tolerant CLI](cli-tolerance.md), [File Repair](file-repair.md), [YAML Subset and Schema Subset](yaml-lite.md): the carried shared-code specifications.
- [Decision Log](decision-log.md), [Task Management](task-management.md), and [Work Log](work-log.md): the carried tool specifications.
- [Moved Specifications](moved-specifications.md): the sections that are not carried, kept word for word for the host skills collection and the migration skill.
- [Open Questions](open-questions.md): the decisions that are not made.
