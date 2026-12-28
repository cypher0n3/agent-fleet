"""The hang watch: stall and blocked reasons for the agents a captain dispatches, and the watch list's miss count.

Satisfies R-FLEET-034 and docs/specs/agent-fleet.md#fleet-monitor-daemon (the stall hash with each kind's
`stall_ignore`, rename handling, the pane-ID fallback, `watch_miss` and `watch_drop`),
docs/specs/agent-fleet.md#wake-reasons (`stall_likely` for a working pane whose tail is unchanged for `stall.seconds`,
`blocked` for a blocked agent or an idle or done pane that matches its kind's `blocked_pattern`), and
docs/specs/state-machines-agent-fleet.md#watch-list-membership (`watch.state` and `watch.misses` of the seat record).

This module is pure: the daemon hands it the seat records, what herdr shows now (`Scan`), and the time, and it changes
the records in place and returns what the tick found. The seat records belong to the seat watcher and are never
created or removed here; only `output_hash`, `since`, `pane`, and `watch` change (monitor_state.FIELDS).
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime

from agent_fleet_lib import time_forms

STATE_FIELDS = ("output_hash", "since")


@dataclass(frozen=True)
class Settings:
    """The policy values the hang watch reads."""

    stall_seconds: int = 1800
    miss_ticks: int = 3
    min_minutes_between_wakes: int = 30


@dataclass(frozen=True)
class Kind:
    """What the watch needs to know of a TUI kind: whether it is verified and which text to ignore or match."""

    verified: bool = False
    ignore: tuple[re.Pattern, ...] = ()
    blocked: re.Pattern | None = None


@dataclass(frozen=True)
class Sighting:
    """One pane as herdr shows it: its agent status, kind, and output tail.

    `at_shell` is for a pane with no agent: True at its shell, False running something, None when unreadable.
    """

    pane: str
    status: str
    tui: str | None
    tail: str
    at_shell: bool | None = None


@dataclass(frozen=True)
class Scan:
    """What herdr shows of a captain's watched seats this tick.

    `agents` holds the agents in the captain's scope by name: the captain's worker workspace and the listed names.
    `elsewhere` is the tracked panes whose agent herdr shows outside that scope, and `bare` the tracked panes herdr
    still lists but shows no agent for.
    """

    agents: dict[str, Sighting] = field(default_factory=dict)
    elsewhere: frozenset[str] = frozenset()
    bare: dict[str, Sighting] = field(default_factory=dict)


@dataclass
class Found:
    """What one tick of the watch found for one captain."""

    reasons: list[dict] = field(default_factory=list)
    warnings: list[dict] = field(default_factory=list)
    events: list[tuple[str, str, dict]] = field(default_factory=list)
    drops: list[str] = field(default_factory=list)  # seat keys whose watch list entry is due to be removed
    evidence: dict[str, str] = field(default_factory=dict)  # the output tail of each agent a reason names


def digest(tail: str, kind: Kind) -> str:
    """Return the stall hash of an output tail after the kind's `stall_ignore` patterns are removed."""
    text = tail
    for pattern in kind.ignore:
        text = pattern.sub("", text)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _keys(seats: dict) -> dict[str, str]:
    return {key.partition("@")[0]: key for key in seats}


@dataclass(frozen=True)
class Tick:
    """What one run of the watch shares: what herdr shows, the kinds, the settings, the time, and the result."""

    scan: Scan
    kinds: Callable[[str | None], Kind]
    settings: Settings
    now: datetime
    found: Found


def _blocked(sighting: Sighting, kind: Kind) -> bool:
    if sighting.status == "blocked":
        return True
    return sighting.status in ("idle", "done") and kind.blocked is not None and bool(kind.blocked.search(sighting.tail))


def _evaluate(record: dict, name: str, sighting: Sighting, tick: Tick) -> None:
    kind, found = tick.kinds(sighting.tui or record.get("tui")), tick.found
    if record.get("watch", {}).get("state") == "missing":
        record["watch"] = {"state": "watched", "misses": 0}
    record["pane"] = sighting.pane
    if _blocked(sighting, kind):
        found.reasons.append({"code": "blocked", "subject": name})
        found.evidence[name] = sighting.tail
    fingerprint = digest(sighting.tail, kind)
    if record.get("output_hash") != fingerprint:
        record.update(output_hash=fingerprint, since=time_forms.format_instant(tick.now))
    elif sighting.status == "working" and kind.verified and (
            tick.now - time_forms.parse(record["since"])).total_seconds() >= tick.settings.stall_seconds:
        found.reasons.append({"code": "stall_likely", "subject": name})
        found.evidence[name] = sighting.tail


def _forget(record: dict) -> None:
    for name in STATE_FIELDS:
        record.pop(name, None)


def _carry(seats: dict, keys: dict[str, str], old: str, new: str) -> None:
    """Move the tracked state of a renamed agent to the seat record of its new name, when that record exists."""
    record = seats[keys[old]]
    if new in keys:
        seats[keys[new]].update({name: record[name] for name in (*STATE_FIELDS, "pane") if name in record})
    _forget(record)


def _missed(record: dict, key: str, tick: Tick) -> None:
    state = record.get("watch", {"state": "watched", "misses": 0})
    if state["state"] in ("dropped", "released"):
        return
    limit, prior = tick.settings.miss_ticks, state["misses"]
    misses = prior if prior >= limit else prior + 1
    record["watch"] = {"state": "missing", "misses": misses}
    tick.found.warnings.append({"code": "watch_miss", "subject": key.partition("@")[0], "count": misses})
    if prior < limit:
        tick.found.events.append(("watch_miss", key, {"agent": key, "misses": misses}))
    if misses >= limit:
        tick.found.drops.append(key)


def _unseen(seats: dict, keys: dict[str, str], name: str, tick: Tick) -> None:
    """Handle a listed name herdr does not show: a rename, the pane fallback, a pane out of scope, or a miss."""
    record, scan = seats[keys[name]], tick.scan
    pane = record.get("pane") or (name.removeprefix("pane:") if name.startswith("pane:") else None)
    renamed = next((other for other, seen in scan.agents.items() if seen.pane == pane), None) if pane else None
    if renamed is not None:
        _carry(seats, keys, name, renamed)
    elif pane in scan.elsewhere:
        _forget(record)
    elif pane in scan.bare:
        if scan.bare[pane].at_shell:
            _forget(record)
        else:
            _evaluate(record, name, scan.bare[pane], tick)
    else:
        _missed(record, keys[name], tick)


def watch(seats: dict, listed: list[str], scan: Scan, kinds: Callable[[str | None], Kind], settings: Settings,
          now: datetime) -> Found:
    """Change the seat records for one captain's tick and return its reasons, warnings, events, and seats to drop."""
    keys, tick = _keys(seats), Tick(scan, kinds, settings, now, Found())
    for name in dict.fromkeys([*listed, *scan.agents]):
        if name not in keys:
            continue
        if name in scan.agents:
            _evaluate(seats[keys[name]], name, scan.agents[name], tick)
        else:
            _unseen(seats, keys, name, tick)
    return tick.found
