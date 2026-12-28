"""Repair a stored file before it is refused: aliased closed values and missing fields that declare a default.

Satisfies owner ruling OQ-05 (repair first, deterministically, with a note for each repair), R-FLEET-094
through R-FLEET-096 (a hand-edited file is repaired when exactly one meaning is plausible, never guessed),
R-FMT-024 (the repaired file is still checked against its schema).

`repair_document` walks a schema beside the stored value. A string that is not in its `enum` goes through the
value steps of `input_repair` (punctuation, case, separator, and the alias dictionary named by the schema's
`x-aliases`); a value under `oneOf` is repaired by the branch its JSON type fits (a `$ref` to a closed list fits a
string), chosen again inside it, so a record or null repairs its record; an `x-exact` closed value is never
corrected by a close match; a stored key that is a synonym named by the object's `x-key-aliases` (synonym to
key) is renamed where it stands unless the key is also there; a key with no property takes the object's
`additionalProperties` schema; a property missing from an object takes the schema's `default` for it, null
included. The document is changed where it stands, so a loaded one keeps its comments and layout. Each repair is a
note, and the caller writes the repaired value back at its next save.
"""

from __future__ import annotations

from collections.abc import Iterator

from .errors import FleetError
from .input_repair import DICTIONARY, Field, repair_value
from .records import note
from .schema_lite import matches, resolve


def _repair_enum(schema: dict, value: str, path: str, dictionary: dict, notes: list[dict]) -> str:
    field = Field(path, allowed=tuple(schema["enum"]), alias_domain=schema.get("x-aliases"),
                  exact=bool(schema.get("x-exact")))
    try:
        return repair_value(field, value, dictionary, notes)
    except FleetError:
        return value


_JSON_TYPES = {"object": dict, "array": list, "string": str, "boolean": bool, "null": type(None),
               "integer": int, "number": (int, float)}


def _fits(option: dict, value: object, root: dict) -> bool:
    """Return whether the value's JSON type fits a branch: its `type`, the type of its `enum` or `const` values, an
    object with `properties`, an array with `items`, or any branch of its own `oneOf`."""
    option = resolve(option, root)
    if "oneOf" in option:
        return any(_fits(inner, value, root) for inner in option["oneOf"])
    if "type" in option:
        names = option["type"] if isinstance(option["type"], list) else [option["type"]]
        return any(isinstance(value, _JSON_TYPES.get(name, ())) for name in names)
    members = option.get("enum", [option["const"]] if "const" in option else [])
    return (any(isinstance(value, type(member)) for member in members) or "properties" in option
            and isinstance(value, dict) or "items" in option and isinstance(value, list))


def _branch(schema: dict, value: object, root: dict, strict: bool = False) -> dict:
    """Return the schema the value is read by: of the `oneOf` branches its JSON type fits, the first it matches
    entirely, else (unless `strict`) the first that fits; chosen again inside that branch. With none, the schema."""
    fitting = [resolve(option, root) for option in schema.get("oneOf", ()) if _fits(option, value, root)]
    chosen = [option for option in fitting if matches(option, value, root)] or ([] if strict else fitting)
    return _branch(chosen[0], value, root, strict) if chosen else schema


def _rename_key(value: dict, synonym: str, target: str) -> None:
    """Rename a key where it stands in its mapping, keeping its order, its comments, and the others' spelling."""
    items = list(value.items())
    saved = dict(getattr(value, "entries", {}))
    kept = saved.pop(synonym, None)
    value.clear()
    for key, item in items:
        value[target if key == synonym else key] = item
    getattr(value, "entries", {}).update(saved)
    if kept is not None:
        value.entries[target] = kept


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
                _rename_key(value, synonym, target)
                notes.append(note("repaired", switch=f"{path}.{synonym}", old=synonym, new=target,
                                  step="key_synonym"))
        for name in list(value):
            value[name] = _repair_in_place(properties.get(name, others), value[name], f"{path}.{name}", root,
                                           dictionary, notes)
        for name, sub in properties.items():
            declared = resolve(sub, root)
            if name not in value and "default" in declared:
                value[name] = declared["default"]
                filled = note("defaulted", switch=f"{path}.{name}", new=declared["default"], step="default_filled")
                filled.setdefault("to", None)  # a null default is still a stated value
                notes.append(filled)
    elif isinstance(value, list):
        for index, item in enumerate(value):
            value[index] = _repair_in_place(schema.get("items", {}), item, f"{path}[{index}]", root, dictionary,
                                            notes)
    return value


def _mappings(schema: dict, value: object, path: str, root: dict) -> Iterator[tuple[dict, dict, str]]:
    """Yield every mapping of a document with its schema, as the branch it matches, and its place."""
    schema = _branch(resolve(schema, root), value, root, True)
    if isinstance(value, dict):
        yield schema, value, path
        others = schema.get("additionalProperties")
        others = others if isinstance(others, dict) else {}
        for name, item in value.items():
            yield from _mappings(schema.get("properties", {}).get(name, others), item, f"{path}.{name}", root)
    elif isinstance(value, list):
        for index, item in enumerate(value):
            yield from _mappings(schema.get("items", {}), item, f"{path}[{index}]", root)


def order_keys(schema: dict, document: object, prefix: str = "$") -> list[dict]:
    """Put the keys each mapping's schema names in its order, and return a note for each mapping that changed.

    A mapping is ordered by the `oneOf` branch it matches, or by the schema itself when none does. A key the
    schema does not name stays where it is. The document is changed where it stands, and the comments and
    spelling of each entry stay with it.
    """
    notes: list[dict] = []
    for rules, mapping, place in list(_mappings(schema, document, prefix, schema)):
        named = [key for key in rules.get("properties", {}) if key in mapping]
        keys = list(mapping)
        slots = [index for index, key in enumerate(keys) if key in named]
        for index, key in zip(slots, named):
            keys[index] = key
        if keys == list(mapping):
            continue
        items, entries = dict(mapping), dict(getattr(mapping, "entries", {}))
        mapping.clear()
        mapping.update({key: items[key] for key in keys})
        getattr(mapping, "entries", {}).update(entries)
        notes.append({**note("repaired", switch=place, step="key_order"), "what": "put the keys in the schema's order"})
    return notes


def repair_document(schema: dict, document: object, dictionary: dict | None = None,
                    prefix: str = "$") -> list[dict]:
    """Repair the document in place with every deterministic repair, and return a note for each.

    Each note names its value by a path that starts with `prefix`, so the records of one file, repaired one at a
    time, give notes that tell the records apart (`$[3].ended_at`).
    """
    notes: list[dict] = []
    _repair_in_place(schema, document, prefix, schema, dictionary or DICTIONARY, notes)
    notes.extend(order_keys(schema, document, prefix))
    return notes
