"""The decision-log tool: one YAML log of lettered cards (see SKILL.md and docs/specs/decision-log.md)."""
import importlib
# BEGIN agent-fleet entry bootstrap (generated from agent-fleet-lib/assets/entry_bootstrap.py; do not edit)
import sys as _sys
from os.path import abspath as _a, isfile as _f, join as _j, realpath as _r

_M = "error: {code: skill_missing, message: the skill is not installed, subject: agent-fleet-lib, retryable: false}\n"
_L = next((y for g in (_a, _r) if _f(_j(y := g(_j(__file__, "../../..")), "agent-fleet-lib", "SKILL.md"))), None)
_sys.path[:0] = [_j(_L, "agent-fleet-lib", "scripts")] if _L else _sys.exit(_sys.stdout.write(_M) and 13)
# END agent-fleet entry bootstrap


def main() -> int:
    """Run the command line once the shared skill is on the module search path."""
    return importlib.import_module("decision_log_lib.cli").main(_sys.argv[1:])


if __name__ == "__main__":
    _sys.exit(main())
