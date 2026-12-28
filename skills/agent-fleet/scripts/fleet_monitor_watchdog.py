"""The fleet-monitor-watchdog tool: check the daemon from outside it (docs/specs/agent-fleet.md#outside-watchdog)."""
import importlib
# BEGIN agent-fleet entry bootstrap (generated from agent-fleet-lib/assets/entry_bootstrap.py; do not edit)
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
# END agent-fleet entry bootstrap


def main() -> int:
    """Run the command line once the shared skill is on the module search path."""
    return importlib.import_module("agent_fleet_skill.fleet_monitor_watchdog_cli").main(sys.argv[1:])


if __name__ == "__main__":
    sys.exit(main())
