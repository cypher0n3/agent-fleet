---
name: task-management
description: Manage structured task lists with human and agent assignees, priorities, and dependencies. Use this skill when planning or tracking standalone project tasks, not when updating an execution plan.
---

# Task Management

Track project tasks in a structured YAML file with `scripts/todos.py`.
For Cursor, Claude, or Xorc execution plans, use `update-todos`; to create one, use `detailed-execution-planner`.

- Change the task list only with `todos.py`; never edit the file by hand or with another tool.
- Point it at the file with `--file PATH` or `$TODOS_FILE`; in a fleet the file is the fleet's board, otherwise keep it in `.agents/todos.yaml` or `.claude/todos.yaml`.
- Run `todos.py --help`, and `COMMAND --help` for each command's switches.
- Every command prints one YAML document: a `result`, `items`, or `error` record, and `notes` for each repair of your input.
  A refusal says whether a corrected call can succeed, and names the remedy.
- Statuses are `pending`, `in_progress`, `blocked`, `in_review`, `done`, `cancelled`, `superseded`, and `duplicate`.
  `blocked`, `cancelled`, `superseded`, and `duplicate` need `--blocked-reason`, `--reason`, `--superseded-by`, or `--duplicate-of`.
  A finished task goes back to `pending` only with `update --status pending --reopen`.
- In a fleet, claim a task with `start --as NAME@FLEET` before you work, and only when your captain, the admiral, or the user directs you to.
  A captain releases a dead peer's claim by setting the task to `pending`.
- Mark pool tasks with the tag `pool`; `list unassigned --tag pool` shows the unstarted ones.
  Name the repositories a task touches with `--repos`, and mark a multi-repo task that must land under one gate with `--lands-together`.
- Link a task to issues, epics, chapters, and other units with `--ref KIND:ID`; query them with `list --ref` and `refs`.
- Use `--at` only to record past work, oldest change first.

See `assets/todos-example.yaml` for a file, and `assets/todos-schema.yaml` for its schema.
