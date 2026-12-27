"""Repair a stored file before it is refused: aliased closed values and missing fields that declare a default.

Satisfies owner ruling OQ-05 (repair first, deterministically, with a note for each repair), R-FLEET-094
through R-FLEET-096 (a hand-edited file is repaired when exactly one meaning is plausible, never guessed),
R-FMT-024 (the repaired file is still checked against its schema).

`repair_document` walks a schema beside the stored value. A string that is not in its `enum` goes through the
value steps of `input_repair` (punctuation, case, separator, and the alias dictionary named by the schema's
`x-aliases`); a value under `oneOf` or `anyOf` is repaired by the branch its JSON type fits, so a record or null
repairs its record; a stored key that is a synonym named by the object's `x-key-aliases` (synonym to key) is renamed
unless the key is also there; a key with no property takes the object's `additionalProperties` schema; a
property missing from an object takes the schema's `default` for it. The document is changed where it stands,
so a loaded one keeps its comments and layout. Each repair is a note, and the caller writes the repaired value
back at its next save.
"""

from __future__ import annotations

from .errors import FleetError
from .input_repair import DICTIONARY, Field, repair_value
from .records import note
from .schema_lite import resolve


def _repair_enum(schema: dict, value: str, path: str, dictionary: dict, notes: list[dict]) -> str:
    field = Field(path, allowed=tuple(schema["enum"]), alias_domain=schema.get("x-aliases"))
    try:
        return repair_value(field, value, dictionary, notes)
    except FleetError:
        return value


_JSON_TYPES = {"object": dict, "array": list, "string": str, "boolean": bool, "null": type(None)}


def _kind_of(schema: dict) -> str | None:
    """Return the JSON type a branch describes: its `type`, else `object` or `array` from its keywords."""
    if "type" in schema:
        return schema["type"]
    return "object" if "properties" in schema else "array" if "items" in schema else None


def _branch(schema: dict, value: object, root: dict) -> dict:
    """Return the one `oneOf` or `anyOf` branch the value's JSON type fits (a dict fits the object branch), else
    the schema itself."""
    for option in (*schema.get("oneOf", ()), *schema.get("anyOf", ())):
        option = resolve(option, root)
        expected = _JSON_TYPES.get(_kind_of(option))
        if expected is not None and isinstance(value, expected):
            return option
    return schema


def _repair_in_place(schema: dict, value: object, path: str, root: dict, dictionary: dict,
                     notes: list[dict]) -> object:
    """Repair `value` where it stands, so a loaded document keeps its comments and layout; return its new value."""
    schema = _branch(resolve(schema, root), value, root)
    if isinstance(value, str) and "enum" in schema and value not in schema["enum"]:
        return _repair_enum(schema, value, path, dictionary, notes)
    if isinstance(value, dict):
        properties = schema.get("properties", {})
        others = schema.get("additionalProperties")
        others = others if isinstance(others, dict) else {}
        for synonym, target in schema.get("x-key-aliases", {}).items():
            if synonym in value and target not in value:
                value[target] = value.pop(synonym)
                notes.append(note("repaired", switch=f"{path}.{synonym}", old=synonym, new=target,
                                  step="key_synonym"))
        for name in list(value):
            value[name] = _repair_in_place(properties.get(name, others), value[name], f"{path}.{name}", root,
                                           dictionary, notes)
        for name, sub in properties.items():
            default = resolve(sub, root).get("default")
            if name not in value and default is not None:
                value[name] = default
                notes.append(note("defaulted", switch=f"{path}.{name}", new=default, step="default_filled"))
    elif isinstance(value, list):
        for index, item in enumerate(value):
            value[index] = _repair_in_place(schema.get("items", {}), item, f"{path}[{index}]", root, dictionary,
                                            notes)
    return value


def repair_document(schema: dict, document: object, dictionary: dict | None = None) -> list[dict]:
    """Repair the document in place with every deterministic repair, and return a note for each."""
    notes: list[dict] = []
    _repair_in_place(schema, document, "$", schema, dictionary or DICTIONARY, notes)
    return notes
