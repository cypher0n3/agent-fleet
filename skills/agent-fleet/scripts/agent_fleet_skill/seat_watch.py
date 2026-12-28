"""The seat watcher: keeps the monitor state's seat records and the hang watch list in step with herdr.

Satisfies R-FLEET-032 and docs/specs/agent-fleet.md#tooling-placement (a bounded lease; subscribe to herdr's seat events
and reconcile with a full `herdr agent list` diff every 60 seconds while subscribed; when the stream drops, diff the
listing every 10 seconds and retry the subscription with a delay that starts at the poll interval and doubles to 300
seconds; a closed pane, an exited pane, a closed workspace and a released agent are each reported gone with that
reason; a seat only the listing lost is gone after `hang_watch.miss_ticks` consecutive listings without it; a new seat
goes on the hang watch list of the captain whose `worker_workspace_id` is its workspace; herdr unreachable keeps the
last known seats), R-FLEET-041 and docs/specs/state-machines-agent-fleet.md#daemon-health (one `degraded` event and
one `recovered` event for each episode of `herdr_unreachable` or `seat_watch_stream_dropped`, and the active
conditions in the `degraded` map of the state file), docs/specs/state-machines-agent-fleet.md#watch-list-membership,
and R-OUT-018 (service log lines).

The watcher owns the seat records of the monitor state file except the fields the daemon owns (`output_hash`, `since`,
`pane`, `watch`) and `session` (monitor_state.py); it writes `state`, `blocked_cause`, `unknown_cause`,
`herdr_status` and `tui`. A released agent stays in its seat record and on the list, with the state `unknown` and the
cause `pane_without_agent`, until its pane vanishes. Everything outside the watcher is reached through the ports of
`Ports`, so the loop runs against fakes.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Protocol

from agent_fleet_lib import seat_state, time_forms, yaml_scalars
from agent_fleet_lib.address import parse_address
from agent_fleet_lib.errors import FleetError

from . import monitor_state
from .daemon_ports import HerdrDown
from .seat_ports import StreamDown

OWNER = "seat_watch"
COMPONENT = "seat-watch"
PREFIX = "seat-watch."
UNREACHABLE = "herdr_unreachable"
STREAM_DROPPED = "seat_watch_stream_dropped"
RECORD_FIELDS = ("state", "blocked_cause", "unknown_cause", "herdr_status", "tui")
LOG_EVENTS = ("seat_new", "seat_gone", "lease_start", "lease_end", "stream_up", "stream_down", "herdr_down",
              "herdr_up", "lock_held")
CONDITION_LOG = {STREAM_DROPPED: ("stream_down", "stream_up"), UNREACHABLE: ("herdr_down", "herdr_up")}
PANE_PREFIX = "pane:"
Emit = Callable[[str, str, dict, str | None], None]


class Stream(Protocol):
    """An open herdr event subscription."""

    def next(self, timeout: float) -> dict | None:
        """Return the next event, or None when none comes within `timeout` seconds; raise `StreamDown` on failure."""

    def close(self) -> None:
        """Close the subscription."""


class Herdr(Protocol):
    """What the watcher asks of herdr."""

    def agents(self) -> list[dict]:
        """Return the rows of `herdr agent list`; raise `HerdrDown` when herdr cannot be reached."""

    def panes(self) -> set[str]:
        """Return the ids of the listed panes; raise `HerdrDown` when herdr cannot be reached."""

    def subscribe(self) -> Stream:
        """Return an open subscription to the seat events; raise `StreamDown` when there is none."""

    def process(self, pane: str) -> str | None:
        """Return `shell` or `other` for the pane's foreground process, or None when it cannot be read."""

    def screen(self, pane: str) -> str | None:
        """Return the pane's visible screen text, or None when it cannot be read."""


class Lists(Protocol):
    """The hang watch list and its one writer."""

    def read(self, captain: str) -> list[str]:
        """Return the captain's entries."""

    def add(self, captain: str, entry: str) -> str | None:
        """Add an entry; return None when done, else the error text."""

    def remove(self, captain: str, entry: str) -> str | None:
        """Remove an entry; return None when done, else the error text."""


