"""The duty wake instance: scheduled duty wakes to the quartermaster and the admiral, and their no-idle ladder.

Satisfies docs/specs/agent-fleet.md#fleet-monitor-daemon (a duty wake instance has a `schedule` of duties and a
`quartermaster` or `admiral` identity; the daemon wakes the assigned role with pointers to the duties' result files;
a missing assigned role is logged as a skip and its duties are not given to the other role; a stale or missing result
file adds a `duty_missed` warning), docs/specs/agent-fleet.md#acknowledging-wakes (a duty wake is flagged when a
duty result reports a flag, a due result is missing or stale, or the tick's hang evidence shows a stalled captain;
the daemon records it in the check's `trigger_reason`, here `duty_flagged`), and
docs/specs/agent-fleet.md#escalation-ladder (a duty check has no admiral rung: miss 1 delivers a duty wake with the
reason `no_idle_violation`, miss 2, or any miss with a hung holder pane, writes an operator alert file and no card is
opened; the alert keeps the episode until an outcome ack resets the check, and a holder pane hung for one window with
no duty check opens one with the miss reason `duty` or `admiral_duty`).

The holder is woken like a captain: its pane must be listed, `ready` or `working`, with an empty and verified input
box, and not compacting. A duty wake ignores the captain pacing limits, because the duty's own due time spaces it.
A send that is not delivered is logged as `not_delivered` and tried again on the next tick; a duty wake has no
ambiguous-send record, so a send that ended `uncertain` is tried again with a new wake id. The holder must be a
herdr agent that the fleet configuration lists, so the sender can find its inbox.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from types import SimpleNamespace

from agent_fleet_lib import time_forms

from . import duty_flags, duty_schedule, noidle, wake_text
from .daemon_ports import Body, Observation, Policy, Ports
from .duty_schedule import Duty

WAKEABLE = ("ready", "working")
Save = Callable[[Callable[[dict], None], str], None]
Emit = Callable[[datetime, str, str, dict], None]


@dataclass(frozen=True)
class Group:
    """The duties one holder holds in one scope, the scope being `duty` or `admiral_duty`."""

    scope: str
    name: str
    duties: tuple[Duty, ...]


class DutyWakes:
    """Wakes the duty holders on schedule and runs their checks."""

    def __init__(self, ports: Ports, body: Callable[[], dict], save: Save, emit: Emit,
                 log: Callable[[dict], None], memory: SimpleNamespace) -> None:
        self.ports, self.body, self.save, self.emit, self.log, self.memory = ports, body, save, emit, log, memory

    def tick(self, policy: Policy, seen: Mapping[str, Observation | None], now: datetime) -> None:
        """Settle every holder's check, then wake the holders whose duties are due."""
        for group in self._groups(policy, now):
            observed = seen.get(group.name)
            window = timedelta(minutes=policy.no_idle.window_minutes)
            hung = self._hung(group, observed, now, window)
            self._settle(group, policy, hung, now, window)
            self._wake(group, policy, observed, now, window)

    def _groups(self, policy: Policy, now: datetime) -> list[Group]:
        held: dict[tuple[str, str], list[Duty]] = {}
        for duty in policy.duties.schedule:
            owner = duty_schedule.scope_of(duty, policy.duties.holders)
            if owner is None:
                self.log({"at": time_forms.format_instant(now), "captain": duty.name, "decision": "skip",
                          "result": "skipped", "reason": {"code": "role_missing", "subject": duty.name}})
            else:
                held.setdefault(owner, []).append(duty)
        return [Group(scope, name, tuple(duties)) for (scope, name), duties in held.items()]

    def _hung(self, group: Group, observed: Observation | None, now: datetime, window: timedelta) -> bool:
        """Return True when the holder's pane has been blocked or unknown, or unreadable, for one window."""
        marks = self.memory.hung
        name = noidle.key(group.name, group.scope)
        if observed is not None and observed.state not in ("blocked", "unknown"):
            marks.pop(name, None)
            return False
        return now - marks.setdefault(name, now) >= window

    @staticmethod
    def _holder(policy: Policy, name: str):
        return next(holder for holder in policy.duties.holders.values() if holder.name == name)

    # -- the check -----------------------------------------------------------------------------------------

    def _settle(self, group: Group, policy: Policy, hung: bool, now: datetime, window: timedelta) -> None:
        verdicts: list[noidle.Verdict] = []

        def change(body: dict) -> None:
            verdict = noidle.settle(body["checks"], group.name, now, window, noidle.Sight(hung=hung), group.scope)
            if hung and noidle.key(group.name, group.scope) not in body["checks"]:
                verdict = noidle.open_hung(body["checks"], group.name, window, now, group.scope)
            verdicts.append(verdict)

        self.save(change, time_forms.format_instant(now))
        for event, subject, data in verdicts[0].events:
            self.emit(now, event, subject, data)
        self._alert(group, policy, verdicts[0], now)

    def _alert(self, group: Group, policy: Policy, verdict: noidle.Verdict, now: datetime) -> None:
        alerts = self.ports.escalation.alerts if self.ports.escalation is not None else None
        record = self.body()["checks"].get(noidle.key(group.name, group.scope))
        if alerts is None or record is None or verdict.card is None:
            return
        holder, at, error = self._holder(policy, group.name), time_forms.format_instant(now), None
        if verdict.card == "open":
            error = alerts.open(holder, record["card_key"], self._text(group, record), self._kind(record))
            for key, result, cause in alerts.pushes():
                self.emit(now, "notify", key, {"key": key, "result": result, **({"cause": cause} if cause else {})})
            if error is None:
                self.save(lambda body: noidle.card_opened(body["checks"][noidle.key(group.name, group.scope)],
                                                          group.name), at)
        else:
            error = alerts.close(holder, record["card_key"], now)
            if error is None:
                self.save(lambda body: body["checks"][noidle.key(group.name, group.scope)].update(card="none"), at)
        if error is not None:
            self.log({"at": at, "captain": group.name, "decision": "error", "result": "error",
                      "warnings": [{"code": "degraded", "subject": "duty_alert", "message": error}]})

    @staticmethod
    def _kind(record: dict) -> str:
        return "duty_pane_hung" if record["trigger_reason"] in ("duty", "admiral_duty") else "duty_no_outcome"

    @staticmethod
    def _text(group: Group, record: dict) -> str:
        if record["trigger_reason"] in ("duty", "admiral_duty"):
            return (f"The pane of {group.name} was blocked or unknown before any delivered duty wake "
                    f"(miss {record['miss_count']}). Inspect it.")
        return (f"{group.name} recorded no outcome for duty wake {record['wake_ids'][-1]} "
                f"(miss {record['miss_count']}). Inspect it.")

    # -- the wake ------------------------------------------------------------------------------------------

    def _due(self, group: Group, now: datetime) -> list[Duty]:
        body = self.body()
        last = body["captains"].get(group.name, {}).get("duty_wakes", {})
        since = time_forms.parse(body["meta"]["created"])
        return [duty for duty in group.duties if duty_schedule.due(
            duty, time_forms.parse(last[duty.name]["last_wake_at"]) if duty.name in last else None, since, now)]

    def _wording(self, entry: dict, reasons: list[dict], warnings: list[dict], policy: Policy) -> Body:
        """Return the words of a duty wake: the policy's pointers and header, and the Backends section."""
        prompts = policy.pacing.prompts
        lines, found = wake_text.backends(self.ports.upkeep.capacity, reasons)
        if found:
            warnings.extend(found)
            entry["warnings"] = warnings
        text = wake_text.draft(reasons, {}, warnings, prompts, lines)
        return Body(text, policy.pacing.wake_file_ttl_seconds, prompts.get("header", ""))

    def _wake(self, group: Group, policy: Policy, observed: Observation | None, now: datetime,
              window: timedelta) -> None:
        due, checks = self._due(group, now), self.body()["checks"]
        owed = checks.get(noidle.key(group.name, group.scope), {}).get("state") == "reprompt_owed"
        entry = {"at": time_forms.format_instant(now), "captain": group.name, "decision": "skip",
                 "result": "skipped"}
        flagged = bool(due) and duty_flags.flagged(due, now, self.memory.entries)
        if group.scope == "admiral_duty" and not flagged and duty_schedule.in_quiet(policy.duties.quiet_hours, now):
            due = []
        reasons = [{"code": "no_idle_violation", "subject": group.name}] if owed else []
        reasons += [{"code": "routine_duties", "subject": duty.name} for duty in due]
        if flagged and due:
            reasons.append({"code": "duty_flagged", "subject": group.name})
        if not reasons:
            return
        warnings = [{"code": "duty_missed", "subject": duty.name, "message": f"{duty.name}: missed"}
                    for duty in due if duty_flags.missed(duty, now)]
        entry.update(reasons=reasons, **({"warnings": warnings} if warnings else {}))
        code = self._blocked(observed)
        if code is not None:
            entry["reason"] = {"code": code, "subject": group.name}
            self.log(entry)
            return
        prompts = policy.pacing.prompts
        reminder = prompts.get("no_idle_violation", noidle.REMINDER) if owed else ""
        wording = self._wording(entry, reasons, warnings, policy)
        report = self.ports.sender.send(group.name, reasons, now, None, reminder, wording)
        entry["send"] = {"outcome": report.outcome, "retryable": report.retryable, "stop": report.stop,
                         "exit_code": report.exit_code}
        if report.composed is not None:
            entry["send"]["wake_id"] = report.composed.id
        if report.outcome != "sent":
            entry.update(result="not_delivered", reason={"code": "send_refused", "subject": group.name,
                                                         "detail": {"send_outcome": report.outcome,
                                                                    "exit_code": report.exit_code}})
        else:
            entry.update(decision="wake", result="delivered")
            self._delivered(group, entry, due, flagged, now, window)
        self.log(entry)

    @staticmethod
    def _blocked(observed: Observation | None) -> str | None:
        if observed is None:
            return "captain_missing"
        if observed.state not in WAKEABLE:
            return "captain_not_wakeable"
        if observed.input == "draft":
            return "input_not_empty"
        if observed.input == "unverified":
            return "input_unverified"
        return "compacting" if observed.compacting else None

    def _delivered(self, group: Group, entry: dict, due: list[Duty], flagged: bool, now: datetime,
                   window: timedelta) -> None:
        wake_id, at = entry["send"]["wake_id"], time_forms.format_instant(now)
        first = entry["reasons"][0]["code"]
        trigger = "duty_flagged" if flagged else first

        def change(body: dict) -> None:
            record = body["captains"].setdefault(group.name, {"state": "skipped"})
            record["state"] = "delivered"
            for duty in due:
                record.setdefault("duty_wakes", {})[duty.name] = {"last_wake_at": at}
            noidle.delivered(body["checks"], group.name, noidle.Delivery(trigger, wake_id), now, window, group.scope)
            if flagged:
                body["checks"][noidle.key(group.name, group.scope)]["trigger_reason"] = "duty_flagged"

        self.save(change, at)
        self.emit(now, "review_wake", group.name, {"captain": group.name, "reason": trigger, "wake_id": wake_id})
