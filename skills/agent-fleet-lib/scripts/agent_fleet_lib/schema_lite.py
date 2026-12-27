"""Schemas for the files tools maintain, and the check that runs on load and before every write.

Satisfies R-FMT-024 (one schema per file type, checked on every load and before every write),
R-FMT-021 (an id counter is declared with `id_counter: true`), R-FMT-014 (the `instant` type), R-FMT-018 (the
`address` type), R-STATE-006 (an `enum` rejects a value outside the closed list, naming it).

A schema file holds `kind` and `root`, a node. The version comes from the schema index. A node is a mapping;
every node may add `nullable: true`.

- `{type: str | int | float | bool | any}`; an `int` may add `id_counter: true`.
- `{type: instant}`: an ISO 8601 time with an offset.
- `{type: address}`: a `name@fleet` string.
- `{type: enum, values: [...]}` or `{type: enum, closed: <list name in closed-lists.yaml>}`.
- `{type: list, items: node}`.
- `{type: dict, values: node}`: string keys, one value shape.
- `{type: map, fields: {name: node}, required: [name, ...]}`: only the listed fields.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from . import yaml_subset
from .closed_lists import ALL
from .errors import FleetError
from .file_kinds import SCHEMA_VERSIONS, check_kind
from .fileio import read_text
from .identity import parse_address
from .time_forms import parse

MAX_PROBLEMS = 20
_SCALARS = {"str": str, "int": int, "float": (int, float), "bool": bool}
_NODE_KEYS = {
    "str": {"type"}, "bool": {"type"}, "float": {"type"}, "any": {"type"}, "instant": {"type"},
    "address": {"type"}, "int": {"type", "id_counter"}, "enum": {"type", "values", "closed"},
    "list": {"type", "items"}, "dict": {"type", "values"}, "map": {"type", "fields", "required"},
}


@dataclass(frozen=True)
class Schema:
    """The format of one file type: its kind, its integer version, and the node every body must satisfy."""

    kind: str
    version: int
    root: dict

    def __post_init__(self) -> None:
        check_node(self.root, "root")


def schema_for(kind: str, root: dict) -> Schema:
    """Return the schema of `kind` at the version the schema index gives it."""
    return Schema(check_kind(kind), SCHEMA_VERSIONS[kind], root)


def load_schema(path: Path) -> Schema:
    """Read a schema file (`kind` and `root`) and return its schema."""
    data = yaml_subset.loads(read_text(path))
    return schema_for(data["kind"], data["root"])


def check_node(node: object, where: str) -> None:
    """Raise ValueError when `node` is not a well-formed schema node."""
    if not isinstance(node, dict) or node.get("type") not in _NODE_KEYS:
        raise ValueError(f"{where}: a schema node needs a type from {sorted(_NODE_KEYS)}")
    unknown = set(node) - _NODE_KEYS[node["type"]] - {"nullable"}
    if unknown:
        raise ValueError(f"{where}: unknown schema keys {sorted(unknown)}")
    kind = node["type"]
    if kind == "enum" and ("values" in node) == ("closed" in node):
        raise ValueError(f"{where}: an enum names either values or closed")
    if kind == "enum" and "closed" in node and node["closed"] not in ALL:
        raise ValueError(f"{where}: {node['closed']!r} is not a closed list")
    if kind == "list" and "items" not in node or kind == "dict" and "values" not in node:
        raise ValueError(f"{where}: a {kind} needs its item shape")
    if kind == "map" and "fields" not in node:
        raise ValueError(f"{where}: a map needs fields")
    if kind in ("list", "dict"):
        check_node(node["items" if kind == "list" else "values"], f"{where}[]")
    for name, child in node.get("fields", {}).items():
        check_node(child, f"{where}.{name}")
    if not set(node.get("required", ())) <= set(node.get("fields", ())):
        raise ValueError(f"{where}: a required field is not a field")


def problems(node: dict, value: object, path: str = "") -> list[dict]:
    """Return the problems of `value` against `node`, each a record of its path and a code."""
    where = path or "."
    if value is None:
        return [] if node.get("nullable") else [{"path": where, "problem": "wrong_type", "expected": node["type"]}]
    kind = node["type"]
    if kind == "any":
        return []
    if kind in _SCALARS:
        good = isinstance(value, _SCALARS[kind]) and (kind == "bool" or not isinstance(value, bool))
        return [] if good else [{"path": where, "problem": "wrong_type", "expected": kind}]
    if kind in ("instant", "address"):
        return _text_problems(kind, value, where)
    if kind == "enum":
        allowed = node["values"] if "values" in node else ALL[node["closed"]]
        return [] if value in allowed else [{"path": where, "problem": "not_in_list", "value": value}]
    if kind == "list":
        if not isinstance(value, list):
            return [{"path": where, "problem": "wrong_type", "expected": "list"}]
        return [p for index, item in enumerate(value) for p in problems(node["items"], item, f"{path}[{index}]")]
    if not isinstance(value, dict):
        return [{"path": where, "problem": "wrong_type", "expected": kind}]
    if kind == "dict":
        return [p for key, item in value.items() for p in problems(node["values"], item, f"{path}.{key}")]
    return _map_problems(node, value, path)


def _text_problems(kind: str, value: object, where: str) -> list[dict]:
    text = value if isinstance(value, str) else ""
    try:
        if kind == "instant":
            parse(text)
        else:
            parse_address(text)
    except FleetError:
        return [{"path": where, "problem": f"bad_{kind}"}]
    return []


def _map_problems(node: dict, value: dict, path: str) -> list[dict]:
    found = [{"path": f"{path}.{name}", "problem": "missing_field"}
             for name in node.get("required", ()) if name not in value]
    for name, item in value.items():
        if name in node["fields"]:
            found.extend(problems(node["fields"][name], item, f"{path}.{name}"))
        else:
            found.append({"path": f"{path}.{name}", "problem": "unknown_field"})
    return found


def validate(schema: Schema, body: object, subject: str) -> None:
    """Raise `validation_failed` with up to MAX_PROBLEMS problem paths when body breaks the schema."""
    found = problems(schema.root, body)
    if found:
        raise FleetError("validation_failed", f"{subject} does not match the {schema.kind} schema", subject=subject,
                         problem_count=len(found), problems=found[:MAX_PROBLEMS])
