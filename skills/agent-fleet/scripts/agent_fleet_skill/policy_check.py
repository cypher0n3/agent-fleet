"""`fleet_monitor_policy.py check`: compare each policy captain's name with the agents map of its work area.

Satisfies R-FLEET-222, R-FLEET-223 and docs/specs/fleet-setup-check.md#policy-captains. A name with an entry passes
(case ignored). A name with no entry in a map that has entries is a problem, with the `set` command that fixes it, and
it says when the name is a seeded placeholder (`captain`, `captain2`, ...). With no agents map, a placeholder name is a
warning and any other name passes; a configuration that cannot be read is a warning. An acting admiral, which has all of
`work_area`, `workspace_id`, and `worker_workspace_id`, is compared as `admiral.name`. With no captain and no acting
admiral, the note `no_captains` says there is no captain to wake. The comparison is not part of the validation
that `set` shares, so a policy can be written before the map exists.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from pathlib import Path

from agent_fleet_lib import fleet_config, records
from agent_fleet_lib.errors import FleetError, remedy
from agent_fleet_lib.fleet_config import FleetConfig

PLACEHOLDER = re.compile(r"^captain\d*$")
ACTING = ("work_area", "workspace_id", "worker_workspace_id")


def _agents(config: FleetConfig, work_area: object, environ: Mapping[str, str]) -> dict | None:
    """Return the agents map of the work area, or None when its configuration cannot be read."""
    if not work_area or Path(str(work_area)).resolve() == config.work_root.resolve():
        return config.agents
    own = {key: value for key, value in environ.items() if key != "AGENT_WORK_ROOT"}
    try:
        return fleet_config.load(None, own, Path(str(work_area)), config.fleet).agents
    except (FleetError, OSError):
        return None


def _one(config: FleetConfig, environ: Mapping[str, str], key: str, holder: dict) -> tuple[dict | None, dict | None]:
    """Return the problem and the warning of one seat name; each is None when it has none."""
    name = str(holder.get("name") or "captain")
    agents = _agents(config, holder.get("work_area"), environ)
    placeholder = bool(PLACEHOLDER.match(name))
    if agents is None:
        return None, {"code": "config_unreadable", "subject": key,
                      "message": f"the configuration of the work area of {key} cannot be read"}
    if any(item.lower() == name.lower() for item in agents):
        return None, None
    if not agents:
        return None, ({"code": "placeholder_name", "subject": key, "message": f"{name} is a seeded placeholder"}
                      if placeholder else None)
    fix = ["fleet_monitor_policy.py", "--fleet", str(config.fleet), "set", key, "<seat>"]
    return {"code": "name_unmapped", "subject": key, "work_area": str(holder.get("work_area") or ""),
            "message": f"{name} has no entry in the agents map" + (" (a seeded placeholder name)" * placeholder),
            "remedies": [remedy("set the name of an agent that has an entry", fix)]}, None


def check(config: FleetConfig, environ: Mapping[str, str], policy: dict) -> dict:
    """Return the check's document: `problems`, `warnings`, and `notes`; a problem makes the caller exit 1."""
    captains = [item for item in policy.get("captains") or [] if isinstance(item, dict)]
    admiral = policy.get("admiral") if isinstance(policy.get("admiral"), dict) else {}
    seats = [(f"captains.{number}.name", item) for number, item in enumerate(captains)]
    acting = all(admiral.get(item) for item in ACTING)
    if acting and not captains:
        seats.append(("admiral.name", admiral))
    found = [_one(config, environ, key, holder) for key, holder in seats]
    document: dict = {"problems": [problem for problem, _ in found if problem],
                      "warnings": [warning for _, warning in found if warning]}
    if not seats:
        document["notes"] = [records.note("no_captains")]
    return document
