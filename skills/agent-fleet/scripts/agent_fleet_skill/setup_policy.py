"""A read-only look at the fleet's monitor policy, for the setup check.

Satisfies R-FLEET-222 and R-FLEET-223 (the policy captains and the acting admiral), R-SETUP-010 (the captains'
`worker_workspace_id`), and R-FLEET-193 (whether the policy declares budget pools). The policy is
`<per-user folder>/fleets/<fleet>/policy.yaml` (docs/specs/agent-fleet.md#fleet-monitor-daemon); the check reads it
and never validates or writes it, since `fleet_monitor_policy.py` owns that.
"""

from __future__ import annotations

from pathlib import Path

from agent_fleet_lib import yaml_subset
from agent_fleet_lib.fileio import read_text

from .setup_context import Context

PLACEHOLDER_CAPTAIN = "captain"
ACTING = ("work_area", "workspace_id", "worker_workspace_id")


def path(ctx: Context) -> Path | None:
    """Return the policy file of the fleet, or None when there is no fleet name."""
    return ctx.folder / "fleets" / ctx.fleet / "policy.yaml" if ctx.fleet else None


def read(ctx: Context) -> tuple[dict | None, str | None]:
    """Return the policy and None, or None and the reason it was not read; an absent policy has no reason."""
    file = path(ctx)
    if file is None or not file.is_file():
        return None, None
    try:
        body = yaml_subset.loads(read_text(file))
    except (yaml_subset.YamlError, OSError, UnicodeDecodeError) as error:
        return None, f"{file} cannot be read: {error}"
    if not isinstance(body, dict):
        return None, f"{file} is not a mapping"
    return body, None


def captains(body: dict) -> list[dict]:
    """Return the captain mappings of the policy; a value that is not a list of mappings is left out."""
    found = body.get("captains")
    return [entry for entry in found if isinstance(entry, dict)] if isinstance(found, list) else []


def acting_admiral(body: dict) -> dict | None:
    """Return the admiral section when it acts as captain: no captains, and all three acting settings."""
    admiral = body.get("admiral")
    if captains(body) or not isinstance(admiral, dict) or not all(admiral.get(key) for key in ACTING):
        return None
    return admiral


def same_folder(area: object, work_root: Path) -> bool:
    """Whether a `work_area` value names the work root."""
    return isinstance(area, str) and Path(area).expanduser().resolve() == work_root.resolve()


def worker_workspaces(body: dict, work_root: Path) -> set[str]:
    """Return the `worker_workspace_id` of each captain, acting admiral included, whose work area is the work root."""
    found = [*captains(body), *([acting_admiral(body)] if acting_admiral(body) else [])]
    return {str(entry["worker_workspace_id"]) for entry in found
            if entry.get("worker_workspace_id") and same_folder(entry.get("work_area"), work_root)}


def declares_pools(body: dict) -> bool:
    """Whether `budget.pools` holds at least one pool (R-FLEET-193)."""
    budget = body.get("budget")
    return isinstance(budget, dict) and bool(budget.get("pools"))
