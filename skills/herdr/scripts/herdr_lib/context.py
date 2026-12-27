"""What one run depends on: the environment, the clock, the herdr runner, and the fleet configuration.

Satisfies R-IMPL-005 (a test hands in a fake herdr runner, a fixed clock, and no sleep), R-FLEET-070 and R-FLEET-218
(the work root, the one selected configuration, and the fleet name, all read through `fleet_config`), R-CONF-001
(`HERDR_SEND_STATE_DIR`, else `$XDG_STATE_HOME/herdr-send`).
"""

from __future__ import annotations

import random
import subprocess
import sys
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import TextIO

from agent_fleet_lib import fleet_config
from agent_fleet_lib.errors import FleetError

from .runner import HerdrRunner

STATE_VARIABLE = "HERDR_SEND_STATE_DIR"
STATE_FOLDER = "herdr-send"
TOOL = Path(__file__).resolve().parents[1] / "herdr_send.py"


def state_root(environ: Mapping[str, str]) -> Path:
    """Return the folder of saved messages: `HERDR_SEND_STATE_DIR`, else `$XDG_STATE_HOME/herdr-send`, with the usual
    fallback to `~/.local/state`; a blank variable is read as unset."""
    named = environ.get(STATE_VARIABLE, "").strip()
    if named:
        return Path(named)
    base = environ.get("XDG_STATE_HOME", "").strip()
    home = environ.get("HOME", "").strip()
    return (Path(base) if base else Path(home or Path.home()) / ".local" / "state") / STATE_FOLDER


def spawn_detached(argv: list[str], log_file: Path) -> subprocess.Popen:
    """Start `argv` in a new session so it outlives the caller; its standard output is dropped and its standard
    error appended to `log_file`."""
    log_file.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with open(log_file, "ab") as errors:
        return subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=errors,
                                start_new_session=True)


@dataclass
class Inputs:
    """What a run reads: the environment, the working folder, herdr, standard input, and the selection flags."""

    environ: Mapping[str, str]
    cwd: Path
    runner: HerdrRunner
    stdin: TextIO = field(default_factory=lambda: sys.stdin)
    config_flag: str | None = None
    fleet_flag: str | None = None


@dataclass
class Hooks(Inputs):
    """What a run does to the outside world; tests replace the clock, the sleep, and the spawner."""

    clock: Callable[[], float] = time.time
    sleep: Callable[[float], None] = time.sleep
    rng: random.Random = field(default_factory=random.SystemRandom)
    spawn: Callable[[list[str], Path], object] = spawn_detached


@dataclass
class Context(Hooks):
    """One run's inputs and hooks, with the notes it collects and the configuration it loads once."""

    notes: list[dict] = field(default_factory=list)
    _config: fleet_config.FleetConfig | None = field(default=None, init=False, repr=False)
    _loaded: bool = field(default=False, init=False, repr=False)

    @property
    def state_dir(self) -> Path:
        """The folder of saved messages."""
        return state_root(self.environ)

    @property
    def own_pane(self) -> str | None:
        """The caller's pane, from `HERDR_PANE_ID`."""
        return self.environ.get("HERDR_PANE_ID") or None

    def config(self) -> fleet_config.FleetConfig | None:
        """Return the selected fleet configuration, or None when no work root exists above the working directory.

        Any other failure to find or read the configuration is raised as it is.
        """
        if not self._loaded:
            try:
                self._config = fleet_config.load(self.config_flag, self.environ, self.cwd, self.fleet_flag)
            except FleetError as error:
                if error.code != "work_root_not_found":
                    raise
            self._loaded = True
        return self._config

    def interpreter(self) -> list[str]:
        """Return the command that starts this tool again, for the background deliverer."""
        return [sys.executable, str(TOOL)]
