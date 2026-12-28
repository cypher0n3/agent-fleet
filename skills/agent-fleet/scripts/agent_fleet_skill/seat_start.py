"""The checks before a seat starts: the budget rules, then the backend allocation (fleet-budget.md#seat-start).

`check` is the default of `Tools.seat_start`: it runs `budget_seat_start.check`, which owns both checks, raises
`FleetError` (`budget_refused` or `allocation_refused`) to refuse a start, and otherwise returns the chosen backend and
the warnings of an operator's override as `warnings` records (`code`, `subject`, `message`,
docs/specs/output-contracts.md). A fleet
whose policy names no quartermaster and an entry with no backend is checked by nothing, as the specification says.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Protocol

from agent_fleet_lib.fleet_config import FleetConfig

from . import budget_seat_start
from .backend_start import Start


class SeatStart(Protocol):
    """A seat-start check: raise `FleetError` to refuse the start of agent `key`; return the backend and warnings."""

    def __call__(self, config: FleetConfig, environ: Mapping[str, str], key: str,
                 overrides: Mapping[str, bool]) -> Start:
        """Refuse or allow the start."""


def _record(key: str, found: Mapping) -> dict:
    subject = found.get("pool") or found.get("backend") or key
    return {"code": str(found.get("code", "budget_override")), "subject": str(subject),
            "message": str(found.get("reason") or found.get("code") or "")}


def check(config: FleetConfig, environ: Mapping[str, str], key: str, overrides: Mapping[str, bool]) -> Start:
    """Refuse a start that breaks the budget rules or the allocation; return the backend and the override warnings."""
    found = budget_seat_start.check(config, environ, key, overrides)
    return Start(found.backend, tuple(_record(key, item) for item in found.warnings), found.over_allocation)
