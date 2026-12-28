"""The standing rules kickoff prints, from the data file `assets/kickoff-rules.yaml`.

Satisfies R-FLEET-015 (standing rules: submitted messages, todo hygiene, reporting and the pane-send gate, persistence,
commit style, with `gates` and `task_start_ritual`), R-FLEET-024 and docs/specs/agent-fleet.md#kickoff-ritual (the
rules point to the fleet rules for safe sends and for dispatch instead of copying them, and offer no raw-send
alternative), R-FLEET-148 (the captain's short form says "within backend limits"), and R-FLEET-139 (a captain runs
`agent check` at kickoff). Each rule is a list of text, one step to an item (docs/specs/output-contracts.md).
"""

from __future__ import annotations

from pathlib import Path

from agent_fleet_lib import caller, yaml_subset
from agent_fleet_lib.fileio import read_text
from agent_fleet_lib.fleet_config import FleetConfig

from . import meta_inventory

DATA = Path(__file__).resolve().parents[2] / "assets" / "kickoff-rules.yaml"
CAPTAIN_RULE = "captain_wake_discipline"


def _catalog() -> dict:
    return yaml_subset.loads(read_text(DATA))["rules"]


def fleet_rules() -> dict:
    """Return the pointer to the fleet rules: the skill file and the sections that hold the send and dispatch rules."""
    return {"file": str(caller.SKILLS_ROOT / "agent-fleet" / "SKILL.md"), "safe_sends": "Safe-Send Integration",
            "dispatch": "Task Delivery"}


def standing(config: FleetConfig) -> dict:
    """Return the rules every agent gets; a meta fleet adds its `child_gates`, the command of each child's gate."""
    found = {name: list(steps) for name, steps in _catalog().items() if name != CAPTAIN_RULE}
    found["fleet_rules"] = fleet_rules()
    if meta_inventory.meta_block(config) is not None and meta_inventory.gates(config):
        found["child_gates"] = dict(meta_inventory.gates(config))
    return found


def captain_discipline() -> list[str]:
    """Return the wake-discipline summary of the captain's `evergreen` block."""
    return list(_catalog()[CAPTAIN_RULE])
