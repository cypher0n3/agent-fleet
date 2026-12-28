"""Render the launchd templates of every scheduled tool and the daemon; systemd units name the fleet `%i`.

Satisfies docs/specs/agent-fleet.md#outside-watchdog (the renderer replaces the placeholders `__FLEET__`, `__HOME__`,
and `__XDG_STATE_HOME__` and refuses a bad fleet name or an unknown tool; launchd templates call Python through
`/usr/bin/env`, declare a PATH with both Homebrew locations, put stdout and stderr under the fleet's state folder, run
at load, and use `KeepAlive` only for the daemon, whose template runs `--launchd` with `KeepAlive.SuccessfulExit=false`
and `ThrottleInterval=30`; the placeholders are rendered from the shell's HOME, the fleet, and the XDG state folder and
never expanded by launchd; the systemd units pass `--fleet %i` and name no folder in the fleet's configuration),
docs/specs/fleet-notifications.md#policy-and-environment (the daemon and watchdog units set the session bus address),
docs/specs/fleet-budget.md#timers-and-setup (templates for `watch` every five minutes and `check-in` every hour), and
docs/specs/agent-fleet.md#tooling-placement (the hygiene count runs from an hourly timer, writing its result file under
`quartermaster` in the state folder, and the seat watch from a timer every 30 minutes, matching its 30-minute lease).

No tool installs or enables a unit: the agent renders a template, shows the operator the result, and installs it when
the operator chooses.
"""

from __future__ import annotations

import re
from pathlib import Path

from agent_fleet_lib.errors import UsageError

UNITS = Path(__file__).resolve().parents[2] / "assets" / "units"
TEMPLATES = {
    "daemon": ("fleet-monitor@.service", "fleet-monitor.plist.template"),
    "watchdog": ("fleet-monitor-watchdog@.service", "fleet-monitor-watchdog@.timer",
                 "fleet-monitor-watchdog.plist.template"),
    "watch": ("quartermaster-budget-watch@.service", "quartermaster-budget-watch@.timer",
              "fleet-budget-watch.plist.template"),
    "check-in": ("quartermaster-budget-check-in@.service", "quartermaster-budget-check-in@.timer",
                 "fleet-budget-check-in.plist.template"),
    "hygiene": ("quartermaster-hygiene@.service", "quartermaster-hygiene@.timer",
                "quartermaster-hygiene.plist.template"),
    "seat-watch": ("fleet-seat-watch@.service", "fleet-seat-watch@.timer", "fleet-seat-watch.plist.template")}
TOOLS = tuple(TEMPLATES)
PLACEHOLDERS = ("__FLEET__", "__HOME__", "__XDG_STATE_HOME__")
_FLEET = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}")


def _known(tool: str) -> tuple[str, ...]:
    if tool not in TEMPLATES:
        raise UsageError(f"{tool!r} is not a unit tool: use one of {', '.join(TOOLS)}", subject="tool")
    return TEMPLATES[tool]


def systemd_files(tool: str) -> tuple[str, ...]:
    """Return the file names of the systemd units of a tool: its service, and its timer unless it has none."""
    return _known(tool)[:-1]


def render_plist(tool: str, fleet: str, home: str, state: str) -> str:
    """Return the launchd plist of a tool for a fleet, with every placeholder filled; a bad value is refused."""
    template = _known(tool)[-1]
    if not _FLEET.fullmatch(fleet):
        raise UsageError(f"{fleet!r} is not a fleet name", subject="fleet")
    text = (UNITS / template).read_text(encoding="utf-8")
    for placeholder, value in zip(PLACEHOLDERS, (fleet, home, state)):
        text = text.replace(placeholder, value)
    return text
