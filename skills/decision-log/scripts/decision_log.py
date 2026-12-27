"""The decision-log tool: one YAML log of lettered cards (see SKILL.md and docs/specs/decision-log.md)."""
import importlib
# BEGIN agent-fleet entry bootstrap (generated from agent-fleet-lib/assets/entry_bootstrap.py; do not edit)
import json as _json
import os as _os
import sys as _sys


def _fleet_locate(tool_file, skill="agent-fleet-lib"):
    """Put the shared skill's scripts folder on the module search path, or print the missing-skill error and exit."""
    def skills_root(path):
        return _os.path.dirname(_os.path.dirname(_os.path.dirname(path)))

    roots = [skills_root(_os.path.abspath(tool_file)), skills_root(_os.path.realpath(tool_file))]
    roots = [root for index, root in enumerate(roots) if root not in roots[:index]]
    for root in roots:
        if _os.path.isfile(_os.path.join(root, skill, "SKILL.md")):
            scripts = _os.path.join(root, skill, "scripts")
            if scripts not in _sys.path:
                _sys.path.insert(0, scripts)
            return
    message = f"the skill {skill} is not installed; install the whole agent-fleet suite"
    lines = ["error:", "  code: skill_missing", f"  message: {_json.dumps(message)}",
             f"  subject: {_json.dumps(skill)}", "  candidates:"]
    lines += [f"    - {_json.dumps(_os.path.join(root, skill))}" for root in roots]
    lines += ["  retryable: false", "  remedies:", "    - label: install the whole agent-fleet suite",
              f"      skill: {_json.dumps(skill)}"]
    _sys.stdout.write("\n".join(lines) + "\n")
    if _sys.stderr.isatty():
        _sys.stderr.write(f"Error: {message}; exit 13 (missing_skill)\n")
    raise SystemExit(13)


_fleet_locate(__file__)
# END agent-fleet entry bootstrap


def main() -> int:
    """Run the command line once the shared skill is on the module search path."""
    return importlib.import_module("decision_log_lib.cli").main(_sys.argv[1:])


if __name__ == "__main__":
    _sys.exit(main())
