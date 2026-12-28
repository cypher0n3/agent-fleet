"""The notifier's degraded conditions and the `delivery` event's data, as pure functions.

Satisfies R-FLEET-041 (one `degraded` event when an episode of a condition starts, one `recovered` event when it
ends, and none per attempt), docs/specs/fleet-notifications.md#failure (the conditions `notifier_missing`,
`notifier_failing`, and `notifier_session_unreachable`, how each starts and ends), and
docs/specs/fleet-budget.md#delivery-book (the one `delivery` event: recipient and outcome, with optional pool, alert,
and topic).

The module reads nothing: the notifier (`fleet_notify.py`) and the daemon give it what they found, and write the
events and the `degraded` map entries it returns.
"""

from __future__ import annotations

from dataclasses import dataclass

from agent_fleet_lib import closed_lists
from agent_fleet_lib.errors import UsageError

COMPONENT = "notifier"
CONDITIONS = ("notifier_failing", "notifier_missing", "notifier_session_unreachable")


@dataclass(frozen=True)
class Found:
    """What a tick or a send found: the resolved mode, the notifier command, the bus socket, and the last send."""

    mode: str
    command_exists: bool
    socket_exists: bool
    send_failed: bool = False
    sent_ok: bool = False


def conditions(found: Found) -> set[str]:
    """Return the conditions that hold now.

    Only `on` is degraded by a missing notifier or an unreachable session; `off`, and `auto` resolving to off, end
    all three. A failing send holds while the last send failed and ends with a send that succeeded.
    """
    if found.mode != "on":
        return set()
    active = set()
    if not found.command_exists:
        active.add("notifier_missing")
    if not found.socket_exists:
        active.add("notifier_session_unreachable")
    if found.command_exists and found.send_failed and not found.sent_ok:
        active.add("notifier_failing")
    return active


def reconcile(stored: dict, found: Found, now: str) -> tuple[dict, list[tuple[str, dict]]]:
    """Return the notifier's new `degraded` entries (keyed by condition) and the events to write.

    `stored` holds the entries of the component `notifier` now. A new condition writes one `degraded` event and
    an entry with `since`; a condition that no longer holds writes one `recovered` event; one that still holds
    writes nothing.
    """
    active = conditions(found)
    entries, events = {}, []
    for name in sorted(active):
        if name in stored:
            entries[name] = stored[name]
            continue
        entries[name] = {"component": COMPONENT, "condition": name, "since": now, "subject": COMPONENT,
                         "detail": name}
        events.append(("degraded", {"component": COMPONENT, "condition": name}))
    events.extend(("recovered", {"component": COMPONENT, "condition": name}) for name in sorted(set(stored) - active))
    return entries, events


def delivery_data(recipient: str, outcome: str, pool: str | None = None, alert: str | None = None,
                  topic: str | None = None) -> dict:
    """Return the `data` of one `delivery` event; the outcome is a named one or an error code."""
    if outcome not in closed_lists.ALL["recipient_outcomes"] and outcome not in closed_lists.ERROR_TABLE:
        raise UsageError(f"delivery outcome {outcome!r} is not a named outcome or an error code", subject="outcome")
    data = {"recipient": recipient, "outcome": outcome}
    data.update({key: value for key, value in (("pool", pool), ("alert", alert), ("topic", topic)) if value})
    return data
