"""Start the unit-move helper detached, for the mover that hands its own launchd job over.

Satisfies the "Installed Units" section of docs/specs/moved-specifications.md: the helper starts in a new
session so it outlives the mover, and a thread waits for it so it never lingers as a zombie.
"""

from __future__ import annotations

import subprocess
import threading
from collections.abc import Callable
from pathlib import Path

HELPER = Path(__file__).resolve().parents[1] / "fleet_unit_move.py"


def start(python: str, fleet: str, label: str, popen: Callable = subprocess.Popen,
          helper: Path = HELPER) -> threading.Thread:
    """Start `fleet_unit_move.py --fleet FLEET --label LABEL` in a new session; return the thread that reaps it."""
    process = popen([python, str(helper), "--fleet", fleet, "--label", label], start_new_session=True,
                    stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    reaper = threading.Thread(target=process.wait, daemon=True)
    reaper.start()
    return reaper