class Clock(Protocol):
    """The time source."""

    def now(self) -> datetime:
        """Return the current instant."""

    def sleep(self, seconds: float) -> None:
        """Wait `seconds`."""


def no_kind(_tui: str | None) -> None:
    """Return no stall settings for a kind: nothing is matched against its screen."""


@dataclass(frozen=True)
class Ports:
    """Everything the watcher reaches outside itself; `kinds` gives the settings of a TUI kind (its `blocked`)."""

    herdr: Herdr
    lists: Lists
    clock: Clock
    kinds: Callable[[str | None], object] = no_kind


@dataclass(frozen=True)
class Timing:
    """The lease and the intervals, in seconds; the defaults are the specification's."""

    lease_seconds: int = 1800
    resync_seconds: int = 60
    poll_seconds: int = 10
    backoff_cap_seconds: int = 300


@dataclass(frozen=True)
class Scope:
    """What the policy gives the watcher: each captain's worker workspace, the captains' names, and the miss count."""

    workspaces: Mapping[str, str]
    captains: tuple[str, ...]
    miss_ticks: int = 3


@dataclass(frozen=True)
class Seat:
    """One watched seat: its list entry, its pane and workspace, the captain that owns it, and its record fields."""

    key: str
    pane: str | None
    workspace: str | None
    captain: str | None
    fields: Mapping[str, str]

    @property
    def entry(self) -> str:
        """The hang watch list entry: the herdr name, or `pane:<id>`."""
        return self.key.rpartition("@")[0]


def _flow_scalar(value: object) -> str:
    """Return a value as a scalar of a flow mapping: quoted when it holds a character a flow mapping reads as syntax."""
    text = yaml_scalars.quote(str(value))
    if text == str(value) and any(char in text for char in ":,[]{}"):
        return "'" + text.replace("'", "''") + "'"
    return text


def service_line(fields: Mapping[str, object]) -> str:
    """Return one service log line: a flow mapping on one line (R-OUT-018)."""
    return "{" + ", ".join(f"{name}: {_flow_scalar(value)}" for name, value in fields.items()) + "}"


def record_fields(row: Mapping, kind: object = None, overrides: Mapping | None = None) -> dict[str, str]:
    """Return the seat record fields of a herdr agent row: the state, its cause, an unknown status, and the kind."""
    state, blocked, unknown = seat_state.normalize(row, kind, overrides)
    found = {"state": state, "blocked_cause": blocked, "unknown_cause": unknown, "tui": row.get("agent")}
    raw = seat_state.raw_status(row)
    if raw is not None and raw not in seat_state.KNOWN_STATUSES:
        found["herdr_status"] = raw
    return {name: value for name, value in found.items() if isinstance(value, str) and value}


def address_of(key: str) -> str | None:
    """Return the seat key when it is a stored address, else None."""
    try:
        parse_address(key)
    except FleetError:
        return None
    return key


@dataclass(frozen=True)
class Setup:
    """What a watcher is given: its fleet, its state file, the policy's scope, its ports, and where its records go."""

    fleet: str
    state_path: Path
    scope: Scope
    ports: Ports
    emit: Emit
    log: Callable[[str], None]
    timing: Timing


@dataclass
class Lease:
    """The timeline of one lease: its end, the next listing and subscription attempt, and the open stream."""

    end: datetime
    due: datetime
    retry_at: datetime
    delay: int
    stream: Stream | None = None


@dataclass
class Memory:
    """What the watcher remembers within a lease: its seats, the released ones, the misses, and what it reported."""

    known: dict[str, Seat] = field(default_factory=dict)
    hidden: set[str] = field(default_factory=set)
    misses: dict[str, int] = field(default_factory=dict)
    active: set[str] = field(default_factory=set)
    warned: set[tuple[str, str]] = field(default_factory=set)
    counts: dict[str, int] = field(default_factory=lambda: {"seats_new": 0, "seats_gone": 0, "listings": 0})


