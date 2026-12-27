"""Finding the agent a message is for: a pane id, a name, or `name@fleet`, from the live herdr listing.

Satisfies R-FLEET-005 (liveness is read from `herdr agent list` each time), R-PEER-012 (names match without regard
to case), R-ROLE-019 (across fleets the target is `name@fleet`), R-STATE-018 (the reasons `target_missing`,
`no_agents_found`, `own_pane`, `wrong_kind`, `ambiguous_target`, and `target_error`).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from .context import Context
from .outcomes import refuse
from .runner import list_agents, list_workspaces

PANE_ID = re.compile(r"^w[0-9A-Za-z]+:p[0-9A-Za-z]+$")


@dataclass(frozen=True)
class Found:
    """A resolved target: its pane id, its herdr name, and its herdr agent kind."""

    pane: str
    name: str
    kind: str


def _in_home(ctx: Context, name: str, seat: dict) -> bool:
    """Return whether the seat runs in the configured home of the agent `name`."""
    config = ctx.config()
    if config is None or config.entry_key(name) is None or not seat.get("cwd"):
        return False
    home = config.resolve_path(config.agents_file, name).parent.resolve()
    return Path(seat["cwd"]).resolve().is_relative_to(home)


def _workspace_of(agent: dict) -> str:
    return str(agent.get("workspace_id") or str(agent.get("pane_id", "")).split(":", 1)[0])


def _qualify(ctx: Context, name: str, label: str, agents: list[dict]) -> list[dict]:
    """Return the agents a `name@fleet` target can mean: the configured fleet's agent in its home, else the agents of
    the workspaces that carry the fleet's name as their label."""
    config = ctx.config()
    if config is not None and (config.fleet or "").casefold() == label.casefold():
        homed = [row for row in agents if str(row.get("name", "")).casefold() == name.casefold()
                 and _in_home(ctx, name, row)]
        if homed:
            return homed
    spaces = {str(row.get("workspace_id") or row.get("id")) for row in list_workspaces(ctx.runner)
              if str(row.get("label") or row.get("name") or "").casefold() == label.casefold()}
    return [row for row in agents if _workspace_of(row) in spaces]


def resolve(ctx: Context, requested: str, expect_kind: str | None, external: bool = False) -> Found:
    """Return the one agent `requested` names, or raise the refusal that says why there is none."""
    agents = list_agents(ctx.runner)
    bare = requested
    if "@" in requested:
        parts = requested.split("@")
        if len(parts) != 2 or not all(parts):
            raise refuse("target_error", f"{requested!r} is not TARGET or TARGET@FLEET")
        bare = parts[0]
        agents = _qualify(ctx, bare, parts[1], agents)
    if not agents:
        raise refuse("target_missing" if "@" in requested else "no_agents_found", f"no agent matches {requested!r}",
                     subject=requested)
    found = [row for row in agents if row.get("pane_id") and (row["pane_id"] == bare or str(
        row.get("name") or "").casefold() == bare.casefold())]
    if not found:
        raise refuse("target_missing", f"no agent has the name or pane id {requested!r}", subject=requested)
    if len(found) > 1:
        raise refuse("ambiguous_target", f"{requested!r} matches {len(found)} agents; use a pane id",
                     subject=requested, candidates=sorted(str(row["pane_id"]) for row in found))
    row = found[0]
    # herdr reports the TUI in `agent`; `agent_session.kind` is the type of the session id.
    kind = str(row.get("agent") or (row.get("agent_session") or {}).get("agent") or "")
    if not external and row["pane_id"] == ctx.own_pane:
        raise refuse("own_pane", "an agent cannot send to its own pane", subject=requested)
    if expect_kind and kind != expect_kind:
        raise refuse("wrong_kind", f"expected kind {expect_kind!r} but the target is {kind!r}", subject=requested)
    return Found(str(row["pane_id"]), str(row.get("name") or ""), kind)
