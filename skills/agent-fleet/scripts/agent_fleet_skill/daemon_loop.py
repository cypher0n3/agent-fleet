"""The fleet-monitor daemon's loop: one tick reads the fleet and gives each captain one wake cycle.

Satisfies R-STATE-018 and docs/specs/state-machines-agent-fleet.md#wake-cycle (each captain's assessment ends in
exactly one tick result, with the preconditions run in the fixed order captain state, input box, compacting, reasons
present, cooldown, rate limit), docs/specs/agent-fleet.md#fleet-monitor-daemon (the herdr backoff from `tick_seconds`
doubling to 3600, the send outcomes and what each does, a config-fatal error stops the daemon, a stop request
finishes the send under way and wakes no more captains), R-STATE-030 (an uncertain send leaves an `ambiguous` wake
record and a retry settles it), R-STATE-060 to R-STATE-063 (the routine-duties wake through `duties`), and the
heartbeat of docs/specs/agent-fleet.md#daemon-liveness.

The loop reaches herdr, the board, the sender and the clock only through `daemon_ports`. The state file is changed
only as `fleet_monitor`, in one short update per captain, and never while a send is under way.
"""

from __future__ import annotations

import copy
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

from agent_fleet_lib import time_forms
from agent_fleet_lib.errors import FleetError

from . import (daemon_health, duties, hang_watch, monitor_state, noidle, notifier_health, seat_restore,
               wake_log, wake_text, wakes)
from .backend_capacity import HELD_BUSY, HELD_MINIMUM, HELD_REASON
from .daemon_ladder import Ladder
from .daemon_ports import BoardUnreadable, Body, HerdrDown, Observation, Policy, Ports

OWNER = "fleet_monitor"
WAKEABLE = ("ready", "working")
CONFIG_FATAL = ("usage_error", "invalid_input", "not_in_herdr", "target_invalid")
HOUR = timedelta(hours=1)
HANG = ("stall_likely", "blocked")
RENAME = ["herdr", "agent", "rename", "<pane>"]
Emit = Callable[[str, str, dict, str | None], None]


class ConfigFatal(Exception):
    """A configuration fault that only an operator can clear: the daemon logs it and stops (exit 16)."""


class PolicyInvalid(Exception):
    """The policy could not be read or is invalid."""


@dataclass
class Assessment:
    """One captain's assessment: the log entry being built and the changes it makes to the state."""

    entry: dict
    record: dict
    wake: tuple[str, dict] | None = None
    retired: tuple[str, list[dict]] | None = None
    events: list[tuple[str, str, dict, str | None]] = field(default_factory=list)
    hang: hang_watch.Found = field(default_factory=hang_watch.Found)
    check: tuple[str, str, str] | None = None


@dataclass(frozen=True)
class Round:
    """What every captain's cycle of one tick shares: the policy, the time, the warnings, and the hang watch."""

    policy: Policy
    now: datetime
    warnings: list[dict]
    hangs: dict[str, hang_watch.Found]


def _leg(delay: int, until: datetime) -> dict:
    return {"delay_seconds": delay, "until": time_forms.format_instant(until)}


