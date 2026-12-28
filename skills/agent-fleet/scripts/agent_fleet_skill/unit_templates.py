"""Render the launchd templates of the budget timers; the systemd units are static and take the fleet as `%i`.

Satisfies docs/specs/fleet-budget.md#timers-and-setup (templates for `watch` every five minutes and `check-in` every
hour) and docs/specs/agent-fleet.md#outside-watchdog (launchd templates call Python through `/usr/bin/env`, declare a
PATH with both Homebrew locations, put stdout and stderr under the fleet's state folder, run at load, never use
`KeepAlive`, and hold placeholders that are rendered from the shell's HOME, the fleet, and the XDG state folder and
never expanded by launchd; the systemd units pass `--fleet %i` and name no folder in the fleet's configuration).
"""

from __future__ import annotations

import re
from pathlib import Path

from agent_fleet_lib.errors import UsageError

UNITS = Path(__file__).resolve().parents[2] / "assets" / "units"
TOOLS = ("watch", "check-in")
PLACEHOLDERS = ("__FLEET__", "__HOME__", "__XDG_STATE_HOME__")
_FLEET = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}")


def systemd_files(tool: str) -> tuple[str, str]:
    """Return the file names of the service and the timer of a tool."""
    base = f"quartermaster-budget-{tool}@"
    return f"{base}.service", f"{base}.timer"


def render_plist(tool: str, fleet: str, home: str, state: str) -> str:
    """Return the launchd plist of a tool for a fleet, with every placeholder filled; a bad value is refused."""
    if tool not in TOOLS:
        raise UsageError(f"{tool!r} is not a budget timer: use one of {', '.join(TOOLS)}", subject="tool")
    if not _FLEET.fullmatch(fleet):
        raise UsageError(f"{fleet!r} is not a fleet name", subject="fleet")
    text = (UNITS / f"fleet-budget-{tool}.plist.template").read_text(encoding="utf-8")
    for placeholder, value in zip(PLACEHOLDERS, (fleet, home, state)):
        text = text.replace(placeholder, value)
    return text
