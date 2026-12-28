"""The `launchctl` calls of a fleet unit move, through an injected runner.

Satisfies the "Installed Units" section of docs/specs/moved-specifications.md: `launchctl print` finds a job
loaded or not, running or not, and the plist it was loaded from; `bootout` unloads a job and the move waits up to
30 seconds until it is gone; `bootstrap` loads it from a plist path. A test passes a stub runner, never a real
`launchctl`.
"""

from __future__ import annotations

import os
import re
import subprocess
import time
from collections.abc import Callable
from dataclasses import dataclass, field

from agent_fleet_lib.errors import FleetError

Runner = Callable[[list[str]], subprocess.CompletedProcess]
WAIT_SECONDS = 30.0
POLL_SECONDS = 0.5


def run_command(argv: list[str]) -> subprocess.CompletedProcess:
    """Run one `launchctl` command and return the finished process."""
    return subprocess.run(argv, capture_output=True, text=True, check=False)


@dataclass(frozen=True)
class State:
    """What `launchctl print` says of one job: loaded, running, and the plist path it was loaded from."""

    loaded: bool
    running: bool = False
    path: str | None = None


def _failure(message: str) -> FleetError:
    return FleetError("unit_move_failed", message)


@dataclass
class Launchd:
    """The user's launchd domain, a runner, and the clock the waits use."""

    run: Runner = run_command
    uid: int = field(default_factory=os.getuid)
    sleep: Callable[[float], None] = time.sleep
    monotonic: Callable[[], float] = time.monotonic

    @property
    def domain(self) -> str:
        """The launchd domain of the user, `gui/<uid>`."""
        return f"gui/{self.uid}"

    def state(self, label: str) -> State:
        """Return the state of a job: a failed `print` means it is not loaded."""
        done = self.run(["launchctl", "print", f"{self.domain}/{label}"])
        if done.returncode:
            return State(False)
        running = re.search(r"^\s*state = (.+?)\s*$", done.stdout, re.MULTILINE)
        path = re.search(r"^\s*path = (.+?)\s*$", done.stdout, re.MULTILINE)
        return State(True, bool(running) and running.group(1) == "running", path.group(1) if path else None)

    def wait(self, label: str, wanted: Callable[[State], bool], what: str) -> State:
        """Poll the job until `wanted` holds for its state, for up to the bound; return that state."""
        deadline = self.monotonic() + WAIT_SECONDS
        while True:
            state = self.state(label)
            if wanted(state):
                return state
            if self.monotonic() >= deadline:
                raise _failure(f"{label} did not {what} within {WAIT_SECONDS:g} seconds")
            self.sleep(POLL_SECONDS)

    def unload(self, label: str) -> None:
        """Unload a job with `bootout` and wait until `print` no longer finds it."""
        self.run(["launchctl", "bootout", f"{self.domain}/{label}"])
        self.wait(label, lambda state: not state.loaded, "unload")

    def load(self, label: str, plist: str, running: bool) -> None:
        """Load a job from its plist with `bootstrap` and check it reports that plist, running when it was."""
        done = self.run(["launchctl", "bootstrap", self.domain, plist])
        if done.returncode:
            raise _failure(f"launchctl bootstrap of {label} from {plist} failed: "
                           f"{(done.stderr or done.stdout).strip() or 'status ' + str(done.returncode)}")
        self.wait(label, lambda state: state.loaded and state.path == plist and (state.running or not running),
                  f"load from {plist}")
