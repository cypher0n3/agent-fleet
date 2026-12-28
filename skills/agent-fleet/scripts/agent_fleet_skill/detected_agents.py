"""The registration of detected agents: which live seats are temporary agents, and the rows that record them.

Satisfies docs/specs/fleet-config.md#detected-agents (Q-REG): the list-reading entry points are the daemon on each
tick, the setup check, and `agent check`, and each records through this module. A seat in the fleet's workspaces with a
name, no entry in the agents map, and a name that does not match the ephemeral pattern is recorded as a row of
`temp-agents.yaml` (the fleet, the herdr spelling, the pane, and the start time) under the file's lock, and the rows of
seats that are gone are pruned. A name that cannot be recorded (an unsafe name, a seat with no kind, or names that
differ only in case) is refused with its reason. Nothing is written to the configuration, and a row already there is
left as it is.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from datetime import datetime

from agent_fleet_lib import identity, time_forms
from agent_fleet_lib.errors import FleetError
from agent_fleet_lib.fleet_config import FleetConfig

from . import temp_agents

UNSET = "(no workspace)"


def workspace_of(row: Mapping) -> str:
    """Return the workspace id of a seat row, from its field or the front of its pane id."""
    return str(row.get("workspace_id") or str(row.get("pane_id") or "").split(":", 1)[0] or UNSET)


def is_ephemeral(row: Mapping) -> bool:
    """Whether the seat's name is its herdr kind, a hyphen, and a unit token (case-insensitive full match)."""
    kind = str(row.get("agent") or "")
    pattern = re.escape(kind) + r"-[a-z0-9][a-z0-9_-]*"
    return bool(kind) and re.fullmatch(pattern, str(row.get("name")), re.IGNORECASE) is not None


def _problem_of(name: str, kind: str) -> str | None:
    """Return why this detected agent cannot be recorded, or None."""
    try:
        identity.check_agent_name(name.lower())
    except FleetError as error:
        return error.message
    return None if kind else "the seat has no herdr kind"


def scope_of(config: FleetConfig, environ: Mapping[str, str], labels: list[dict]) -> set[str]:
    """Return the workspaces that registration resolves: the fleet's own by label, case-insensitively.

    Only when no fleet is selected does the caller's `HERDR_WORKSPACE_ID` give the scope, and with no configuration
    file nothing is resolved.
    """
    if config.path is None:
        return set()
    if config.fleet:
        return {str(row.get("workspace_id") or row.get("id")) for row in labels
                if str(row.get("label") or row.get("name") or "").lower() == config.fleet.lower()}
    own = environ.get("HERDR_WORKSPACE_ID", "").strip()
    return {own} if own else set()


def candidates(config: FleetConfig, rows: list[dict], scope: set[str]) -> tuple[list[dict], dict[str, str]]:
    """Return the seats of `scope` to record, and the reason for each detected name that cannot be recorded."""
    seats = [row for row in rows if row.get("name") and workspace_of(row) in scope and not is_ephemeral(row)
             and config.entry_key(str(row["name"])) is None]
    names = [str(row["name"]).lower() for row in seats]
    keep: list[dict] = []
    refused: dict[str, str] = {}
    for row in seats:
        name = str(row["name"])
        problem = "detected names differ only in case" if names.count(name.lower()) > 1 else _problem_of(
            name, str(row.get("agent") or ""))
        if problem:
            refused[name] = problem
        else:
            keep.append(row)
    return keep, refused


def record(environ: Mapping[str, str], fleet: str, rows: list[dict], seats: list[dict],
           now: datetime) -> tuple[list[str], list[str]]:
    """Record the seats as temporary agents of `fleet` and prune the rows of gone seats, under the file's lock.

    `rows` are all the herdr rows read, which say what is still live. Return the names newly recorded and the names
    that already had their row.
    """
    file = temp_agents.path(environ)
    if not seats and not file.is_file():
        return [], []
    live = {(str(row.get("name") or "").lower(), str(row.get("pane_id"))) for row in rows}
    at = time_forms.format_instant(now)
    created: list[str] = []
    unchanged: list[str] = []

    def change(found: list[dict]) -> None:
        found[:] = [item for item in found if (item["agent"].lower(), item["pane"]) in live]
        for row in seats:
            agent, pane = str(row["name"]), str(row.get("pane_id"))
            if any((item["agent"].lower(), item["pane"]) == (agent.lower(), pane) for item in found):
                unchanged.append(agent)
            else:
                found.append({"fleet": fleet, "agent": agent, "pane": pane, "started_at": at})
                created.append(agent)

    temp_agents.update(file, change)
    return created, unchanged
