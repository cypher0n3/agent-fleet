"""The outside watchdog's judgment: is the fleet stale, and is herdr unreachable, as pure functions.

Satisfies docs/specs/agent-fleet.md#outside-watchdog (a fleet is stale when the heartbeat is older than the stale
threshold, absent, or unreadable, or when the daemon is enabled but not running; a missing heartbeat does not count
while the daemon is running and younger than the startup grace, which defaults to two `tick_seconds`; a heartbeat
that exists but is too old, a daemon that is enabled but not running, and a daemon whose age cannot be read stay
stale at once; the herdr alert holds when the daemon runs, is enabled, or has a fresh heartbeat and herdr has been
unreachable for one outcome window), R-FLEET-061, and docs/specs/state-machines-agent-fleet.md (episode classes
`daemon_down`, `stale_heartbeat`, and `herdr_unreachable`).
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .watchdog_scheduler import Unit

STALE_CLASSES = ("daemon_down", "stale_heartbeat")


@dataclass(frozen=True)
class Limits:
    """The seconds of the policy: the startup grace and the window herdr must stay down for an alert."""

    grace: int
    window: int


@dataclass(frozen=True)
class Facts:
    """What one run found: the heartbeat's lateness, the platform's answer, and how long herdr has been down.

    `readable` is False when the state file is absent or fails its schema; `late` is how many seconds past its
    threshold a heartbeat is, None while fresh or absent; `herdr_seconds` is None while herdr is reachable.
    """

    readable: bool
    has_heartbeat: bool
    late: int | None
    unit: Unit
    limits: Limits
    herdr_seconds: int | None
    age_seconds: int | None = None


@dataclass(frozen=True)
class Verdict:
    """What the facts mean: the stale class or None, whether herdr is unreachable, and the grace that held."""

    stale: str | None
    herdr: bool
    fresh: bool
    grace: dict | None = None
    notes: list[str] = field(default_factory=list)


def judge(facts: Facts) -> Verdict:
    """Return the verdict of one run."""
    fresh = facts.readable and facts.has_heartbeat and facts.late is None
    unit, notes = facts.unit, [facts.unit.note] if facts.unit.note else []
    grace = None
    if fresh:
        stale = "daemon_down" if unit.down else None
    elif unit.down:
        stale = "daemon_down"
    else:
        stale = "stale_heartbeat"
        absent = not (facts.readable and facts.has_heartbeat)
        if absent and unit.running and unit.age_seconds is not None and unit.age_seconds < facts.limits.grace:
            stale, grace = None, {"age_seconds": unit.age_seconds, "grace_seconds": facts.limits.grace}
    alive = fresh or unit.running is True or unit.enabled is True
    herdr = facts.herdr_seconds is not None and facts.herdr_seconds >= facts.limits.window and alive
    return Verdict(stale, herdr, fresh, grace, notes)
