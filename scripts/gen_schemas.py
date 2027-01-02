"""Generate each file kind's JSON Schema from its Pydantic model in contracts/.

`just gen-schemas` writes the files; check_contracts.py calls generate() to fail on a stale one.
The output stays inside the schema_lite subset: no null alternatives (an absent key is the only empty value),
no defaults, and oneOf for unions.
"""

from __future__ import annotations

import importlib
import sys
from pathlib import Path

import yaml
from pydantic.json_schema import GenerateJsonSchema

ROOT = Path(__file__).resolve().parents[1]
INDEX = ROOT / "agent-fleet-lib" / "assets" / "schemas.yaml"
HEADER = "# Generated from {model} by `just gen-schemas`; edit the model, not this file.\n"


class BlockDumper(yaml.SafeDumper):
    """Writes text over one line as a block scalar, since the YAML subset ends a quoted scalar on its own line."""


def _represent_text(dumper: yaml.SafeDumper, text: str):
    """Return the node for `text`, in block style when it spans lines."""
    return dumper.represent_scalar("tag:yaml.org,2002:str", text, style="|" if "\n" in text else None)


BlockDumper.add_representer(str, _represent_text)


class SubsetSchema(GenerateJsonSchema):
    """Pydantic's generator, shaped to the schema_lite subset."""

    def nullable_schema(self, schema):
        return self.generate_inner(schema["schema"])

    def default_schema(self, schema):
        return self.generate_inner(schema["schema"])

    def field_title_should_be_set(self, schema) -> bool:
        return False

    def union_schema(self, schema):
        result = super().union_schema(schema)
        if "anyOf" in result:
            result["oneOf"] = result.pop("anyOf")
        return result

    def generate(self, schema, mode="validation"):
        result = super().generate(schema, mode)
        return {"$schema": "https://json-schema.org/draft/2020-12/schema", **result}


def load_model(reference: str):
    """Return the model class a `module:Class` reference names."""
    sys.path.insert(0, str(ROOT))
    module, name = reference.split(":")
    return getattr(importlib.import_module(module), name)


def generate(entry: dict) -> str:
    """Return the schema file text for one index entry."""
    schema = load_model(entry["model"]).model_json_schema(by_alias=True, schema_generator=SubsetSchema)
    body = yaml.dump(schema, Dumper=BlockDumper, sort_keys=False, allow_unicode=True, width=2**31)
    return HEADER.format(model=entry["model"]) + body


def main() -> int:
    """Write every indexed schema from its model."""
    index = yaml.safe_load(INDEX.read_text(encoding="utf-8"))
    for entry in index["schemas"]:
        (ROOT / entry["path"]).write_text(generate(entry), encoding="utf-8")
        print(f"wrote {entry['path']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
