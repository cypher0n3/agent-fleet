---
name: herdr
description: Control Herdr panes, tabs, workspaces, and other agents. Use this skill when the user mentions Herdr, and only then.
user-invocable: true
disable-model-invocation: false
---

# Herdr

The `herdr` CLI controls Herdr's workspaces, tabs, panes, and recognized coding agents.

Run `test "${HERDR_ENV:-}" = 1` first; if it fails, say you are not inside Herdr and stop.
`herdr --help` and `herdr --skill` give the syntax; the binary is authoritative.
Never run bare `herdr`, which launches the TUI, and never probe a mutating command by omitting arguments.

## Panes and Agents

Control commands print JSON, errors go to stderr as JSON with exit 1 (syntax errors exit 2); `pane read` and `agent read` print plain text.
IDs such as `w1`, `w1:t1`, and `w1:p1` are opaque, never reused, and scoped to one server; look them up again on another host.
Use pane commands for shells and agent commands when Herdr must validate the agent.
Target agents by pane ID or unique name; your own location is in `HERDR_WORKSPACE_ID`, `HERDR_TAB_ID`, and `HERDR_PANE_ID`, or pass `--current`.
`idle` and `done` are ready, `working` is busy, `blocked` is an approval or question dialog, and `unknown` is unclassified, not finished.

Unless the user directs otherwise, open a new tab instead of a sibling pane, and create no workspace, worktree, or other working directory; split wide panes right and narrow or tall ones down.
Start an agent in its own tab: `herdr tab create --workspace <wX> --cwd <path> --label <Name> --no-focus`, then in that tab's pane `herdr agent start <name_lower> --pane <wX:pX> --kind <kind>` at its shell prompt, native arguments after `--`.
A timeout or `agent_prompt_stalled` does not prove a prompt went undelivered; read the agent before sending again.
Read with `--source visible`, `recent`, `recent-unwrapped` (best for logs), or `detection`; for an alternate-screen TUI, ask the agent to write long output to a file.

## Sending to Agents

In an agent fleet, follow the agent-fleet skill's Safe-Send Integration for routing, where content goes, and the last resort.
Send with `herdr_send.py prompt TARGET "MESSAGE" --from NAME@FLEET`; add `--reply` when you expect an answer.
Omit `--from` only when your working folder names exactly one configured agent.
It never types over unsubmitted text: it saves the message, checks until the input box is empty, then sends, and delivers older saved messages to that target first.
Every command prints one YAML document; act on its `outcome`, `reason`, and `retryable`, and on the exit code (`help exit-codes` prints the table).
`herdr_send.py check TARGET` tests readiness without sending; `run PANE "COMMAND"` sends to a shell pane; `pending list` and `pending drop` show and remove saved messages.
Never clear or submit someone's typed text, and never answer another agent's blocked dialog without the user's approval.
Silence is not receipt; confirm delivery when it matters.
Callers outside herdr, such as services, add `--external-caller`.
Read [Safe Sends](references/safe-send.md) before a retry, a `--tui` override, a slash command with `--no-header`, or acting on `queued`, and [Command Examples](references/command-examples.md) for usage.

Herdr has no `xorc` kind, so `herdr agent prompt` and `herdr agent start` refuse Xorc; send with `herdr_send.py prompt TARGET "MESSAGE" --tui xorc`.
A script that follows lifecycle events through herdr's socket uses `scripts/herdr_lib/events.py`; read [Event Stream](references/event-stream.md) first.

## Safety

Use `--no-focus` for background work unless asked.
Do not close workspaces, tabs, panes, or sessions you did not create, and never add `--group` to `herdr workspace close`.
Use `--trust-repository` only after the user verifies the repository.
Never run `herdr server stop` unless the user means to stop every pane, never kill the main process, and use a named `--session` for tests.
Check `herdr status` before relying on newer features; a missing method is not permission to stop or upgrade the server.
