"""Tests of the agent-fleet skill; importing the package puts its scripts on the module search path."""

import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[2] / "skills" / "agent-fleet" / "scripts"
sys.path.insert(0, str(SCRIPTS))
