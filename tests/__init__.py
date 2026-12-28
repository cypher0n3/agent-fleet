"""Tests of the agent-fleet suite; importing the package puts the shared scripts on the module search path."""

import os
import sys
import time
from pathlib import Path

SKILLS = Path(__file__).resolve().parents[1] / "skills"
LIB_SCRIPTS = SKILLS / "agent-fleet-lib" / "scripts"
sys.path[:0] = [str(LIB_SCRIPTS), str(SKILLS / "task-management" / "scripts"), str(SKILLS / "work-log" / "scripts")]

# The expected times in the tests are written in this zone, so pin it for every host.
os.environ["TZ"] = "America/New_York"
time.tzset()
