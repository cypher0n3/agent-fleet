"""The `notify` keys of the policy that show a note: the mode, the urgency, and the quiet hours.

Satisfies docs/specs/fleet-notifications.md#policy-and-environment (`notify.desktop` is `auto`, `on`, or `off`,
`notify.urgency` is `low`, `normal`, or `critical`, and `notify.quiet_hours` holds `start` and `end` as `HH:MM`); a key
that does not fit is `config_invalid`. The daemon and the watchdog read them through the same function.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from agent_fleet_lib.errors import FleetError

from . import daemon_policy, notifier


@dataclass(frozen=True)
class Notice:
    """The `notify` keys the watchdog reads: how a note is shown, with what urgency, and when it is held back."""

    desktop: str = "auto"
    urgency: str | None = None
    quiet_hours: tuple[str, str] | None = None


def notice_of(document: Mapping) -> Notice:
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
