# Requirements

## Overview

This folder states the requirements for the agent fleet suite.
The suite is five skills and their shared code: `agent-fleet`, `herdr`, `decision-log`, `work-log`, and `task-management`, with the shared skill `agent-fleet-lib`.
The requirements say what the suite must do, and the [specifications](../specs/README.md) say how it does it.
Each fact lives in exactly one of the two, as the [documentation standard](../docs_standards/requirements_and_specs.md) says.

The suite's existing requirement documents keep their ids.
These documents add only what the rebuild changes or newly requires.
The [Carry-Forward Register](carry-forward-register.md) lists every existing requirement document and what happens to it.

Each requirement ends with a `Carries:` line.
The line names the existing id it carries forward, or says `new`, or says `existing behavior, no earlier id`.
An `Amends:` line names an existing requirement whose text must change to agree, and the carried requirement then ends with an `Amended by:` line that names the amending requirement.
A carried requirement keeps its text apart from those changes and from the removal of private names.
A finding cited as F01 to F21 comes from the audit of unstructured text, and the [State Inventory](state-machine-requirements.md#state-inventory) lists the 27 machines of the audit of state machines.

## Terms

- Host skills collection: the repository that installs this suite as an external skill.
- Tool-maintained file: a file that only one of the suite's tools may change.
- Record: a stored or printed item with named fields, as opposed to a sentence.
- Closed list: a fixed set of allowed values, defined in one place.
- Old format: a tool-maintained file written before the changes in the [On-Disk Format Requirements](on-disk-format-requirements.md).

## Requirement Documents

- [Packaging and Install Requirements](packaging-requirements.md): what the repository holds and how it installs, ids `R-PKG-NNN`.
- [Implementation Requirements](implementation-requirements.md): the language and the quality gate, ids `R-IMPL-NNN`.
- [State Machine Requirements](state-machine-requirements.md): every item whose behavior depends on its state, ids `R-STATE-NNN`.
- [Structured Output Requirements](structured-output-requirements.md): what tools print and log, ids `R-OUT-NNN`.
- [On-Disk Format Requirements](on-disk-format-requirements.md): the stored formats and their changes, ids `R-FMT-NNN`.
- [Old Format Requirements](old-format-requirements.md): the refusal of files written before the format changes, ids `R-COMPAT-NNN`.
- [Migration Boundary Requirements](migration-boundary-requirements.md): what stays out of the repository, ids `R-MIG-NNN`.
- [Safe-Send Requirements](safe-send-requirements.md): the send behavior that must not change, ids `R-SEND-NNN`.
- [Kept Behavior Requirements](kept-behavior-requirements.md): the behaviors named as fixed and working, ids `R-KEEP-NNN`.
- The carried documents of the fleet, each linked here:
  - [Agent Fleet Coordination Requirements](agent-fleet-requirements.md)
  - [Backend Capacity Requirements](backend-capacity-requirements.md)
  - [Command Input](cli-input-requirements.md)
  - [Agent-Friendly Output](cli-output-requirements.md)
  - [Configuration Folder](config-paths-requirements.md)
  - [Agent Notes](agent-notes-requirements.md)
  - [Agent Rename](agent-rename-requirements.md)
  - [Fleet Rename](fleet-rename-requirements.md)
  - [Fleet Policy](fleet-policy-requirements.md)
  - [Fleet Search](fleet-search-requirements.md)
  - [Fleet Budget](fleet-budget-requirements.md)
  - [Relaunch Home](relaunch-home-requirements.md)
  - The ids are `R-FLEET-NNN`.
- The carried documents for other areas, each linked here:
  - [Agent Mail](agent-mail-requirements.md)
  - [Fleet Roles](fleet-roles-requirements.md)
  - [Armada](armada-requirements.md)
  - [Envoy Agents](envoy-agents-requirements.md)
  - [Fleet Setup Check](fleet-setup-check-requirements.md)
  - [Meta Repositories](meta-repos-requirements.md)
  - [Peer Agents](peer-agents-requirements.md)
  - [Task Management](task-management-requirements.md)
  - [Work Log](work-log-requirements.md)
  - The ids are `R-MAIL-NNN`, `R-ROLE-NNN`, `R-ARMADA-NNN`, `R-ENVOY-NNN`, `R-SETUP-NNN`, `R-META-NNN`, `R-PEER-NNN`, `R-TODOS-NNN`, and `R-WORKLOG-NNN`.
- [Moved Requirements](moved-requirements.md): the requirements that are not carried, kept word for word for the host skills collection and the migration skill.
- [Carry-Forward Register](carry-forward-register.md): what happens to each existing requirement document.
- [Owner Answers](owner-answers.md): the owner's answers to the questions raised while drafting.

## Identifiers

An id is `R-<AREA>-NNN`, and the number is allocated in order within its area.
Within a document the requirements keep the order they were first written in, so the numbers of one area are not always in sequence.
An id is never renumbered or reused, because specifications and tests cite it.
