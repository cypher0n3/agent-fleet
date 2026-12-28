"""What the setup check asks of the host: run a read-only command with a time limit, find a command on the path.

Satisfies R-SETUP-001 (the check reads and changes nothing here), R-SETUP-002, and the fixed 30 second limit on
`herdr agent list`. Both lookups are seams: a test replaces them, since the check must not depend on the host.
"""

from __future__ import annotations

import platform
import shutil
import subprocess
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import datetime

HERDR_LIMIT = 30.0
QUERY_LIMIT = 10.0


@dataclass(frozen=True)
class Outcome:
    """What a command did: its exit status (None when it did not run or did not finish) and its output."""

    status: int | None
    output: str = ""

    @property
    def ok(self) -> bool:
        """Whether the command ran and exited 0."""
        return self.status in (0,)


Runner = Callable[[list[str], float, Mapping[str, str]], Outcome]


def run(argv: list[str], limit: float, environ: Mapping[str, str]) -> Outcome:
    """Run `argv` without a shell, with no input, and stop it after `limit` seconds."""
    try:
        done = subprocess.run(argv, capture_output=True, text=True, check=False, timeout=limit,
                              stdin=subprocess.DEVNULL, env=dict(environ))
    except subprocess.TimeoutExpired:
        return Outcome(None, f"did not finish within {limit:g} seconds")
    except OSError as error:
        return Outcome(None, str(error))
    return Outcome(done.returncode, done.stdout + done.stderr)


def find(command: str, environ: Mapping[str, str]) -> str | None:
    """Return the path of `command` on the PATH of `environ`, or None."""
    return shutil.which(command, path=environ.get("PATH"))


@dataclass(frozen=True)
class Host:
    """The host seams of one check: the command runner, the path lookup, the system name, and the clock."""

    runner: Runner = run
    finder: Callable[[str, Mapping[str, str]], str | None] = find
    system: Callable[[], str] = field(default=platform.system)
    clock: Callable[[], datetime] = field(default=lambda: datetime.now().astimezone())
