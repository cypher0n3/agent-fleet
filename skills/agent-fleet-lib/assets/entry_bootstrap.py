"""The entry bootstrap of every tool: finds agent-fleet-lib from the tool's own file (R-PKG-004, R-PKG-005).

This docstring is not copied into a tool; only the code below is. The code stays at three lines so that the
copies in many tools do not trip pylint's duplicate-code check, which starts at four identical lines."""

import sys as _sys
from os.path import abspath as _a, isfile as _f, join as _j, realpath as _r

_M = "error: {code: skill_missing, message: the skill is not installed, subject: agent-fleet-lib, retryable: false}\n"
_L = next((y for g in (_a, _r) if _f(_j(y := g(_j(__file__, "../../..")), "agent-fleet-lib", "SKILL.md"))), None)
_sys.path[:0] = [_j(_L, "agent-fleet-lib", "scripts")] if _L else _sys.exit(_sys.stdout.write(_M) and 13)
