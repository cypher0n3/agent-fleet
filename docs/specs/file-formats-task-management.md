# Task File

## Overview

This document specifies the on-disk format of the task file kept by the `task-management` skill.
It applies the rules of [File Formats](file-formats.md) and meets the [On-Disk Format Requirements](../requirements/on-disk-format-requirements.md).
The status machine is in [Task Management State Machines](state-machines-task-management.md).
The schema file `skills/task-management/assets/todos-schema.yaml` stays the one definition of field types, and it changes as this document says.
The user's settings file, kind `agent-fleet-todo-settings`, has its own schema file `skills/task-management/assets/todos-settings-schema.yaml`, listed in the schema index of [Schemas](file-formats.md#schemas) like every other kind.

## File Layout

Traces To: R-FMT-025, R-FMT-024, R-FMT-022, R-FMT-007

A task file is one YAML mapping, kind `agent-fleet-todo`, with these keys in order.

- `schema` and `kind`.
- `meta`: `title` (optional), `created`, and `updated`.
- `config`: the refs settings, unchanged.
- `todos`: the list of tasks, each possibly holding `subtasks`.

An example, shortened:

```yaml
schema: 1
kind: agent-fleet-todo
meta:
  title: Project Task Tracking
  created: 2026-12-27T09:00:00-05:00
  updated: 2026-12-27T15:04:05-05:00
todos:
  - id: write-tests
    title: Write unit tests
    status: in_progress
    priority: high
    assignee:
      name: builder1
      fleet: demo
      type: coder
    claim:
      by:
        name: builder1
        fleet: demo
        type: coder
      at: 2026-12-27T15:00:00-05:00
    status_history:
      - status: pending
        at: 2026-12-27T09:00:00-05:00
        actor:
          name: captain
          fleet: demo
          type: captain
      - status: in_progress
        at: 2026-12-27T15:00:00-05:00
        actor:
          name: builder1
          fleet: demo
          type: coder
    created: 2026-12-27T09:00:00-05:00
```

## Task Fields

Traces To: R-STATE-009, R-STATE-010, R-STATE-042, R-STATE-053, R-STATE-056, R-FMT-007, R-FMT-022

A task keeps the carried fields `id`, `title`, `description`, `priority`, `depends_on`, `files`, `acceptance_criteria`, `tags`, `repos`, `lands_together`, `refs`, `due`, `created`, `historical`, `recorded_at`, and `subtasks`, and changes these.
A task also may hold `gate_evidence`, an optional list of the mappings that `fleet_meta.py evidence` appends, each a gate entry of `child`, `commit`, `command`, `exit_status`, and `at` or a request entry of `child`, `commit`, `request`, `passed`, and `at`, as [Gate Evidence](meta-repos.md#gate-evidence) defines.

- `status`: required, one of the eight task states; a task that lacks it is repaired to `pending` with a note, as [Deterministic Repair Policy](cli-tolerance.md#deterministic-repair-policy) states, and the stored file never lacks it.
- `status_history`: required, a list, oldest first, of `status`, `at`, `actor` (an identity record), and optionally `reopen: true`, `historical: true`, and `recorded_at`.
  Every status change adds one entry, and no command edits or removes one.
- `completed`: removed, since the history records when the task was done.
- `blocked_reason`: required when `status` is `blocked`, and refused otherwise.
- `reason`: required when `status` is `cancelled`, and refused otherwise.
- `superseded_by`: the id of an existing task, required when `status` is `superseded`, and refused otherwise.
- `duplicate_of`: the id of an existing task, required when `status` is `duplicate`, and refused otherwise.
- `claim`: see [Claim](#claim).
- `assignee`: see [Assignee](#assignee).

The rules about which field goes with which status are checked in the one validator named in [Field Rules in One Check](state-machines-task-management.md#field-rules-in-one-check).
A date and time field is in the stored time form, and `due` is a date.

## Assignee

Traces To: R-FMT-028, R-FMT-033, R-FMT-034, R-FMT-018, R-FMT-029

The assignee is one identity record (P-06) in place of a scalar name or a kind-specific mapping.

- `name`: the agent's name, the lane's name, or the person's name.
- `fleet`: the fleet name, required for every identity, a person included, because R-FMT-032 writes the operator and every person as `name@<fleet>`, such as `operator@demo`.
- `type`: a built-in type (`captain`, `admiral`, `watcher`, `human`, or `lane`) or an agent type from the closed list of [Addresses and Identities](file-formats.md#addresses-and-identities).
  It never holds an agent's name or its `tui`.
- `tui`: the TUI, when known, from the same names as herdr's `--tui`.
- `requires_human_review`: optional, a boolean, valid for an agent only.

The command line still accepts a bare name and resolves it to the record before it writes.
A lane and an agent cannot share a name, as the fleet configuration already checks.

## Claim

Traces To: R-STATE-041, R-FMT-029

A claim is a record of `by`, the claimant's identity record, and `at`, the time it was taken (P-16).
It replaces `claimed_by`.
It is present only while the status is `in_progress`.