class SeatWatcher:
    """One lease of the seat watcher over one fleet."""

    def __init__(self, fleet: str, state_path: Path, scope: Scope, ports: Ports, emit: Emit,
                 log: Callable[[str], None], timing: Timing = Timing()) -> None:
        self.setup = Setup(fleet, state_path, scope, ports, emit, log, timing)
        self.ports, self.timing = ports, timing
        self.owners = dict(scope.workspaces)
        self.names = {name.lower() for name in scope.captains}
        start = ports.clock.now()
        self.lease = Lease(start + timedelta(seconds=timing.lease_seconds), start, start, timing.poll_seconds)
        self.memory = Memory()

    def _now(self) -> datetime:
        return self.ports.clock.now()

    # -- the lease ---------------------------------------------------------------------------------------------

    def run(self) -> dict:
        """Watch until the lease ends; return what was found, as counts."""
        self._load()
        self.log("lease_start", lease_seconds=self.timing.lease_seconds)
        try:
            while self._now() < self.lease.end:
                self._step()
        finally:
            if self.lease.stream is not None:
                self.lease.stream.close()
        summary = {**self.memory.counts, "seats": len(self.memory.known)}
        self.log("lease_end", **summary)
        return summary

    def _step(self) -> None:
        now = self._now()
        if self.lease.stream is None and now >= self.lease.retry_at:
            self._subscribe(now)
        if now >= self.lease.due:
            self._reconcile(count=True)
        elif self.lease.stream is not None:
            self._listen(max(0.0, (min(self.lease.due, self.lease.end) - now).total_seconds()))
        else:
            wake = min(self.lease.due, self.lease.retry_at, self.lease.end)
            self.ports.clock.sleep(max(0.0, (wake - now).total_seconds()))

    def _subscribe(self, now: datetime) -> None:
        try:
            self.lease.stream = self.ports.herdr.subscribe()
        except StreamDown as error:
            self._condition(STREAM_DROPPED, True, str(error))
            self._retry_later(now)
            return
        self.lease.delay = self.timing.poll_seconds
        self._condition(STREAM_DROPPED, False)
        self.lease.due = now

    def _retry_later(self, now: datetime) -> None:
        self.lease.retry_at = now + timedelta(seconds=self.lease.delay)
        self.lease.delay = min(self.lease.delay * 2, self.timing.backoff_cap_seconds)

    def _listen(self, wait: float) -> None:
        try:
            event = self.lease.stream.next(wait)
        except StreamDown as error:
            self.lease.stream.close()
            self.lease.stream = None
            now = self._now()
            self._condition(STREAM_DROPPED, True, str(error))
            self._retry_later(now)
            self.lease.due = now
            return
        if event is not None:
            self._on_event(event)

    # -- what the state file holds -----------------------------------------------------------------------------

    def _stored(self) -> dict:
        return monitor_state.plain(monitor_state.load(self.setup.state_path)) if self.setup.state_path.exists() else {}

    def _load(self) -> None:
        """Take the conditions already active and the released seats from the state file."""
        stored = self._stored()
        self.memory.active = {name[len(PREFIX):] for name in stored.get("degraded", {}) if name.startswith(PREFIX)}
        for key, record in stored.get("seats", {}).items():
            if record.get("unknown_cause") == "pane_without_agent" and "pane" in record:
                self.memory.known[key] = Seat(key, record["pane"], None, None, {})
                self.memory.hidden.add(key)

    def _write(self, change: Callable[[dict], None]) -> None:
        monitor_state.update(self.setup.state_path, OWNER, change, time_forms.format_instant(self._now()))

    # -- the listing -------------------------------------------------------------------------------------------

    def _tracked(self, rows: list[dict]) -> dict[str, Seat]:
        """Return the seats of the listing that belong to a captain: in its worker workspace, and not a captain."""
        seats = {}
        for row in rows:
            pane, workspace = row.get("pane_id"), row.get("workspace_id")
            name = str(row.get("name") or "").strip().lower()
            if not isinstance(pane, str) or workspace not in self.owners or name in self.names:
                continue
            key = f"{name or PANE_PREFIX + pane}@{self.setup.fleet}"
            seats[key] = Seat(key, pane, workspace, self.owners[workspace], self._fields(row, pane))
        return seats

    def _fields(self, row: dict, pane: str) -> dict[str, str]:
        """Read the screen of a ready seat only when its kind has a blocked pattern to match against it."""
        kind, overrides = self.ports.kinds(row.get("agent")), {}
        if getattr(kind, "blocked", None) is not None and seat_state.normalize(row)[0] == "ready":
            screen = self.ports.herdr.screen(pane)
            overrides = {} if screen is None else {"screen": screen}
        return record_fields(row, kind, overrides)

    def _reconcile(self, count: bool) -> None:
        """Diff the live listing against the stored seats; `count` says whether a listing without a seat is a miss."""
        now = self._now()
        try:
            rows = self.ports.herdr.agents()
        except HerdrDown as error:
            self._condition(UNREACHABLE, True, str(error))
            retry = now + timedelta(seconds=self.timing.poll_seconds)
            self.lease.due = retry if count else min(self.lease.due, retry)
            return
        self._condition(UNREACHABLE, False)
        if count:
            self.memory.counts["listings"] += 1
            interval = self.timing.resync_seconds if self.lease.stream else self.timing.poll_seconds
            self.lease.due = now + timedelta(seconds=interval)
        tracked, stored = self._tracked(rows), self._stored().get("seats", {})
        for key in set(tracked) & set(stored):
            self.memory.known[key] = tracked[key]
            self.memory.hidden.discard(key)
            self.memory.misses.pop(key, None)
        for key in sorted(set(tracked) - set(stored)):
            self._admit(tracked[key])
        self._refresh([tracked[key] for key in sorted(set(tracked) & set(stored))], stored)
        if count:
            self._lose(sorted(set(stored) - set(tracked) - self.memory.hidden))
            self._check_hidden()

    def _admit(self, seat: Seat) -> None:
        """Put a new seat on its captain's list, then in the state file, then in the event log."""
        if seat.entry not in self.ports.lists.read(seat.captain):
            error = self.ports.lists.add(seat.captain, seat.entry)
            if error:
                self._warn("add", seat, error)
                return
        self._write(lambda body: body["seats"].__setitem__(seat.key, dict(seat.fields)))
        self.memory.known[seat.key] = seat
        self.memory.counts["seats_new"] += 1
        self._announce("seat_new", seat, None)

    def _refresh(self, seats: list[Seat], stored: dict) -> None:
        """Bring the stored record fields of seats that are still listed up to date, in one write."""
        stale = [seat for seat in seats
                 if {name: stored[seat.key][name] for name in RECORD_FIELDS if name in stored[seat.key]}
                 != seat.fields]
        if stale:
            self._write(lambda body: [self._set_fields(body, seat.key, seat.fields) for seat in stale])

    @staticmethod
    def _set_fields(body: dict, key: str, fields: Mapping[str, str]) -> None:
        record = body["seats"][key]
        for name in RECORD_FIELDS:
            record.pop(name, None)
        record.update(fields)

    def _lose(self, keys: list[str]) -> None:
        """Count a listing without each seat; the seat is gone after `miss_ticks` of them in a row."""
        for key in keys:
            self.memory.misses[key] = self.memory.misses.get(key, 0) + 1
            if self.memory.misses[key] >= self.setup.scope.miss_ticks:
                self._gone(key, "missing")

    def _check_hidden(self) -> None:
        """A released seat is forgotten when its pane is no longer listed."""
        if not self.memory.hidden:
            return
        try:
            panes = self.ports.herdr.panes()
        except HerdrDown as error:
            self._condition(UNREACHABLE, True, str(error))
            return
        for key in sorted(self.memory.hidden):
            if self.memory.known[key].pane not in panes:
                self._gone(key, "pane_vanished")

    # -- the events --------------------------------------------------------------------------------------------

    def _on_event(self, event: dict) -> None:
        data = event.get("data") if isinstance(event.get("data"), dict) else {}
        kind = event.get("event")
        if kind in ("pane_closed", "pane_exited"):
            self._leave(lambda seat: seat.pane == data.get("pane_id"), kind.removeprefix("pane_"))
        elif kind == "workspace_closed":
            self._leave(lambda seat: seat.workspace == data.get("workspace_id"), "closed")
        elif kind == "pane_agent_detected" and data.get("released") is True:
            self._release(data.get("pane_id"), data.get("final_status"))
        else:
            self._reconcile(count=False)

    def _leave(self, belongs: Callable[[Seat], bool], reason: str) -> None:
        for seat in [seat for seat in self.memory.known.values() if belongs(seat)]:
            self._gone(seat.key, reason)

    def _release(self, pane: object, final_status: object) -> None:
        """Herdr stopped tracking the agent: report the seat gone, and keep its record and list entry for the pane."""
        seat = next((item for item in self.memory.known.values()
                     if item.pane == pane and item.key not in self.memory.hidden), None)
        if seat is None:
            return
        process = self.ports.herdr.process(seat.pane)
        fields = {**{name: value for name, value in seat.fields.items() if name == "tui"},
                  **record_fields({}, None, {"pane_process": process} if process else {})}
        self._write(lambda body: self._set_fields(body, seat.key, fields))
        self.memory.known[seat.key] = Seat(seat.key, seat.pane, seat.workspace, seat.captain, fields)
        self.memory.hidden.add(seat.key)
        self.memory.counts["seats_gone"] += 1
        self._announce("seat_gone", seat, "released", final_status if isinstance(final_status, str) else None)

    def _gone(self, key: str, reason: str) -> None:
        """Take a seat off every captain's list, out of the state file, and report it; a failed removal is retried."""
        seat = self.memory.known.get(key) or Seat(key, None, None, None, {})
        removed = True
        for captain in self.setup.scope.captains:
            if seat.entry in self.ports.lists.read(captain):
                error = self.ports.lists.remove(captain, seat.entry)
                if error:
                    self._warn("remove", seat, error)
                    removed = False
        if not removed:
            return
        self._write(lambda body: body["seats"].pop(key, None))
        for table in (self.memory.known, self.memory.misses):
            table.pop(key, None)
        self.memory.hidden.discard(key)
        self.memory.counts["seats_gone"] += 1
        self._announce("seat_gone", seat, reason)

    # -- the record --------------------------------------------------------------------------------------------

    def _announce(self, event: str, seat: Seat, reason: str | None, final_status: str | None = None) -> None:
        data = {name: value for name, value in (("agent", address_of(seat.key)), ("pane", seat.pane),
                                                ("reason", reason)) if value}
        detail = f"final_status: {final_status}" if final_status else None
        message = self._emit(event, seat.key, data, detail)
        self.log(event, seat=seat.entry, pane=seat.pane, reason=reason, final_status=final_status, message=message)

    def _emit(self, event: str, subject: str, data: dict, detail: str | None) -> str | None:
        """Write an event; return the text of the failure when the event log cannot be written."""
        try:
            self.setup.emit(event, subject, data, detail)
        except (FleetError, OSError) as error:
            return f"event log not written: {error}"
        return None

    def log(self, event: str, **fields: object) -> None:
        """Write one service log line of the closed list of events."""
        if event not in LOG_EVENTS:
            raise ValueError(f"{event!r} is not a service log event of the seat watcher")
        self.setup.log(service_line({"component": COMPONENT, "event": event,
                                     **{name: value for name, value in fields.items() if value is not None}}))

    def _warn(self, action: str, seat: Seat, error: str) -> None:
        """Log a failed list edit once for each seat, action and text; the edit is tried again at the next listing."""
        if (seat.key + action, error) not in self.memory.warned:
            self.memory.warned.add((seat.key + action, error))
            self.log("seat_new" if action == "add" else "seat_gone", seat=seat.entry,
                     message=f"list {action} failed: {error}")

    def _condition(self, name: str, active: bool, detail: str | None = None) -> None:
        """Start or end one degraded condition; each change writes the state file, one event, and one log line."""
        if (name in self.memory.active) == active:
            return
        at = time_forms.format_instant(self._now())
        entry = {"component": COMPONENT, "condition": name, "since": at, "subject": COMPONENT,
                 **({"detail": detail} if detail else {})}
        self._write(lambda body: body["degraded"].__setitem__(PREFIX + name, entry) if active
                    else body["degraded"].pop(PREFIX + name, None))
        (self.memory.active.add if active else self.memory.active.discard)(name)
        message = self._emit("degraded" if active else "recovered", COMPONENT,
                             {"component": COMPONENT, "condition": name}, detail if active else None)
        self.log(CONDITION_LOG[name][not active], message=message or detail)
