"""The entry bootstrap of every tool: finds agent-fleet-lib from the tool's own file (R-PKG-004, R-PKG-005).

This docstring is not copied into a tool; only the code below is. When the library is found, every other error
is reported by the library's own loader (R-PKG-007); the one error this code reports itself is the library
being missing, as a hand-written error record."""

import sys
from pathlib import Path

_MISSING_RECORD = (
    "error:\n"
    "  code: skill_missing\n"
    "  message: agent-fleet-lib is not installed; install the agent-fleet skills with dotagents"
    " (see the agent-fleet README)\n"
    "  subject: agent-fleet-lib\n"
    "  retryable: false\n"
)
_SKILLS_ROOTS = (Path(__file__).absolute().parents[2], Path(__file__).resolve().parents[2])
_LIB_FOLDERS = [root / "agent-fleet-lib" for root in _SKILLS_ROOTS if (root / "agent-fleet-lib" / "SKILL.md").is_file()]
if not _LIB_FOLDERS:
    sys.stdout.write(_MISSING_RECORD)
    raise SystemExit(13)
sys.path.insert(0, str(_LIB_FOLDERS[0] / "scripts"))
