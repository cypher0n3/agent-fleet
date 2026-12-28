"""Telling the leads of a host that the skills checkout changed, or that its sync failed.

Satisfies the notice rules of docs/specs/moved-specifications.md#skills-sync: one agent mail message from
`skills-sync` to the admiral and to every captain of each fleet with a crew configured on the host, each lead once;
a captain's message goes through its own work area's fleet configuration and the admiral's through the first
captain's; a fleet whose policy cannot be read, or a lead that cannot be reached, is a `Warning:` line and the rest
are still notified; no lead to notify is a `Note:` line.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from agent_fleet_lib import fleet_config, time_forms
from agent_fleet_lib.errors import FleetError

from . import mail
from .search_items import document
from .search_places import POLICY_KIND, policy_fleets, policy_folder

SENDER = "skills-sync"
Say = Callable[[str], None]


@dataclass(frozen=True)
class Lead:
    """One agent to tell: its name, the fleet and work area that place it, and whether it is the admiral."""

    name: str
    fleet: str
    area: Path
    admiral: bool = False

    @property
    def address(self) -> str:
        """The `name@fleet` address of the lead."""
        return f"{self.name.lower()}@{self.fleet}"


def _named(entry: object) -> str | None:
    name = entry.get("name") if isinstance(entry, dict) else None
    return name if isinstance(name, str) else None


def _areas(policy: dict) -> list[tuple[str, Path]]:
    """Return each captain's name and work area, in the policy's order."""
    captains = policy.get("captains")
    return [(name, Path(entry["work_area"])) for entry in (captains if isinstance(captains, list) else [])
            if (name := _named(entry)) and isinstance(entry.get("work_area"), str)]


def _admiral(fleet: str, policy: dict, areas: list[tuple[str, Path]]) -> Lead | None:
    """Return the admiral of a policy, placed by the first captain's work area, else by its own."""
    entry = policy.get("admiral")
    name = _named(entry)
    if name is None:
        return None
    own = entry.get("work_area")
    area = areas[0][1] if areas else Path(own) if isinstance(own, str) else None
    return Lead(name, fleet, area, True) if area else None


def leads(environ: Mapping[str, str], warn: Say) -> list[Lead]:
    """Return the admirals and captains of every fleet with a policy on this host, each address once."""
    found: dict[str, Lead] = {}
    for fleet in policy_fleets(environ):
        problems: list[dict] = []
        policy = document(policy_folder(environ) / fleet / "policy.yaml", POLICY_KIND, problems) or {}
        for problem in problems:
            warn(f"Warning: the policy of {fleet} cannot be read: {problem['message']}")
        areas = _areas(policy)
        crew = [Lead(name, fleet, area) for name, area in areas]
        admiral = _admiral(fleet, policy, areas)
        for lead in [*([admiral] if admiral else []), *crew]:
            found.setdefault(lead.address, lead)
    return list(found.values())


def _deliver(lead: Lead, environ: Mapping[str, str], subject: str, text: str, clock: Callable[[], datetime]) -> Path:
    own = {key: value for key, value in environ.items() if key != fleet_config.CONFIG_VARIABLE}
    own[fleet_config.WORK_ROOT_VARIABLE] = str(lead.area)
    config = fleet_config.load(None, own, lead.area, lead.fleet)
    return mail.deliver_from_tool(config, lead.address, f"{SENDER}@{lead.fleet}", text, subject, clock)


def notify(environ: Mapping[str, str], subject: str, text: str, warn: Say, *, admiral_only: bool = False,
           clock: Callable[[], datetime] = time_forms.now_datetime) -> list[Path]:
    """Send one message to each lead, or each admiral only; return the paths written."""
    chosen = [lead for lead in leads(environ, warn) if lead.admiral or not admiral_only]
    if not chosen:
        warn("Note: no lead to notify: no fleet policy on this host names an admiral" +
             ("" if admiral_only else " or a captain"))
    written = []
    for lead in chosen:
        try:
            written.append(_deliver(lead, environ, subject, text, clock))
        except FleetError as error:
            warn(f"Warning: could not tell {lead.address}: {error.message}")
    return written
