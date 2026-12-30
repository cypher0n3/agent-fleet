# Example Fleet in a Meta Repository

## Overview

This is a representative fleet for a meta repository: one captain, two peers in one lane, one reviewer, and one envoy.
Setup copies it and adjusts it with the user.
Names, repositories, and commands are placeholders.
The role homes are [Captain](fleet-example/captain-agents.md), [Builder](fleet-example/builder-agents.md), [Reviewer](fleet-example/reviewer-agents.md), and [Envoy](fleet-example/envoy-agents.md), and the root file is [`meta-repo-agents.md`](meta-repo-agents.md), which says who may commit to the meta repository.
The rules come from [Meta Repositories](../fleet-layout-rules.md#meta-repositories), [Agent Folders and Lanes](../fleet-layout-rules.md#agent-folders-and-lanes), and [Envoy](../../../docs/specs/fleet-roles.md#envoy).

## Configuration

The fleet configuration, kept in the per-user configuration directory or tracked under `agents/` at the meta root as [Tracked Fleet Folder](../../../docs/specs/meta-repos.md#tracked-fleet-folder) describes:

```yaml
fleet: example
meta:
  path: repos/example-meta
  worktree_layout: child-worktrees-in-meta
  gates:
    app: just ci
    lib: just ci
agents:
  Captain:
    role: captain
    purpose: Plans the work, dispatches it, lands children, and makes pin commits.
    harness: claude
  Builder:
    role: builder
    lane: builders
    purpose: Implements one scoped change at a time in a child, with tests.
    captain: Captain
    harness: codex
  Builder2:
    role: builder
    lane: builders
    purpose: Implements one scoped change at a time in a child, with tests.
    captain: Captain
    harness: codex
  Reviewer:
    role: reviewer
    purpose: Reviews landed and pending changes and reports findings; never edits code.
    captain: Captain
    harness: claude
  Envoy:
    role: envoy
    purpose: Works with the owner, posts todos and decision cards, and grills the owner on open issues.
    harness: claude
```

Builder and Builder2 are free agent names in the `builders` lane; each has its own home and inbox, with shared instructions at `agents/+builders/AGENTS.md`.
The envoy has no `captain` (the captain it reports to), because no captain dispatches to it.
The fleet is `example`, set by the `fleet` key, so the agents are `Captain@example`, `Builder@example`, and so on; inside the fleet a bare name works, and the fleet name otherwise defaults to the lowercased herdr workspace name.
Every agent has a `role`, and the names are the user's choice at setup, with `captain` and `Envoy` as the defaults.

## Folder Layout

```text
example/                          work root
  agents/
    fleet-config.yaml
    AGENTS.md                    optional shared instructions
    _data/
      decisions.yaml
      todos.yaml
      worklog/
    captain/
      AGENTS.md
      _inbox/read/
    +builders/
      AGENTS.md                  shared Builder instructions
      builder/
        _inbox/read/
      builder2/
        AGENTS.md                optional peer instructions
        _inbox/read/
    reviewer/
      AGENTS.md
      _inbox/read/
    envoy/
      AGENTS.md
      _inbox/read/
  repos/
    example-meta/                 the captain's meta checkout, on main
      AGENTS.md
      meta.md
      justfile
      .gitmodules
      app/                        child submodule
      lib/                        child submodule
      app_worktrees/              ignored; child worktrees named agent-unit
      lib_worktrees/              ignored
      local/                      untracked host-specific files
```
