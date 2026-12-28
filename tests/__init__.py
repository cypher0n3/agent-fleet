"""Tests of the agent-fleet suite; importing the package puts the shared scripts on the module search path."""

import sys
from pathlib import Path

LIB_SCRIPTS = Path(__file__).resolve().parents[1] / "skills" / "agent-fleet-lib" / "scripts"
sys.path.insert(0, str(LIB_SCRIPTS))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills" / "task-management" / "scripts"))
