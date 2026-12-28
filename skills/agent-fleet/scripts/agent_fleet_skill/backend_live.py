"""The live seats of herdr as capacity counts them, read through the herdr skill's runner.

Satisfies docs/specs/backend-capacity.md#counting-use (one `working` agent is one thread; a listing that cannot be read
is `unknown`, never an empty fleet). The herdr skill is found with `require_skill`; a skill that is not installed, or
a herdr that cannot be run, gives None, and the callers report `unknown` or refuse a start that needs the listing.
"""

from __future__ import annotations

from collections.abc import Mapping

from agent_fleet_lib.errors import FleetError

from .backend_seats import Seat
from .herdr_ports import Kit, load_kit


def seats(environ: Mapping[str, str], kit: Kit | None = None) -> list[Seat] | None:
    """Return every named agent herdr lists, or None when herdr cannot be read."""
    try:
        kit = kit or load_kit()[0]
        rows = kit.runner.list_agents(kit.runner.HerdrRunner(environ))
    except FleetError:
        return None
    return [Seat(str(row["name"]), str(row.get("pane_id", "")), str(row.get("agent_status", "unknown")),
                 row.get("agent"), row.get("workspace_id")) for row in rows if row.get("name")]
