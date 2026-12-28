"""The policy values the outside watchdog reads: tick, grace, operator inbox, outcome window, and first captain.

Satisfies docs/specs/agent-fleet.md#outside-watchdog (`tick_seconds`, `watchdog_startup_grace_seconds` defaulting to
two `tick_seconds`, `operator_inbox` else `quartermaster.operator_inbox`, the first captain in policy order for the
fallback card; a bad policy is `integrity_failure`, exit 16) and docs/specs/agent-fleet.md#escalation-ladder
(`no_idle.outcome_window_minutes`, default 10, the window for the herdr alert). The policy tool validates the whole
file; this reads only these keys.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from agent_fleet_lib.errors import FleetError

from . import daemon_policy, notifier, real_ports
from .daemon_ports import Policy

DEFAULT_OUTCOME_MINUTES = 10


@dataclass(frozen=True)
class Notice:
    """The `notify` keys the watchdog reads: how a note is shown, with what urgency, and when it is held back."""

    desktop: str = "auto"
    urgency: str | None = None
    quiet_hours: tuple[str, str] | None = None


@dataclass(frozen=True)
class Values:
    """What the watchdog reads from the policy."""

    tick_seconds: int
    grace_seconds: int
    window_seconds: int
    operator_inbox: Path | None
    captain: str | None
    work_areas: Mapping[str, str]
    notice: Notice = Notice()


def _whole(source: object, keys: tuple[str, ...], minimum: int, default: int) -> int:
    value = daemon_policy.lookup(source, keys)
    if value is None:
        return default
    if not isinstance(value, int) or isinstance(value, bool) or value < minimum:
        raise FleetError("config_invalid", f"{'.'.join(keys)} must be a whole number of at least {minimum}",
                         subject=".".join(keys))
    return value


def _inbox(document: Mapping) -> Path | None:
    for name in ("operator_inbox", "quartermaster.operator_inbox"):
        value = daemon_policy.lookup(document, tuple(name.split(".")))
        if value is None:
            continue
        if not isinstance(value, str) or not Path(value).is_absolute():
            raise FleetError("config_invalid", f"{name} must be an absolute path", subject=name)
        return Path(value)
    return None


def _notice(document: Mapping) -> Notice:
    """Return the `notify` keys the watchdog reads, each checked."""
    node = daemon_policy.lookup(document, ("notify",))
    if node is None:
        return Notice()
    if not isinstance(node, dict):
        raise FleetError("config_invalid", "notify must be a mapping", subject="notify")
    desktop, urgency, window = node.get("desktop", "auto"), node.get("urgency"), node.get("quiet_hours")
    if desktop not in notifier.DESKTOP_MODES:
        raise FleetError("config_invalid", f"notify.desktop must be one of {', '.join(notifier.DESKTOP_MODES)}",
                         subject="notify.desktop")
    if urgency is not None and urgency not in ("low", "normal", "critical"):
        raise FleetError("config_invalid", "notify.urgency must be low, normal, or critical", subject="notify.urgency")
    if window is not None and not (isinstance(window, dict) and isinstance(window.get("start"), str)
                                   and isinstance(window.get("end"), str)):
        raise FleetError("config_invalid", "notify.quiet_hours needs a start and an end as HH:MM",
                         subject="notify.quiet_hours")
    return Notice(desktop, urgency, None if window is None else (window["start"], window["end"]))


def read(environ: Mapping[str, str], fleet: str) -> Values:
    """Return the watchdog's policy values of `fleet`; a missing or invalid policy is `config_invalid`."""
    document = real_ports.policy_document(environ, fleet)
    tick = _whole(document, ("tick_seconds",), 1, Policy().tick_seconds)
    captains = real_ports.captains_of(document)
    return Values(tick, _whole(document, ("watchdog_startup_grace_seconds",), 0, 2 * tick),
                  60 * _whole(document, ("no_idle", "outcome_window_minutes"), 1, DEFAULT_OUTCOME_MINUTES),
                  _inbox(document), captains[0]["name"] if captains else None, real_ports.work_areas(document),
                  _notice(document))