class Daemon:
    """The daemon's tick loop over narrow ports."""

    def __init__(self, folder: Path, policy: Callable[[], Policy], ports: Ports, emit: Emit,
                 stopped: Callable[[], bool] = lambda: False) -> None:
        self.folder = folder
        self.read_policy, self.ports, self.emit_event, self.stopped = policy, ports, emit, stopped
        self.policy: Policy | None = None
        self.ladder = Ladder(ports, self._body, self._save, self._emit, self._log)

    def _renewed(self) -> None:
        """Take the new ports when the policy changed under the daemon, keeping what the ladder remembers."""
        fresh = self.ports.upkeep.renew()
        if fresh is None:
            return
        memory = self.ladder.memory
        self.ports = fresh
        self.ladder = Ladder(fresh, self._body, self._save, self._emit, self._log)
        vars(self.ladder.memory).update(vars(memory))

    @property
    def state(self) -> Path:
        """The monitor state file."""
        return self.folder / "state.yaml"

    # -- state and log -----------------------------------------------------------------------------------------

    def _body(self) -> dict:
        if self.state.exists():
            return monitor_state.plain(monitor_state.load(self.state))
        return monitor_state.new_body(time_forms.format_instant(self.ports.clock.now()))

    def _save(self, change: Callable[[dict], None], at: str) -> None:
        monitor_state.update(self.state, OWNER, change, at)

    def _log(self, entry: dict) -> None:
        limit = self.policy.keep.max_log_entries if self.policy else wake_log.DEFAULT_MAX_ENTRIES
        self.ladder.memory.entries.append(entry)
        wake_log.append(self.folder, entry, limit)

    def _emit(self, at: datetime, event: str, subject: str, data: dict, detail: str | None = None) -> None:
        """Write one event; when the event log cannot be written, record an `error` entry and carry on."""
        try:
            self.emit_event(event, subject, data, detail)
        except (FleetError, OSError) as error:
            self._log({"at": time_forms.format_instant(at), "captain": subject, "decision": "error", "result": "error",
                       "warnings": [{"code": "degraded", "subject": daemon_health.COMPONENT, "message": str(error)}]})

    # -- policy and health -------------------------------------------------------------------------------------

    def _policy(self, now: datetime) -> Policy:
        try:
            self.policy = self.read_policy()
        except PolicyInvalid as error:
            if self.policy is None:
                raise ConfigFatal(str(error)) from error
            self._condition("policy_invalid_reload", now, active=True, detail=str(error))
        else:
            self._condition("policy_invalid_reload", now, active=False)
        return self.policy

    def _condition(self, condition: str, now: datetime, *, active: bool, detail: str | None = None) -> None:
        """Set or clear one condition and write its `degraded` or `recovered` event when that changed it."""
        at, changed = time_forms.format_instant(now), []

        def change(body: dict) -> None:
            changed.append(daemon_health.set_condition(body, condition, at, detail) if active
                           else daemon_health.clear_condition(body, condition))

        if active or self.state.exists():
            self._save(change, at)
        if changed and changed[0]:
            data = {"component": daemon_health.COMPONENT, "condition": condition}
            self._emit(now, "degraded" if active else "recovered", daemon_health.COMPONENT, data, detail)

    # -- the run -----------------------------------------------------------------------------------------------

    def start(self) -> None:
        """Begin: read the policy (an invalid one is config-fatal), enter `starting`, and sweep saved messages."""
        now = self.ports.clock.now()
        policy = self._policy(now)
        at = time_forms.format_instant(now)
        self._save(lambda body: daemon_health.move(body, "starting", at), at)
        for captain in policy.captains:
            self.ports.sender.sweep(captain)
            self._tidy(captain, now)

    def _tidy(self, captain: str, now: datetime) -> None:
        """Tidy the captain's wake files and write a `wake_read` event for each one moved; a failure is logged."""
        if self.ports.upkeep.tidier is None:
            return
        body, days = self._body(), self.policy.pacing.wake_file_retention_days
        delivered = body["captains"].get(captain, {}).get("pacing", {}).get("last_wake_at")
        try:
            moved = self.ports.upkeep.tidier.tidy(captain, now, body["wakes"], delivered, days)
        except (FleetError, OSError) as error:
            moved = []
            message = f"wake file tidy failed: {error}"
            warning = {"code": "degraded", "subject": daemon_health.COMPONENT, "message": message}
            self._log({"at": time_forms.format_instant(now), "captain": captain, "decision": "error",
                       "result": "error", "warnings": [warning]})
        for wake_id, reason in moved:
            self._emit(now, "wake_read", captain, {"wake_id": wake_id, "reason": reason})

    def run(self, max_ticks: int | None = None) -> None:
        """Tick until stopped (or `max_ticks`), sleeping between ticks, then stop cleanly."""
        self.start()
        ticks = 0
        while not self.stopped() and (max_ticks is None or ticks < max_ticks):
            sleep = self.tick()
            ticks += 1
            if not self.stopped() and (max_ticks is None or ticks < max_ticks):
                self.ports.clock.sleep(sleep)
        self.stop()

    def stop(self) -> None:
        """Record the stop: the state becomes `stopped`."""
        at = time_forms.format_instant(self.ports.clock.now())
        self._save(lambda body: daemon_health.move(body, "stopped", at), at)

    def tick(self) -> int:
        """Run one tick and return the seconds to sleep before the next."""
        self._renewed()
        now = self.ports.clock.now()
        policy = self._policy(now)
        body = self._body()
        late = daemon_health.stale_age(body, now, policy.tick_seconds)
        backoff = body["daemon"]["backoff_seconds"] if "daemon" in body else 0
        self.ladder.memory.entries.clear()
        holders = [item.name for item in policy.duties.holders.values() if item.name not in policy.captains]
        self._reset(policy, at=now)
        self._restore(policy, now)
        self._detect(now)
        try:
            seen = self.ports.reader.read((*policy.captains, *holders))
        except HerdrDown:
            return self._herdr_down(policy, now, backoff)
        if backoff:
            self._condition("herdr_unreachable", now, active=False)
            for captain in policy.captains:
                self.ports.sender.sweep(captain)
        self._notifier(now)
        warnings = [] if late is None else [{"code": "heartbeat_stale", "age_seconds": late}]
        warnings.extend({"code": "degraded", "subject": item["component"], "message": item["condition"]}
                        for item in body["degraded"].values())
        warnings.extend(self._pool_low(policy))
        shared = Round(policy, now, warnings, self._hang(policy, now))
        for number, captain in enumerate(policy.captains):
            if self.stopped():
                self._stopping(policy.captains[number:], now)
                break
            self._cycle(captain, seen.get(captain), shared)
        self.ladder.duties(policy, seen, now)
        self._notes(now)
        return self._finish(policy, now, 0)

    def _pool_low(self, policy: Policy) -> list[dict]:
        """Return the `pool_low` warning when fewer than `evergreen.min_units` pool units are unstarted."""
        pool, limit = self.ports.upkeep.pool, policy.keep.evergreen_min_units
        if pool is None:
            return []
        try:
            count = pool.unstarted()
        except BoardUnreadable:
            return []
        return [{"code": "pool_low", "count": count, "limit": limit}] if count < limit else []

    def _restore(self, policy: Policy, now: datetime) -> None:
        """Give each captain's seats back the names they lost; what was done is owed to the captain's next wake."""
        if self.ports.upkeep.restorer is None:
            return
        anchors, watcher = copy.deepcopy(self._body().get("seat_anchor", {})), self.ports.watcher
        try:
            for captain in policy.captains:
                found = self.ports.upkeep.restorer.restore(captain, watcher.listed(captain) if watcher else [], anchors)
                for name, text in found.notes:
                    self._emit(now, "note", name, {}, text)
        except HerdrDown:
            return
        self._save(lambda body: body.update(seat_anchor=anchors), time_forms.format_instant(now))

    def _reset(self, policy: Policy, at: datetime) -> None:
        """Reset the state of a captain whose `work_area` changed in a reload, and drop that of one that left."""
        memory = self.ladder.memory
        areas = {name: getattr(policy.captains, "areas", {}).get(name) for name in policy.captains}
        before, memory.areas = memory.areas, areas
        if before is None:
            return
        stale = [name for name, area in before.items() if name not in areas or areas[name] != area]
        if stale:
            def change(body: dict) -> None:
                for name in stale:
                    body["captains"].pop(name, None)
                    body["checks"].pop(noidle.key(name), None)

            self._save(change, time_forms.format_instant(at))

    def _detect(self, now: datetime) -> None:
        """Record the detected agents of the captains' workspaces; write a `note` for each one newly refused."""
        if self.ports.upkeep.detector is None:
            return
        try:
            refused = self.ports.upkeep.detector()
        except (FleetError, OSError):
            return
        memory = self.ladder.memory
        for name, reason in refused.items():
            if name not in memory.refused:
                self._emit(now, "note", name, {}, f"{name} was not recorded as a temporary agent: {reason}")
        memory.refused = set(refused)

    def _notes(self, now: datetime) -> None:
        """Write a `notify` event for each desktop note shown for a card opened this tick."""
        if self.ports.escalation is None:
            return
        for key, result, cause, detail in self.ports.escalation.cards.pushes():
            data = {"key": key, "result": result, **({"cause": cause} if cause else {})}
            self._emit(now, "notify", key, data, detail)

    def _notifier(self, now: datetime) -> None:
        """Settle the notifier's degraded conditions from what the notifier found, and write the events it returns."""
        if self.ports.upkeep.notifier is None:
            return
        at, found, events = time_forms.format_instant(now), self.ports.upkeep.notifier(), []

        def change(body: dict) -> None:
            mine = {key: item for key, item in body["degraded"].items()
                    if item["component"] == notifier_health.COMPONENT}
            entries, new = notifier_health.reconcile({item["condition"]: item for item in mine.values()}, found, at)
            events.extend(new)
            for key in mine:
                del body["degraded"][key]
            body["degraded"].update({f"{notifier_health.COMPONENT}.{name}": item for name, item in entries.items()})

        monitor_state.update(self.state, "fleet_notify", change, at)
        for event, data in events:
            self._emit(now, event, notifier_health.COMPONENT, data)

    def _finish(self, policy: Policy, now: datetime, backoff: int) -> int:
        """Save the daemon's state and the heartbeat, which end every completed tick; return the sleep."""
        sleep = daemon_health.sleep_seconds(policy.tick_seconds, backoff)
        at = time_forms.format_instant(now)

        def change(body: dict) -> None:
            daemon_health.move(body, "backing_off" if backoff else "running", at, backoff)
            daemon_health.beat(body, now, sleep)

        self._save(change, at)
        return sleep

    def _herdr_down(self, policy: Policy, now: datetime, backoff: int) -> int:
        delay = daemon_health.next_backoff(backoff, policy.tick_seconds)
        at = time_forms.format_instant(now)
        for captain in policy.captains:
            self._log({"at": at, "captain": captain, "decision": "skip", "result": "skipped",
                       "reason": {"code": "herdr_unreachable", "subject": captain}})
        self._condition("herdr_unreachable", now, active=True)
        return self._finish(policy, now, delay)

    def _hang(self, policy: Policy, now: datetime) -> dict[str, hang_watch.Found]:
        """Run the hang watch for every captain: update the seat records and settle the names due to be dropped."""
        watcher, found = self.ports.watcher, {}
        if watcher is None:
            return found
        for captain in policy.captains:
            listed = watcher.listed(captain)
            seats = self._body()["seats"]
            panes = sorted({item["pane"] for item in seats.values() if "pane" in item}
                           | {name.removeprefix("pane:") for name in listed if name.startswith("pane:")})
            try:
                scan = watcher.scan(captain, listed, panes)
            except HerdrDown as error:
                found[captain] = hang_watch.Found(warnings=[{"code": "tail_unreadable", "message": str(error)}])
                continue
            found[captain] = self._watch(captain, listed, scan, policy, now)
        return found

    def _watch(self, captain: str, listed: list[str], scan: hang_watch.Scan, policy: Policy,
               now: datetime) -> hang_watch.Found:
        watcher, at, kept = self.ports.watcher, time_forms.format_instant(now), []
        self._save(lambda body: kept.append(hang_watch.watch(body["seats"], listed, scan, watcher.kind, policy.hang,
                                                             now)), at)
        found = kept[0]
        for event, key, data in found.events:
            self._emit(now, event, key, data)
        for key in found.drops:
            self._drop(captain, key, found, now)
        return found

    def _drop(self, captain: str, key: str, found: hang_watch.Found, now: datetime) -> None:
        """Remove a name from the watch list after its last miss, or leave it to retry on the next tick."""
        at = time_forms.format_instant(now)
        misses = self._body()["seats"][key]["watch"]["misses"]
        error = self.ports.watcher.drop(captain, key.partition("@")[0])
        data = {"agent": key, "misses": misses}
        if error is None:
            self._save(lambda body: body["seats"][key].update(watch={"state": "dropped", "misses": misses}), at)
            found.warnings.append({"code": "watch_drop", "subject": key.partition("@")[0], "count": misses})
            self._emit(now, "watch_drop", key, data)
        elif any(item[:2] == ("watch_miss", key) for item in found.events):
            self._emit(now, "watch_drop_failed", key, {**data, "error": error})

    def _stopping(self, captains: tuple[str, ...], now: datetime) -> None:
        for captain in captains:
            self._log({"at": time_forms.format_instant(now), "captain": captain, "decision": "skip",
                       "result": "skipped", "reason": {"code": "stopping", "detail": {"why": "signal"}}})

    # -- one captain -------------------------------------------------------------------------------------------

    def _cycle(self, captain: str, seen: Observation | None, shared: Round) -> None:
        policy, now = shared.policy, shared.now
        self.ladder.tick(captain, seen, policy, now)
        body = self._body()
        work = Assessment({"at": time_forms.format_instant(now), "captain": captain, "decision": "skip",
                           "result": "skipped"}, copy.deepcopy(body["captains"].get(captain, {"state": "skipped"})),
                          hang=shared.hangs.get(captain, hang_watch.Found()))
        warnings = [*shared.warnings, *work.hang.warnings]
        if warnings:
            work.entry["warnings"] = warnings
        fatal: ConfigFatal | None = None
        try:
            self._assess(work, captain, seen, policy, now, body)
        except ConfigFatal as error:
            fatal = error
            work.entry.update(decision="error", result="error")
            self._skip(work, "error", "send_refused", captain, {
                "send_outcome": work.entry["send"]["outcome"], "exit_code": work.entry["send"]["exit_code"]})
        self._commit(work, captain, now)
        if fatal is not None:
            raise fatal

    def _commit(self, work: Assessment, captain: str, now: datetime) -> None:
        at = time_forms.format_instant(now)
        work.record["state"] = work.entry["result"]

        def change(body: dict) -> None:
            body["captains"][captain] = work.record
            if work.wake is not None:
                body["wakes"][work.wake[0]] = work.wake[1]
            if work.retired is not None:
                wakes.retried(body["wakes"], work.retired[0], work.retired[1])
            if work.check is not None:
                noidle.delivered(body["checks"], captain, noidle.Delivery(*work.check), now,
                                 timedelta(minutes=self.policy.no_idle.window_minutes))

        self._save(change, at)
        self._log(work.entry)
        for event, subject, data, detail in work.events:
            self._emit(now, event, subject, data, detail)

    @staticmethod
    def _skip(work: Assessment, result: str, code: str, subject: str, detail: dict | None = None) -> None:
        work.entry["result"] = result
        work.entry["reason"] = {"code": code, "subject": subject}
        if detail is not None:
            work.entry["reason"]["detail"] = detail

    @staticmethod
    def _waiting(work: Assessment, leg: str, now: datetime) -> bool:
        until = work.record.get("backoff", {}).get(leg, {}).get("until")
        return until is not None and time_forms.parse(until) > now

    @staticmethod
    def _back_off(work: Assessment, leg: str, policy: Policy, now: datetime) -> None:
        previous = work.record.get("backoff", {}).get(leg, {}).get("delay_seconds", 0)
        delay = daemon_health.next_backoff(previous, policy.tick_seconds)
        work.record.setdefault("backoff", {})[leg] = _leg(delay, now + timedelta(seconds=delay))

    def _missing(self, work: Assessment, leg: str, captain: str, policy: Policy, now: datetime) -> None:
        """Back the next lookup or send off and log the captain as missing, with the rename remedy."""
        self._back_off(work, leg, policy, now)
        work.entry["remedy"] = {"code": "rename_pane", "command": [*RENAME, captain]}
        self._skip(work, "captain_missing", "captain_missing", captain)

    def _assess(self, work: Assessment, captain: str, seen: Observation | None, policy: Policy, now: datetime,
                body: dict) -> None:
        if self._waiting(work, "lookup", now):
            return self._skip(work, "captain_missing_backoff", "captain_missing_backoff", captain)
        if seen is None:
            return self._missing(work, "lookup", captain, policy, now)
        work.record.get("backoff", {}).pop("lookup", None)
        if self._waiting(work, "send", now):
            return self._skip(work, "send_backoff", "send_missing_backoff", captain)
        if self._preconditions(work, captain, seen, policy, now, body):
            return None
        return self._send(work, captain, policy, now, body)

    def _preconditions(self, work: Assessment, captain: str, seen: Observation, policy: Policy, now: datetime,
                       body: dict) -> bool:
        """Run the preconditions in their fixed order; return True when one stopped the cycle."""
        if seen.state not in WAKEABLE:
            self._skip(work, "skipped", "captain_not_wakeable", captain, {"state": seen.state})
        elif seen.input == "draft":
            self._skip(work, "skipped", "input_not_empty", captain)
        elif seen.input == "unverified":
            self._skip(work, "skipped", "input_unverified", captain, {"cause": seen.input_cause or "no_frame"})
        elif seen.compacting:
            self._skip(work, "skipped", "compacting", captain)
        elif not self._reasons(work, captain, seen, policy, now, body):
            return True
        elif self._cooling(work, policy, now):
            self._skip(work, "skipped", "cooldown", captain)
        elif self._limited(work, policy, now):
            self._skip(work, "skipped", "rate_limit", captain)
        else:
            return False
        return True

    def _reasons(self, work: Assessment, captain: str, seen: Observation, policy: Policy, now: datetime,
                 body: dict) -> bool:
        """Gather the reasons from the board and the duties; return False when none applies or the board fails."""
        working = seen.state == "working"
        try:
            given = self.ports.board.reasons(captain, now, working)
        except BoardUnreadable as error:
            self.ladder.board(captain, True, policy, now)
            self._condition("board_unparsable", now, active=True, detail=str(error))
            self._skip(work, "board_unreadable", "board_unreadable", captain, {"path": str(error)})
            return False
        self.ladder.board(captain, given.stale, policy, now)
        self._condition("board_unparsable", now, active=given.stale)
        if given.stale:
            work.entry.setdefault("warnings", []).append(
                {"code": "degraded", "subject": daemon_health.COMPONENT,
                 "message": "board unparsable, using last good copy"})
        record = work.record.setdefault("routine_duties", {"state": "idle", "last_wake_at": None})
        was_due = record.get("state") == "due"
        choice = duties.tick(record, now, time_forms.parse(body["meta"]["created"]), captain, working,
                             policy.duties.seconds, policy.duties.delay_bound_seconds)
        if choice.action == "delay" and not was_due:
            work.events.append(("wake_delayed", captain, choice.delayed, None))
        ready, held = self._unheld(given.reasons, captain, seen.state)
        reasons = [*ready, *choice.reasons, *self._hang_reasons(work, policy, now)]
        if given.warnings:
            work.entry.setdefault("warnings", []).extend(given.warnings)
        if held:
            work.entry["held"] = held
        if not reasons:
            self._skip(work, "skipped", "no_reason", captain, {"why": held} if held else None)
            return False
        work.entry["reasons"] = reasons
        return True

    def _unheld(self, reasons: list[dict], captain: str, state: str) -> tuple[list[dict], str | None]:
        """Return the reasons without `work_pending` unless the fleet is below its minimum and not full and the
        captain is idle, and the text of the held reason, or None (docs/specs/backend-capacity.md#wake-triggers)."""
        if not any(item["code"] == "work_pending" for item in reasons):
            return reasons, None
        capacity = self.ports.upkeep.capacity
        level = capacity.level(captain) if capacity is not None else "below"
        held = {"full": HELD_REASON, "minimum": HELD_MINIMUM}.get(level) or (None if state == "ready" else HELD_BUSY)
        if held is None:
            return reasons, None
        return [item for item in reasons if item["code"] != "work_pending"], held

    @staticmethod
    def _hang_reasons(work: Assessment, policy: Policy, now: datetime) -> list[dict]:
        """Return the hang reasons when the last hang wake is at least `min_minutes_between_wakes` ago."""
        last = work.record.get("cadence", {}).get("hang_at")
        spacing = timedelta(minutes=policy.hang.min_minutes_between_wakes)
        return work.hang.reasons if last is None or now - time_forms.parse(last) >= spacing else []

    @staticmethod
    def _cooling(work: Assessment, policy: Policy, now: datetime) -> bool:
        last = work.record.get("pacing", {}).get("last_wake_at")
        return last is not None and now - time_forms.parse(last) < timedelta(seconds=policy.pacing.cooldown_seconds)

    @staticmethod
    def _limited(work: Assessment, policy: Policy, now: datetime) -> bool:
        if {item["code"] for item in work.entry["reasons"]} <= set(HANG):
            return False
        recent = [item for item in work.record.get("pacing", {}).get("wakes", [])
                  if now - time_forms.parse(item) < HOUR]
        return len(recent) >= policy.pacing.max_prompts_per_hour

    # -- the send ----------------------------------------------------------------------------------------------

    def _backend_section(self, work: Assessment, reasons: list[dict]) -> list[str]:
        """Return the `Backends:` lines for a wake that encourages dispatching, else none.

        A section that cannot be read puts the degraded warning in its place (backend-capacity.md#wake-section).
        """
        capacity = self.ports.upkeep.capacity
        if capacity is None or not {item["code"] for item in reasons} & {"work_pending", "routine_duties"}:
            return []
        lines = capacity.section()
        if lines is None:
            work.entry.setdefault("warnings", []).append(
                {"code": "degraded", "subject": daemon_health.COMPONENT, "message": "backend registry unreadable"})
        return lines or []

    def _send(self, work: Assessment, captain: str, policy: Policy, now: datetime, body: dict) -> None:
        reasons = work.entry["reasons"]
        prompts = policy.pacing.prompts
        pending = next((key for key, item in body["wakes"].items()
                        if item["actor"] == captain and item["state"] == "ambiguous"), None)
        retry = pending if pending and wakes.same_reasons(body["wakes"][pending]["reasons"], reasons) else None
        reminder = noidle.reminder(body["checks"], captain, prompts.get("no_idle_violation", noidle.REMINDER))
        self._tidy(captain, now)
        restorer = self.ports.upkeep.restorer
        owed = restorer.owed(captain) if restorer else seat_restore.Restoration()
        if owed.warnings:
            work.entry.setdefault("warnings", []).extend(owed.warnings)
        backend = self._backend_section(work, reasons)
        text = wake_text.draft(reasons, work.hang.evidence, work.entry.get("warnings", []), prompts, backend)
        wording = Body(text, policy.pacing.wake_file_ttl_seconds, prompts.get("header", ""))
        report = self.ports.sender.send(captain, reasons, now, retry, reminder, wording)
        work.entry["send"] = {"outcome": report.outcome, "retryable": report.retryable, "stop": report.stop,
                              "exit_code": report.exit_code}
        if report.composed is not None:
            work.entry["send"]["wake_id"] = report.composed.id
            work.entry["delivery_form"] = report.composed.form
            if report.composed.file is not None:
                work.entry["wake_file"] = str(report.composed.file)
        if report.reason is not None:
            work.entry["send"]["reason"] = report.reason
        if report.kept:
            self.ports.sender.sweep(captain)
        if report.outcome == "sent":
            if self.ports.upkeep.restorer is not None:
                self.ports.upkeep.restorer.settle(captain)
            return self._delivered(work, captain, now, pending)
        if report.outcome in CONFIG_FATAL or (report.outcome == "refused_retryable" and report.reason == "no_profile"):
            raise ConfigFatal(f"the send to {captain} ended {report.outcome}: fix the daemon or policy configuration")
        if report.outcome == "target_missing":
            return self._missing(work, "send", captain, policy, now)
        if report.outcome == "uncertain" and report.composed is not None and pending is None:
            work.wake = (report.composed.id, wakes.open_wake({}, report.composed, captain, "captain", now))
            return self._skip(work, "not_delivered", "send_ambiguous", captain)
        detail = {"send_outcome": report.outcome, "exit_code": report.exit_code}
        return self._skip(work, "not_delivered", "send_refused", captain, detail)

    def _delivered(self, work: Assessment, captain: str, now: datetime, pending: str | None) -> None:
        at = time_forms.format_instant(now)
        work.entry.update(decision="wake", result="delivered")
        wake_id, first = work.entry["send"]["wake_id"], work.entry["reasons"][0]["code"]
        work.events.append(("review_retry", captain, {"captain": captain, "wake_id": wake_id}, None) if pending else (
            "review_wake", captain, {"captain": captain, "reason": first, "wake_id": wake_id}, None))
        escalation = self.ports.escalation
        if escalation is not None and escalation.evidence.level(captain) == "below":
            work.check = (first, wake_id, escalation.evidence.digest(captain))
        pacing = work.record.setdefault("pacing", {"last_wake_at": None, "wakes": []})
        pacing["wakes"] = [item for item in pacing["wakes"] if now - time_forms.parse(item) < HOUR] + [at]
        pacing["last_wake_at"] = at
        work.record.get("backoff", {}).pop("send", None)
        if any(item["code"] in HANG for item in work.entry["reasons"]):
            work.record.setdefault("cadence", {})["hang_at"] = at
        if any(item["code"] == "routine_duties" for item in work.entry["reasons"]):
            duties.delivered(work.record["routine_duties"], now, captain)
        if pending is not None:
            work.retired = (pending, work.entry["reasons"])
