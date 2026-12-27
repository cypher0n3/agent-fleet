"""Tests of the decision-log skill; importing the package puts its scripts on the module search path."""

import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[2] / "skills" / "decision-log" / "scripts"
sys.path.insert(0, str(SCRIPTS))
