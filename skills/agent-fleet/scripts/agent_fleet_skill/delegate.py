"""Running another tool's own command line, so its file is written by that tool and not by this one.

`entry rename` changes the policy, the hang watch list, and the task board only through `fleet_monitor_policy.py` and
`todos.py` (docs/specs/fleet-config.md#renaming-an-agent). The call is a subprocess of the same Python; a nonzero
exit is
`tool_failed` with the tool's own words, so the caller stops at the step that failed.
"""

from __future__ import annotations

import subprocess
import sys
from collections.abc import Mapping
from pathlib import Path

from agent_fleet_lib import yaml_subset
from agent_fleet_lib.errors import FleetError, remedy

SHOWN = 400


def run(script: Path, argv: list[str], environ: Mapping[str, str]) -> dict:
    """Run `script argv` and return its YAML document; a failure raises `tool_failed`."""
    command = [sys.executable, str(script), *argv]
    done = subprocess.run(command, capture_output=True, text=True, check=False, env=dict(environ))
    if done.returncode:
        raise FleetError("tool_failed", f"{script.name} {' '.join(argv)} exited {done.returncode}", subject=script.name,
                         output=(done.stdout or done.stderr)[:SHOWN],
                         remedies=[remedy("fix what the tool reports, then run the rename again; done steps stay")])
    try:
        found = yaml_subset.loads(done.stdout)
    except yaml_subset.YamlError:
        return {}
    return found if isinstance(found, dict) else {}
