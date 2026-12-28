"""What the platform scheduler says about the daemon, asked read-only and never acted on.

Satisfies docs/specs/agent-fleet.md#outside-watchdog (Linux asks `systemctl --user is-enabled` and `is-active`;
macOS asks `launchctl print gui/<uid>/fleet-monitor.<fleet>`, where only an outer state of `running` means running,
a missing job is heartbeat-only with a note, and a failed query or malformed answer is unknown and never down;
Windows and any system with no supported query are heartbeat-only and say so; the daemon's age comes from
`systemctl --user show -p MainPID --value` or the outer `pid` of the launchctl answer, and `ps -o etime= -p <pid>`),
R-FLEET-061 and R-FLEET-123. Nothing here starts, restarts, stops, or signals anything.
"""

from __future__ import annotations

import re
import subprocess
from collections.abc import Callable
from dataclasses import dataclass

TIMEOUT_SECONDS = 10
Query = Callable[[list[str]], tuple[int, str] | None]
ENABLED = ("enabled", "enabled-runtime")
NOT_ENABLED = ("disabled", "masked", "masked-runtime", "static", "indirect", "linked", "linked-runtime", "generated",
               "transient", "alias", "not-found")
NOT_RUNNING = ("inactive", "failed", "activating", "deactivating", "reloading", "maintenance")
LAUNCHD_STATE = re.compile(r"^\tstate = (.+?)\s*$", re.MULTILINE)
LAUNCHD_PID = re.compile(r"^\tpid = (\d+)$", re.MULTILINE)
ELAPSED = re.compile(r"^(?:(?:(\d+)-)?(\d+):)?(\d+):(\d+)$")


@dataclass(frozen=True)
class Unit:
    """What is known of the daemon's job: `enabled` and `running` are None when the platform could not say."""

    platform: str
    enabled: bool | None = None
    running: bool | None = None
    age_seconds: int | None = None
    note: str | None = None

    @property
    def down(self) -> bool:
        """Whether the daemon is enabled but not running, which is stale at once."""
        return self.enabled is True and self.running is False


def system_query(argv: list[str]) -> tuple[int, str] | None:
    """Run a read-only command with a short timeout; return its status and output, or None when it cannot run."""
    try:
        done = subprocess.run(argv, capture_output=True, text=True, check=False, timeout=TIMEOUT_SECONDS)
    except (OSError, subprocess.SubprocessError):
        return None
    return done.returncode, done.stdout


def elapsed_seconds(text: str) -> int | None:
    """Return the seconds of a `ps -o etime=` value, `[[dd-]hh:]mm:ss`, or None when it is not that form."""
    found = ELAPSED.match(text.strip())
    if found is None:
        return None
    days, hours, minutes, seconds = (int(part or 0) for part in found.groups())
    return ((days * 24 + hours) * 60 + minutes) * 60 + seconds


def age_of(query: Query, pid: int) -> int | None:
    """Return how long process `pid` has run, or None when it is not known."""
    answer = query(["ps", "-o", "etime=", "-p", str(pid)]) if pid > 0 else None
    return elapsed_seconds(answer[1]) if answer is not None and not answer[0] else None


def systemd(query: Query, fleet: str) -> Unit:
    """Ask the user's systemd about `fleet-monitor@<fleet>.service`."""
    unit = f"fleet-monitor@{fleet}.service"
    enabled = query(["systemctl", "--user", "is-enabled", unit])
    active = query(["systemctl", "--user", "is-active", unit])
    word = enabled[1].strip() if enabled is not None else ""
    state = active[1].strip() if active is not None else ""
    known_enabled = word in ENABLED or word in NOT_ENABLED
    known_active = state == "active" or state in NOT_RUNNING
    if not (known_enabled or known_active):
        return Unit("linux", note="systemd did not answer, so only the heartbeat is checked")
    running = state == "active" if known_active else None
    age = None
    if running:
        shown = query(["systemctl", "--user", "show", "-p", "MainPID", "--value", unit])
        digits = shown[1].strip() if shown is not None and not shown[0] else ""
        age = age_of(query, int(digits)) if digits.isdigit() else None
    return Unit("linux", enabled=word in ENABLED if known_enabled else None, running=running, age_seconds=age)


def launchd(query: Query, fleet: str, uid: int) -> Unit:
    """Ask launchd about the job `fleet-monitor.<fleet>` of the user's GUI domain."""
    answer = query(["launchctl", "print", f"gui/{uid}/fleet-monitor.{fleet}"])
    if answer is None:
        return Unit("macos", note="launchctl did not answer, so only the heartbeat is checked")
    status, out = answer
    if status:
        missing = "could not find service" in out.lower()
        return Unit("macos", note="the daemon's job is not loaded, so only the heartbeat is checked" if missing
                    else "launchctl failed, so the daemon's state is unknown and only the heartbeat is checked")
    state = LAUNCHD_STATE.search(out)
    if state is None:
        return Unit("macos", note="launchctl gave no service state, so only the heartbeat is checked")
    pid = LAUNCHD_PID.search(out)
    running = state.group(1) == "running"
    return Unit("macos", enabled=True, running=running,
                age_seconds=age_of(query, int(pid.group(1))) if running and pid else None)


def ask(platform: str, query: Query, fleet: str, uid: int) -> Unit:
    """Return what the platform says of the daemon's job; an unsupported platform is heartbeat-only and says so."""
    if platform.startswith("linux"):
        return systemd(query, fleet)
    if platform == "darwin":
        return launchd(query, fleet, uid)
    return Unit(platform, note="this platform has no daemon query, so only the heartbeat is checked and the "
                               "daemon-down check is skipped")
