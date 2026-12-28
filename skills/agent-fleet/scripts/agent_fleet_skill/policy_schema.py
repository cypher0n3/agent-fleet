"""The fleet policy's schema, read from `references/policy-schema.yaml`, and the old key names it repairs.

Satisfies docs/specs/agent-fleet.md#fleet-monitor-daemon (every policy key is in the schema, an unknown key or a bad
value is refused at write time) and the key repair of docs/specs/file-repair.md. The `budget` key has the shape of
`budget_policy.BUDGET_NODE`, the one description of it, and `backends` has the keys `backend_policy` reads.
"""

from __future__ import annotations

from pathlib import Path

from agent_fleet_lib import yaml_subset
from agent_fleet_lib.fileio import read_text
from agent_fleet_lib.records import note
from agent_fleet_lib.errors import FleetError
from agent_fleet_lib.schema_lite import Schema, resolve, schema_for

from . import budget_policy

KIND = "agent-fleet-policy"
PATH = Path(__file__).resolve().parents[2] / "references" / "policy-schema.yaml"


def _document() -> dict:
    """Return the schema file's document with the budget policy module's shape in place of its `budget` key."""
    document = yaml_subset.loads(read_text(PATH))
    document["properties"]["budget"] = budget_policy.BUDGET_NODE
    return document


SCHEMA: Schema = schema_for(KIND, _document())
SYNONYMS = {"work.assignee_kinds": "work.assignee_types"}


def canonical(key: str, notes: list[dict]) -> str:
    """Return `key` under its current name; an old name adds a `repaired` note with the step `key_synonym`."""
    current = SYNONYMS.get(key)
    if current:
        notes.append(note("repaired", switch=key, old=key, new=current, step="key_synonym"))
    return current or key


def _child(node: dict, part: str) -> dict | None:
    """Return the schema of the child `part` of `node`; an open node has an open child, and a closed one has none."""
    node = resolve(node, SCHEMA.root)
    if "items" in node:
        return node["items"] if part.isdigit() else None
    if part in node.get("properties", {}):
        return node["properties"][part]
    extra = node.get("additionalProperties")
    return {} if "properties" not in node and extra is not False and node.get("type", "object") == "object" else None


def require_known(key: str) -> None:
    """Refuse a dotted `key` that the policy schema does not name."""
    node: dict | None = SCHEMA.root
    for part in key.split("."):
        node = _child(node, part)
        if node is None:
            raise FleetError("invalid_input", f"{key}: the policy schema has no such key", subject=key)


def refuse_operator_only(key: str) -> None:
    """Refuse the operator-only budget `key` (or a section holding one) for a caller inside a herdr pane."""
    parts = key.split(".")
    if parts == ["budget"] or parts[:2] in (["budget", "small_adjustment_max_percent"], ["budget", "pools"]):
        raise FleetError("caller_not_allowed", f"{key}: only the operator changes this budget key, outside a pane",
                         subject=key)


def prompt_keys() -> dict[str, str]:
    """Return the `prompt.*` keys of the schema, each with its built-in text."""
    return {name: node.get("default", "") for name, node in SCHEMA.root["properties"]["prompt"]["properties"].items()}
