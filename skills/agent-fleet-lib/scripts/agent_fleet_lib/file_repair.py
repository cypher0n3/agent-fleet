"""Repair a stored file before it is refused: aliased closed values and missing fields that declare a default.

Satisfies owner ruling OQ-05 (repair first, deterministically, with a note for each repair), R-FLEET-094
through R-FLEET-096 (a hand-edited file is repaired when exactly one meaning is plausible, never guessed),
R-FMT-024 (the repaired file is still checked against its schema).

`repair_document` walks a schema beside the stored value. A string that is not in its `enum` goes through the
value steps of `input_repair` (punctuation, case, separator, and the alias dictionary named by the schema's
`x-aliases`); a property missing from an object takes the schema's `default` for it. Each repair is a note, and
nothing else changes: the caller writes the repaired value back at its next save.
"""

from __future__ import annotations

from .errors import FleetError
from .input_repair import DICTIONARY, Field, repair_value
from .records import note
from .schema_lite import resolve


def _repair(schema: dict, value: object, path: str, root: dict, dictionary: dict, notes: list[dict]) -> object:
    schema = resolve(schema, root)
    if isinstance(value, str) and "enum" in schema and value not in schema["enum"]:
        field = Field(path, allowed=tuple(schema["enum"]), alias_domain=schema.get("x-aliases"))
        try:
            return repair_value(field, value, dictionary, notes)
        except FleetError:
            return value
    if isinstance(value, dict):
        repaired = {name: _repair(schema.get("properties", {}).get(name, {}), item, f"{path}.{name}", root,
                                  dictionary, notes) for name, item in value.items()}
        for name, sub in schema.get("properties", {}).items():
            default = resolve(sub, root).get("default")
            if name not in repaired and default is not None:
                repaired[name] = default
                notes.append(note("defaulted", switch=f"{path}.{name}", new=default, step="default_filled"))
        return repaired
    if isinstance(value, list):
        return [_repair(schema.get("items", {}), item, f"{path}[{index}]", root, dictionary, notes)
                for index, item in enumerate(value)]
    return value


def repair_document(schema: dict, document: object, dictionary: dict | None = None) -> tuple[object, list[dict]]:
    """Return the document with every deterministic repair made, and a note for each."""
    notes: list[dict] = []
    return _repair(schema, document, "$", schema, dictionary or DICTIONARY, notes), notes
