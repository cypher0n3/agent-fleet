"""The `herdr` and `agent-clis` areas of the setup check.

Satisfies R-SETUP-002 (herdr and the agent command line tools), R-SETUP-010 (seats scoped to the fleet's
workspaces), and docs/specs/fleet-config.md#detected-agents (Q-REG: a detected agent with no entry is never written to
the agents map; it is recorded as a row of `temp-agents.yaml` and listed as an informational ephemeral finding with the
step `entry add NAME --role ROLE --purpose TEXT --tui TUI`; a seat whose name matches the ephemeral pattern is recorded
nowhere; a dry run reports `would_create` and writes nothing).
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping

from agent_fleet_lib import identity, time_forms
from agent_fleet_lib.errors import FleetError
from agent_fleet_lib.records import note

from . import setup_policy, temp_agents, tuis
from .setup_context import Context
from .setup_probe import HERDR_LIMIT, QUERY_LIMIT
from .setup_report import item, step

UNSET = "(no workspace)"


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


def workspace_of(row: Mapping) -> str:
    """Return the workspace id of a seat row, from its field or the front of its pane id."""
    return str(row.get("workspace_id") or str(row.get("pane_id") or "").split(":", 1)[0] or UNSET)


def is_ephemeral(row: Mapping) -> bool:
    """Whether the seat's name is its herdr kind, a hyphen, and a unit token (case-insensitive full match)."""
    kind = str(row.get("agent") or "")
    pattern = re.escape(kind) + r"-[a-z0-9][a-z0-9_-]*"
    return bool(kind) and re.fullmatch(pattern, str(row.get("name")), re.IGNORECASE) is not None


def _resolved(ctx: Context, labels: list[dict]) -> set[str]:
    """Return the workspaces registration resolves: the fleet's label, else only without a fleet the caller's own."""
    if ctx.config.path is None:
        return set()
    if ctx.fleet:
        return {str(row.get("workspace_id") or row.get("id")) for row in labels
                if str(row.get("label") or row.get("name") or "").lower() == ctx.fleet.lower()}
    own = ctx.environ.get("HERDR_WORKSPACE_ID", "").strip()
    return {own} if own else set()


def _problem_of(name: str, kind: str) -> str | None:
    """Return why this detected agent cannot be recorded, or None."""
    try:
        identity.check_agent_name(name.lower())
    except FleetError as error:
        return error.message
    return None if kind else "the seat has no herdr kind"


def _record(ctx: Context, rows: list[dict], seats: list[dict]) -> None:
    """Record the seats as temporary agents of the fleet and prune the rows whose seat is gone, under the file's lock."""
    file = temp_agents.path(ctx.environ)
    if not seats and not file.is_file():
        return
    if ctx.dry_run:
        ctx.notes.extend({**note("would_create", file=str(file)), "agent": str(row["name"])} for row in seats)
        return
    live = {(str(row.get("name") or "").lower(), str(row.get("pane_id"))) for row in rows}
    at = time_forms.format_instant(ctx.host.clock())

    def change(found: list[dict]) -> None:
        found[:] = [item for item in found if (item["agent"].lower(), item["pane"]) in live]
        for row in seats:
            agent, pane = str(row["name"]), str(row.get("pane_id"))
            if not any((item["agent"].lower(), item["pane"]) == (agent.lower(), pane) for item in found):
                found.append({"fleet": ctx.fleet, "agent": agent, "pane": pane, "started_at": at})

    temp_agents.update(file, change)
    ctx.notes.extend({**note("created", file=str(file)), "agent": str(row["name"])} for row in seats)


def register(ctx: Context, rows: list[dict], scope: set[str]) -> list[dict]:
    """Record the detected agents of `scope` that have no entry as temporary agents (Q-REG); return the items for the
    ones that cannot be recorded. Nothing is written to the configuration."""
    seats = [row for row in rows if row.get("name") and workspace_of(row) in scope and not is_ephemeral(row)
             and ctx.config.entry_key(str(row["name"])) is None]
    names = [str(row["name"]).lower() for row in seats]
    found: list[dict] = []
    keep: list[dict] = []
    for row in seats:
        name, kind = str(row["name"]), str(row.get("agent") or "")
        problem = "detected names differ only in case" if names.count(name.lower()) > 1 else _problem_of(name, kind)
        if problem:
            found.append(item("herdr", f"register.{name}", "wrong", f"{name} was not recorded: {problem}"))
        else:
            keep.append(row)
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
    scope = _resolved(ctx, labels)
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
