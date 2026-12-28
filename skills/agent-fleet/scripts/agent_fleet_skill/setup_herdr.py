"""The `herdr` and `agent-clis` areas of the setup check.

Satisfies R-SETUP-002 (herdr and the agent command line tools), R-SETUP-010 (seats scoped to the fleet's
workspaces), and docs/specs/fleet-config.md#detected-agents (Q-REG: a detected agent with no entry is never written to
the agents map; it is recorded as a row of `temp-agents.yaml` and listed as an informational ephemeral finding with the
step `entry add NAME --role ROLE --purpose TEXT --tui TUI`; a seat whose name matches the ephemeral pattern is recorded
nowhere; a dry run reports `would_create` and writes nothing).
"""

from __future__ import annotations

import json

from agent_fleet_lib.records import note

from . import detected_agents, setup_policy, temp_agents, tuis
from .detected_agents import is_ephemeral, workspace_of
from .setup_context import Context
from .setup_probe import HERDR_LIMIT, QUERY_LIMIT
from .setup_report import item, step


def _json(ctx: Context, argv: list[str], limit: float) -> tuple[dict | None, str]:
    """Run a herdr command and return its `result` mapping, or None and the reason."""
    done = ctx.host.runner(argv, limit, ctx.environ)
    if not done.ok:
        return None, done.output.strip() or "the command failed"
    try:
        result = json.loads(done.output).get("result")
    except (ValueError, AttributeError):
        return None, "herdr printed text that is not a JSON object"
    return (result, "") if isinstance(result, dict) else (None, "herdr printed no result mapping")


def _record(ctx: Context, rows: list[dict], seats: list[dict]) -> None:
    """Record the seats as temporary agents of the fleet and prune the rows of gone seats, under the file's lock."""
    file = temp_agents.path(ctx.environ)
    if not seats and not file.is_file():
        return
    if ctx.dry_run:
        ctx.notes.extend({**note("would_create", file=str(file)), "agent": str(row["name"])} for row in seats)
        return
    created, unchanged = detected_agents.record(ctx.config, ctx.environ, rows, seats, ctx.host.clock())
    ctx.notes.extend({**note("created", file=str(file)), "agent": name} for name in created)
    ctx.notes.extend({**note("returned_existing", file=str(file)), "agent": name} for name in unchanged)


def register(ctx: Context, rows: list[dict], scope: set[str]) -> list[dict]:
    """Record the detected agents of `scope` that have no entry as temporary agents (Q-REG); return the items for the
    ones that cannot be recorded. Nothing is written to the configuration."""
    keep, refused = detected_agents.candidates(ctx.config, rows, scope)
    found = [item("herdr", f"register.{name}", "wrong", f"{name} was not recorded: {problem}")
             for name, problem in refused.items()]
    if ctx.fleet:
        _record(ctx, rows, keep)
    return found


def _permanent(name: str) -> dict:
    """Return the step that makes a detected agent permanent."""
    return step(f"{name} has no entry, so it is a temporary agent; an entry makes it permanent.",
                f"Make {name} permanent?", ["No, leave it temporary", "Yes, add the entry"], 0,
                command=f"entry add {name} --role ROLE --purpose TEXT --tui TUI")


def _seat_items(ctx: Context, rows: list[dict], scope: set[str]) -> list[dict]:
    known = {key.lower() for key in ctx.config.agents}
    seats = sorted((row for row in rows if row.get("name") and str(row["name"]).lower() not in known),
                   key=lambda row: (workspace_of(row), str(row["name"])))
    mine = [row for row in seats if not scope or workspace_of(row) in scope]
    owner = f"fleet {ctx.fleet}" if scope and ctx.fleet else "fleet unresolved"
    found = []
    for row in mine:
        where = f"(pane {row.get('pane_id')}, workspace {workspace_of(row)}, {owner})"
        if is_ephemeral(row):
            found.append(item("herdr", f"seat.{row['name']}", "info", f"ephemeral seat {row['name']} {where}"))
        else:
            found.append(item("herdr", f"seat.{row['name']}", "info",
                              f"ephemeral agent {row['name']} {where}, recorded as a temporary agent",
                              step=_permanent(str(row["name"]))))
    others = sorted({workspace_of(row) for row in seats} - scope) if scope else []
    if scope and others:
        count = sum(workspace_of(row) in others for row in seats)
        found.append(item("herdr", "other-workspaces", "info",
                          f"{count} seats in other workspaces ({', '.join(others)}) are not this fleet's"))
    if not scope and seats:
        found.append(_which_workspace(seats))
    return found


def _which_workspace(seats: list[dict]) -> dict:
    spaces: dict[str, list[str]] = {}
    for row in seats:
        spaces.setdefault(workspace_of(row), []).append(str(row["name"]))
    options = [f"{space}: {', '.join(names)}" for space, names in spaces.items()] + ["None of them"]
    return item("herdr", "fleet-workspace", "missing", "no workspace is resolved as this fleet's",
                step("Without the fleet's workspace the check cannot tell which seats belong to the fleet.",
                     "Which workspace is this fleet's?", options, None))


def check(ctx: Context) -> list[dict]:
    """Return the items of the `herdr` area; register detected agents first."""
    path = ctx.host.finder("herdr", ctx.environ)
    if path is None:
        return [item("herdr", "installed", "missing", "the herdr command is not on the path",
                     step("The fleet runs its agents in herdr panes.", "Do you want to install herdr now?",
                          ["Yes, install herdr", "No, not now"]))]
    found = [item("herdr", "installed", "present", path)]
    result, reason = _json(ctx, ["herdr", "agent", "list"], HERDR_LIMIT)
    if result is None:
        return [*found, item("herdr", "agent-list", "wrong", f"herdr agent list failed: {reason}")]
    rows = [row for row in result.get("agents", []) if isinstance(row, dict)]
    found.append(item("herdr", "agent-list", "present", f"{len(rows)} seats listed"))
    spaces, _reason = _json(ctx, ["herdr", "workspace", "list"], QUERY_LIMIT)
    labels = [row for row in (spaces or {}).get("workspaces", []) if isinstance(row, dict)]
    scope = detected_agents.scope_of(ctx.config, ctx.environ, labels)
    problems = register(ctx, rows, scope)
    found += problems
    body, _unread = setup_policy.read(ctx)
    scope |= setup_policy.worker_workspaces(body, ctx.config.work_root) if body else set()
    return found + _seat_items(ctx, rows, scope)


def clis(ctx: Context) -> list[dict]:
    """Return the items of the `agent-clis` area: the command each agent's TUI starts must be on the path."""
    known = tuis.merged(ctx.config)
    found = []
    for key, entry in ctx.config.agents.items():
        definition = known.get(entry["tui"]) or {}
        command = definition.get("command") or entry["tui"]
        where = ctx.host.finder(command, ctx.environ)
        found.append(item("agent-clis", key, "present", f"{command}: {where}") if where else item(
            "agent-clis", key, "missing", f"the command {command} of {key} is not on the path",
            step(f"{key} runs {entry['tui']}, which starts with {command}.", f"Do you want to install {command}?",
                 [f"Yes, install {command}", "No, not now"])))
    return found
