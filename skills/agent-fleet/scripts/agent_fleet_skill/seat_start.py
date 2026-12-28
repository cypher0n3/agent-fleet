"""The checks before a seat starts: the budget rules, then the backend allocation (fleet-budget.md#seat-start).

The budget and backend modules own both checks; until they are integrated this module calls the narrow protocol
`SeatStart` and, for a fleet whose policy names no quartermaster and an entry with no backend, checks nothing, as
the specification says. Any other start is refused with `budget_refused` rather than allowed unchecked.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Protocol

from agent_fleet_lib import fleet_config, yaml_subset
from agent_fleet_lib.errors import FleetError, remedy
from agent_fleet_lib.fleet_config import FleetConfig


class SeatStart(Protocol):
    """A seat-start check: raise `FleetError` (`budget_refused`) to refuse the start of agent `key`."""

    def __call__(self, config: FleetConfig, environ: Mapping[str, str], key: str,
                 overrides: Mapping[str, bool]) -> None:
        """Refuse or allow the start."""


def _policy(environ: Mapping[str, str], fleet: str) -> dict:
    path = fleet_config.config_folder(environ) / "fleets" / fleet / "policy.yaml"
    found = yaml_subset.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    return found if isinstance(found, dict) else {}


def check(config: FleetConfig, environ: Mapping[str, str], key: str, overrides: Mapping[str, bool]) -> None:
    """Allow a start that needs no budget or allocation check; refuse every other until those modules are wired."""
    named = _policy(environ, config.fleet).get("quartermaster", {})
    if not (isinstance(named, dict) and named.get("name")) and not config.agents[key].get("backend"):
        return
    raise FleetError("budget_refused", f"the seat start of {key} needs the budget and allocation checks, which are not "
                     "wired into this tool yet", subject=key, overrides=dict(overrides),
                     remedies=[remedy("start the agent by hand")])
