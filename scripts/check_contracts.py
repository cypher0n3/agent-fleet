"""Check the file-format contracts: each schema is valid JSON Schema, stays in the schema_lite subset, is
indexed, and accepts its example. Run through `just check-contracts`, which supplies PyYAML and jsonschema.
"""

from __future__ import annotations

import functools
import sys
from pathlib import Path

import jsonschema
import yaml

import gen_schemas

ROOT = Path(__file__).resolve().parents[1]
INDEX = ROOT / "agent-fleet-lib" / "assets" / "schemas.yaml"


@functools.cache
def core_loader() -> type[yaml.SafeLoader]:
    """Return a YAML loader for the 1.2 core schema, as yaml_lite reads it: dates and times stay strings."""
    resolvers = {
        first: [(tag, regexp) for tag, regexp in entries if tag != "tag:yaml.org,2002:timestamp"]
        for first, entries in yaml.SafeLoader.yaml_implicit_resolvers.items()
    }
    return type("CoreLoader", (yaml.SafeLoader,), {"yaml_implicit_resolvers": resolvers})


def load(path: Path) -> object:
    """Load one YAML file the way yaml_lite reads it."""
    return yaml.load(path.read_text(encoding="utf-8"), Loader=core_loader())


# docs/specs/agent-fleet-lib.md, YAML Lite and Schema Lite: the keywords schema_lite supports.
SUBSET = {
    "$schema", "$id", "$comment", "title", "description", "default", "examples", "format", "$defs", "$ref",
    "type", "enum", "const", "properties", "required", "additionalProperties", "items", "uniqueItems",
    "minLength", "maxLength", "pattern", "minimum", "maximum", "oneOf",
}
# Every `x-` keyword is an annotation too (same section).
# Keywords whose value maps names to subschemas, so the names are not keywords.
NAMED = {"properties", "$defs"}


def keywords_outside_subset(node: object, path: str = "#") -> list[str]:
    """Return the JSON path of each keyword outside the subset."""
    found: list[str] = []
    if isinstance(node, dict):
        for key, value in node.items():
            if key not in SUBSET and not key.startswith("x-"):
                found.append(f"{path}/{key}")
            if key in NAMED and isinstance(value, dict):
                for name, sub in value.items():
                    found += keywords_outside_subset(sub, f"{path}/{key}/{name}")
            elif key in ("items", "additionalProperties") and isinstance(value, dict):
                found += keywords_outside_subset(value, f"{path}/{key}")
            elif key == "oneOf" and isinstance(value, list):
                for number, sub in enumerate(value):
                    found += keywords_outside_subset(sub, f"{path}/oneOf/{number}")
    return found


def check(entry: dict) -> list[str]:
    """Return the problems with one indexed schema and its example."""
    kind, problems = entry["kind"], []
    schema_path = ROOT / entry["path"]
    if not schema_path.is_file() or schema_path.read_text(encoding="utf-8") != gen_schemas.generate(entry):
        return [f"{kind}: {entry['path']} does not match {entry['model']}; run just gen-schemas"]
    schema = load(schema_path)
    try:
        jsonschema.Draft202012Validator.check_schema(schema)
    except jsonschema.SchemaError as error:
        return [f"{kind}: {entry['path']} is not valid JSON Schema: {error.message}"]
    problems += [f"{kind}: keyword outside the schema_lite subset at {where}"
                 for where in keywords_outside_subset(schema)]
    if schema.get("properties", {}).get("kind", {}).get("const") != kind:
        problems.append(f"{kind}: the schema's kind const does not match the index")
    if schema.get("properties", {}).get("schema", {}).get("const") != entry["version"]:
        problems.append(f"{kind}: the schema's schema const does not match the index version")
    example = entry.get("example")
    if example:
        document = load(ROOT / example)
        validator = jsonschema.Draft202012Validator(schema)
        problems += [f"{kind}: {example} at /{'/'.join(map(str, error.absolute_path))}: {error.message}"
                     for error in validator.iter_errors(document)]
    else:
        problems.append(f"{kind}: no example to check the schema against")
    return problems


def main() -> int:
    """Check every indexed contract; exit 1 on any problem."""
    index = load(INDEX)
    problems: list[str] = []
    kinds = set(index["kinds"])
    indexed = {entry["kind"] for entry in index["schemas"]}
    problems += [f"{kind}: listed in schemas but not in kinds" for kind in sorted(indexed - kinds)]
    for entry in index["schemas"]:
        problems += check(entry)
    for problem in problems:
        print(problem)
    pending = sorted(kinds - indexed)
    print(f"check-contracts: {len(indexed)} of {len(kinds)} kinds have a schema"
          + (f"; still to write: {', '.join(pending)}" if pending else ""))
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
