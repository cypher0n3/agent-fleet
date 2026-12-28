"""The notional work gate made from the fleet's own files: what `fleet_monitor_policy.py notional-gate` runs.

Satisfies docs/specs/agent-fleet.md#notional-work-gate (the gate runs the budget module's `notional_gate.decide` over
the fleet's pools and records, its monitor state file, the pool's meter, the board's tasks, and the backend registry)
and docs/specs/backend-capacity.md#allocation-at-seat-start (rule 1: a seat whose entry names a readable `local`
backend is allowed only with room in the fleet's allocation, and the denial names the allocation).

`answer` is the default of `Tools.notional_gate`. Everything outside the files comes in through `Seams`, so a test
supplies the clock, the meter, the board, and the herdr listing and never runs a real meter or herdr.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from agent_fleet_lib import fleet_config, time_forms
from agent_fleet_lib.errors import FleetError
from agent_fleet_lib.fleet_config import FleetConfig
from agent_fleet_lib.skill_loader import require_skill

from . import (backend_live, backend_policy, backend_registry, backend_start, budget_policy, budget_records,
               event_audit, meter, notional_gate, real_ports, state_paths)
from .board_source import TodosBoard
from .daemon_ports import BoardUnreadable
from .state_access import StateAccess

ALL_TASKS = ("--all",)


@dataclass(frozen=True)
class Seams:
    """What the gate reads from outside its files: the working folder, the clock, the meter, the board, and herdr."""

    cwd: Path | None = None
    clock: Callable[[], datetime] = time_forms.now_datetime
    run: meter.Run = meter.run_command
    tasks: Callable[[Mapping[str, str], FleetConfig, dict], list[dict]] | None = None
    live: backend_start.Live | None = None


def board_tasks(environ: Mapping[str, str], config: FleetConfig, body: dict, cwd: Path | None = None) -> list[dict]:
    """Return every task of the board (`work.todos` of the policy), through `todos.py`.

    The board is the one in the `work_area` of the captain whose folder holds `cwd`; with none, the work root's.
    """
    script = require_skill("task-management") / "todos.py"
    here = (cwd or Path.cwd()).resolve()
    areas = [Path(area) for area in real_ports.work_areas(body).values()]
    area = next((item for item in areas if here.is_relative_to(item.resolve())), config.work_root)
    try:
        items, _ = TodosBoard(script, area / real_ports.todos_name(body), environ, filters=ALL_TASKS).read()
    except BoardUnreadable as error:
        raise FleetError("file_unreadable", f"the board {error} cannot be read, so the burn check cannot count "
                         "the running seats", subject=str(error)) from error
    return [item for item in items if isinstance(item, dict)]


def overrides_of(body: dict) -> dict[str, dict]:
    """Return the fleet override of each pool that has one, from the `budget.pools` of the policy."""
    pools = (body.get("budget") or {}).get("pools") or []
    return {str(node["name"]): node["fleet_override"] for node in pools
            if isinstance(node, dict) and isinstance(node.get("fleet_override"), dict)}


def _registry(environ: Mapping[str, str], fleet: str) -> backend_registry.Registry | None:
    """Return the host's backend registry, or None when it cannot be read: every seat is then a cloud seat."""
    try:
        return backend_registry.Registry.read(backend_policy.read(environ, fleet).registry)
    except FleetError:
        return None


def _entry_of(config: FleetConfig, name: str | None) -> Mapping | None:
    """Return the agents-map entry of a seat name, ignoring case, or None for a seat with no entry."""
    wanted = (name or "").casefold()
    return next((entry for key, entry in config.agents.items() if key.casefold() == wanted), None)


def _local(environ: Mapping[str, str], config: FleetConfig, registry: backend_registry.Registry | None,
           seams: Seams) -> Callable:
    """Return rule 1: None for a cloud seat, else whether the local seat has room in the allocation, and why."""
    def backend(seat: notional_gate.Seat) -> tuple[bool, str] | None:
        entry = _entry_of(config, seat.name)
        if entry is None or not backend_registry.local_backend(registry, entry):
            return None
        key = next(name for name in config.agents if name.casefold() == seat.name.casefold())
        live = seams.live or (lambda: backend_live.seats(environ))
        try:
            start = backend_start.check(config, environ, key, {}, live, seams.clock)
        except FleetError as error:
            return False, error.message
        return True, f"{key} is a local seat on {start.backend} with room in the allocation"

    return backend


def answer(environ: Mapping[str, str], fleet: str, seat: dict, seams: Seams | None = None) -> dict:
    """Ask the notional work gate whether the declared seat may open; return its answer.

    `seat` holds the facts the captain declared: `seat`, `tui`, `model`, `effort`, and `pool`, each a word or None.
    """
    seams = seams or Seams()
    config = fleet_config.load(None, environ, seams.cwd or Path.cwd(), fleet)
    budget, body = budget_policy.load(budget_policy.policy_path(fleet_config.config_folder(environ), fleet))
    stored = budget_records.load(budget_records.store_path(environ))
    state = StateAccess(state_paths.state_file(environ, fleet), seams.clock)
    registry = _registry(environ, fleet)
    outside = notional_gate.Outside(
        _local(environ, config, registry, seams),
        lambda pool: meter.observe(pool, state, event_audit.writer(environ, fleet, seams.clock), seams.clock(),
                                   run=seams.run),
        lambda: (seams.tasks or board_tasks)(environ, config, body, seams.cwd or Path.cwd()),
        lambda name: backend_registry.local_backend(registry, _entry_of(config, name)))
    gate = notional_gate.Gate(notional_gate.Sources(budget, stored, fleet, overrides_of(body)), outside, state,
                              event_audit.writer(environ, fleet, seams.clock), seams.clock)
    return notional_gate.decide(gate, notional_gate.Seat(str(seat["seat"]), str(seat.get("tui") or ""),
                                                         seat.get("model"), seat.get("effort"), seat.get("pool")))
