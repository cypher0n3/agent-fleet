"""The command line of `fleet_monitor_watchdog.py`: one check of a fleet's daemon, run by the platform scheduler.

Satisfies R-FLEET-061 and docs/specs/agent-fleet.md#outside-watchdog (each run reads `state.yaml` and the policy
read-only, asks the platform whether the daemon is enabled or running, and opens or closes one alert per episode:
`daemon-stale:<fleet>` and `herdr-unreachable:<fleet>`; the end of a stale episode writes one `recovered` event and
every opened or closed alert sends one notification; exit `0` when healthy, `1` with the open alerts in the document,
`usage_error` (2) on a bad fleet name, and `integrity_failure` (16) on a bad policy; it never starts, restarts, stops,
or signals the daemon or herdr), docs/specs/fleet-notifications.md#triggers, and docs/specs/cli-tolerance.md.

The default `Process.notify` shows a desktop note through the notifier module with the policy's `notify.desktop` and
`notify.urgency`; a test gives its own. A `recovered` note is left out in `notify.quiet_hours`, and an alert's note is
not (docs/specs/fleet-notifications.md). The herdr alert's recovery needs no event here, since the daemon writes
its own `recovered` event for the condition `herdr_unreachable` when its herdr calls succeed again.
"""

from __future__ import annotations

import os
import sys
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import TextIO

from agent_fleet_lib import time_forms, tolerant_cli
from agent_fleet_lib.errors import FleetError, UsageError
from agent_fleet_lib.input_repair import CommandSpec, Field
from agent_fleet_lib.skill_loader import require_skill
from agent_fleet_lib.tolerant_cli import Cli, Command

from . import (budget_policy, cli_run, daemon_health, event_writer, monitor_state, notifier, state_paths,
               watchdog_checks, watchdog_policy, watchdog_scheduler)
from .escalation_ports import DecisionCards
from .real_ports import policy_document, work_areas
from .watchdog_alerts import Alerts, CardAlerts, InboxAlerts

Notified = tuple[str, str | None, str | None]
ACTOR = "fleet-monitor-watchdog"
STALE_KEY, HERDR_KEY = "daemon-stale", "herdr-unreachable"
HERDR_CONDITION = daemon_health.key("herdr_unreachable")
CLI = Cli((Command(CommandSpec("", (Field("fleet"), Field("config")), {"fleet_name": "fleet"}, changes=True),
                   summary="Check one fleet's daemon from outside it and raise or close its alerts"),))


def make_alerts(environ: Mapping[str, str], fleet: str, values: watchdog_policy.Values,
                tool_file: str | None = None) -> Alerts:
    """Return the alerts of `fleet`: the operator inbox when the policy names one, else the first captain's card.

    The decision log skill is found from `tool_file`, which is the running tool when none is given.
    """
    if values.operator_inbox is not None:
        return InboxAlerts(values.operator_inbox, fleet)
    if values.captain is None:
        raise FleetError("config_invalid", "the policy names no operator inbox and no captain for the fallback card",
                         subject="operator_inbox")
    script = require_skill("decision-log", tool_file) / "decision_log.py"
    return CardAlerts(DecisionCards(script, environ, fleet, work_areas(policy_document(environ, fleet))),
                      values.captain)


def desktop_notice(environ: Mapping[str, str], values: watchdog_policy.Values) -> Callable[[str, str], Notified]:
    """Return the function that shows one note through the notifier module, in the policy's mode and urgency.

    It returns the result (`sent`, `failed`, or `skipped`), the cause code, and the detail text of the send.
    """
    host = notifier.real_host(environ)

    def notice(title: str, body: str) -> Notified:
        outcome = notifier.send(host, values.notice.desktop, title, body, values.notice.urgency)
        return outcome.result, outcome.cause, outcome.detail

    return notice


@dataclass
class Process(cli_run.Process):
    """What the run reads from the process, and how the platform is asked and the alerts and notices are made."""

    query: watchdog_scheduler.Query = watchdog_scheduler.system_query
    platform: str = sys.platform
    uid: int = os.getuid() if hasattr(os, "getuid") else 0
    alerts: Callable[[Mapping[str, str], str, watchdog_policy.Values], Alerts] = make_alerts
    notify: Callable[[str, str], Notified | None] | None = None


def observe(process: Process, fleet: str, values: watchdog_policy.Values, now: datetime) -> watchdog_checks.Facts:
    """Read the state file and ask the platform; an absent or unreadable state is a run with no heartbeat."""
    unit = watchdog_scheduler.ask(process.platform, process.query, fleet, process.uid)
    limits = watchdog_checks.Limits(values.grace_seconds, values.window_seconds)
    try:
        body = monitor_state.load(state_paths.state_file(process.environ, fleet))
    except FleetError:
        return watchdog_checks.Facts(False, False, None, unit, limits, None)
    beat, down = body.get("heartbeat"), body["degraded"].get(HERDR_CONDITION)
    return watchdog_checks.Facts(
        True, beat is not None, daemon_health.stale_age(body, now, values.tick_seconds), unit, limits,
        None if down is None else int((now - time_forms.parse(down["since"])).total_seconds()),
        None if beat is None else int((now - time_forms.parse(beat["at"])).total_seconds()))


