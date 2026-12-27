# Specifications

## Overview

This folder holds the technical specifications for the agent fleet suite.
Each specification says how the [requirements](../requirements/README.md) are met, and starts each section with a `Traces To:` line that cites the requirement ids it implements.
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
- [Open Questions](open-questions.md): the decisions that are not made.
