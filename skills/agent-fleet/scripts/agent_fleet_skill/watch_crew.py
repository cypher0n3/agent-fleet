"""Who a watch alert goes to: the live member seats, their captains, the pool's coordinators, and the quartermaster.

Satisfies docs/specs/fleet-budget.md#stops-and-breaches (the recipients of a `stop`: the working member seats, their
captains, and every live coordinator of the pool, R-FLEET-190; a captain, the admiral, the quartermaster, or a
coordinator is never a member seat), #jumps (the quartermaster and the captains of the working member seats, or of
every live member seat when none is working; a shared pool never falls back to every member seat), and
#spills-to-paid-use (the captains of the working seats on the pool's `models`).

The seats come in as `Seat` records from the daemon's roster; this module reads nothing else.
"""

from __future__ import annotations

from dataclasses import dataclass

from . import budget_policy, budget_records, budget_seat_start


@dataclass(frozen=True)
class Seat:
    """One live seat: its herdr name, TUI, model, status (`working` or not), captain, and whether it is a lead."""

    name: str
    tui: str | None = None
    model: str | None = None
    status: str = "idle"
    captain: str | None = None
    lead: bool = False


def unique(names: list[str]) -> tuple[str, ...]:
    """Return the names once each, in order, a name matched without regard to case."""
    seen: dict[str, str] = {}
    for name in names:
        seen.setdefault(name.lower(), name)
    return tuple(seen.values())


def members(pool: budget_policy.Pool, seats: list[Seat]) -> list[Seat]:
    """Return the live member seats of the pool: a lead is never one."""
    return [seat for seat in seats if not seat.lead and budget_seat_start.is_member(pool, seat.name, seat.tui)]


def working(seats: list[Seat]) -> list[Seat]:
    """Return the seats herdr reports `working`."""
    return [seat for seat in seats if seat.status == "working"]


def captains(seats: list[Seat]) -> tuple[str, ...]:
    """Return the captain of each seat, once each; a seat with no captain adds none."""
    return unique([seat.captain for seat in seats if seat.captain])


def coordinators(pool: budget_policy.Pool, seats: list[Seat]) -> tuple[str, ...]:
    """Return the live seats named in the pool's `coordinators`."""
    named = {name.lower() for name in pool.rules.coordinators}
    return unique([seat.name for seat in seats if seat.name.lower() in named])


def quartermaster(roles: budget_records.Roles) -> tuple[str, ...]:
    """Return the role holder that relays budget alerts to the operator, or nobody when no role is configured."""
    holder = roles.holder()
    return () if holder is None else (holder[0],)


def stop_recipients(pool: budget_policy.Pool, seats: list[Seat]) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """Return the recipients of a stop and, as the second part, the working member seats that get the worker text.

    The first part holds every recipient once, workers included; with `stop_mode: hard` the second part is empty,
    since every recipient then gets the stop text.
    """
    workers = working(members(pool, seats))
    everyone = unique([*(seat.name for seat in workers), *captains(workers), *coordinators(pool, seats)])
    return everyone, () if pool.stops.mode == "hard" else unique([seat.name for seat in workers])


def jump_recipients(pool: budget_policy.Pool, seats: list[Seat]) -> tuple[str, ...]:
    """Return the captains a jump goes to, besides the quartermaster."""
    live = members(pool, seats)
    busy = working(live)
    if busy:
        return captains(busy)
    return () if pool.shared else captains(live)


def spill_recipients(pool: budget_policy.Pool, seats: list[Seat]) -> tuple[str, ...]:
    """Return the captains of the working live seats whose model is one of the pool's `models`."""
    models = {model.lower() for model in pool.rules.models}
    return captains([seat for seat in working(seats) if seat.model and seat.model.lower() in models])