def _text(fleet: str, episode: str, facts: watchdog_checks.Facts) -> str:
    unit = facts.unit
    heartbeat = "none, or unreadable" if facts.age_seconds is None else f"{facts.age_seconds} seconds old"
    where = f"Platform ({unit.platform}): enabled={unit.enabled}, running={unit.running}."
    if episode == "herdr_unreachable":
        return (f"The herdr server has been unreachable to fleet {fleet}'s daemon for {facts.herdr_seconds} seconds.\n"
                f"{where}\nCheck that herdr is running; the daemon keeps trying and closes nothing itself.\n")
    return (f"The fleet-monitor daemon of fleet {fleet} looks stale ({episode}).\nHeartbeat: {heartbeat}.\n{where}\n"
            f"Inspect the daemon and restart it; the watchdog never restarts it.\n")


def _recovered(process: Process, fleet: str, now: datetime) -> None:
    event_writer.record(process.environ, fleet, now, ("recovered", "fleet-monitor", f"{ACTOR}@{fleet}"),
                        {"component": "fleet-monitor", "condition": "heartbeat"})


def _noted(process: Process, fleet: str, now: datetime, key: str, sent: Notified | None) -> dict | None:
    """Write the `notify` event of a note that was shown; return a problem record when the notifier failed."""
    if sent is None:
        return None
    result, cause, detail = sent
    event_writer.record(process.environ, fleet, now, ("notify", key, f"{ACTOR}@{fleet}"),
                        {"key": key, "result": result, **({"cause": cause} if cause else {})}, detail)
    return {"key": key, "error": detail or cause or result} if result == "failed" else None


def check(process: Process, fleet: str, values: watchdog_policy.Values, now: datetime) -> dict:
    """Run one check and return its report: the facts, the verdict, the open alerts, and any alert that failed."""
    facts = observe(process, fleet, values, now)
    verdict = watchdog_checks.judge(facts)
    alerts, problems, open_alerts = process.alerts(process.environ, fleet, values), [], []
    notify = process.notify or desktop_notice(process.environ, values)

    def show(key: str, title: str, body: str) -> None:
        problem = _noted(process, fleet, now, key, notify(title, body))
        if problem:
            problems.append(problem)

    quiet = budget_policy.in_quiet_hours(values.notice.quiet_hours, now.astimezone().strftime("%H:%M"))
    keys = {"stale": f"{STALE_KEY}:{fleet}", "herdr": f"{HERDR_KEY}:{fleet}"}
    for name, episode in (("stale", verdict.stale), ("herdr", "herdr_unreachable" if verdict.herdr else None)):
        if episode is None:
            continue
        open_alerts.append({"key": keys[name], "class": episode})
        created, error = alerts.open(keys[name], episode, _text(fleet, episode, facts), now)
        if error:
            problems.append({"key": keys[name], "error": error})
        elif created:
            show(keys[name], f"{fleet}: {episode.replace('_', ' ')}", _text(fleet, episode, facts))
    if verdict.fresh and verdict.stale is None and alerts.close(keys["stale"], now):
        _recovered(process, fleet, now)
        if not quiet:
            show(keys["stale"], f"{fleet}: daemon recovered", "The fleet-monitor daemon's heartbeat is fresh again.")
    if facts.readable and facts.herdr_seconds is None and alerts.close(keys["herdr"], now):
        if not quiet:
            show(keys["herdr"], f"{fleet}: herdr reachable", "The daemon reaches the herdr server again.")
    report = {"fleet": fleet, "checked_at": time_forms.format_instant(now), "heartbeat_age_seconds": facts.age_seconds,
              "tick_seconds": values.tick_seconds, "platform": facts.unit.platform, "enabled": facts.unit.enabled,
              "running": facts.unit.running, "stale": verdict.stale is not None, "alerts": open_alerts}
    for name, value in (("startup_grace", verdict.grace), ("notes", verdict.notes),
                        ("damaged_alerts", alerts.damaged()), ("problems", problems)):
        if value:
            report[name] = value
    return report


def handle(operation: tolerant_cli.Parsed, process: cli_run.Process, shared: list[dict]) -> cli_run.Handled:
    """Run one check of the resolved fleet; open alerts or a failed alert make the status `general_error`."""
    assert isinstance(process, Process)
    notes = [*shared, *operation.notes]
    try:
        fleet = state_paths.resolve_fleet(operation.arguments.get("fleet"), process.environ, process.cwd,
                                          operation.arguments.get("config"), notes)
    except FleetError as error:
        if error.code != "identity_invalid":
            raise
        raise UsageError(str(error), subject="fleet") from error
    report = check(process, fleet, watchdog_policy.read(process.environ, fleet), process.clock())
    document = {"watchdog": report, **({"notes": notes} if notes else {})}
    return ({**document, "exit": "general_error"} if report["alerts"] or report.get("problems") else document), []


def main(argv: list[str] | None = None, stdout: TextIO | None = None, stderr: TextIO | None = None,
         process: Process | None = None) -> int:
    """Run the command line and return the exit status; every failure is an error record on standard output."""
    return cli_run.main(CLI, handle, argv, stdout, stderr, process or Process())
