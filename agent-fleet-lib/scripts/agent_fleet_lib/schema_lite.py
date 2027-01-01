"""Validate the JSON Schema subset the fleet files use.

Satisfies R-LIB-051 (one schema subset validator checks every fleet schema).
The rules are the Schema subset of docs/specs/agent-fleet-lib.md.

An ``x-format: instant`` string must be in the exact stored form (``time_forms.is_stored``), because validation
reads stored files; other input forms go through ``time_forms.parse`` first.
"""

from __future__ import annotations

import copy
import re

from . import time_forms
from .closed_lists import ALL

CLOSED_REF = "closed-lists#/"
KEYWORDS = frozenset({
    "$schema", "$id", "$comment", "title", "description", "default", "examples", "format",
    "$defs", "$ref", "type", "enum", "const", "properties", "required", "additionalProperties",
    "items", "uniqueItems", "minLength", "maxLength", "pattern", "minimum", "maximum", "oneOf",
})
_NAME = re.compile(r"[a-z][a-z0-9_-]{0,31}")
MAX_DEPTH = 64
_WRAPPERS = " \t\r\n`'\"*<>()[]{}:;,. "


class SchemaError(ValueError):
    """A schema uses a keyword or a reference this subset cannot apply."""


class SchemaValidationError(ValueError):
    """The first failure of ``validate``. ``path`` is the JSON path of that failure."""

    def __init__(self, path: str, problem: str) -> None:
        """Record the JSON path and the problem code.

        pre: isinstance(path, str) and path.startswith("$") and isinstance(problem, str)
        post: self.path == path and self.problem == problem
        """
        super().__init__(f"{path}: {problem}")
        self.path = path
        self.problem = problem


def resolve(schema: dict[str, object], root: dict[str, object]) -> dict:
    """Follow local ``$ref`` and ``closed-lists#/`` references until the schema names neither.

    Keywords written beside a ``$ref`` are kept and win over the target, including a ``$ref`` closer to the
    outside.

    pre: isinstance(schema, dict) and isinstance(root, dict)
    post: isinstance(__return__, dict) and "$ref" not in __return__
    raises: SchemaError
    """
    seen: set[str] = set()
    kept: dict = {}
    current = schema
    while "$ref" in current:
        kept = {**{key: value for key, value in current.items() if key != "$ref"}, **kept}
        ref = current["$ref"]
        if not isinstance(ref, str):
            raise SchemaError(f"the reference {ref!r} is not a local pointer")
        if ref in seen:
            raise SchemaError(f"the reference {ref!r} loops")
        seen.add(ref)
        current = _deref(ref, root)
    if not kept:
        return current
    return {**current, **kept}


def iter_errors(instance: object, schema: dict[str, object]) -> list[dict]:
    """Return every failure of ``instance`` against ``schema``, each with its JSON path.

    pre: isinstance(schema, dict)
    post: all(item["path"].startswith("$") for item in __return__)
    raises: SchemaError
    """
    return _problems(schema, instance, "$", schema)


def validate(instance: object, schema: dict[str, object]) -> None:
    """Raise ``SchemaValidationError`` for the first failure of ``instance`` against ``schema``.

    pre: isinstance(schema, dict)
    post: __return__ is None
    raises: SchemaError, SchemaValidationError
    """
    found = iter_errors(instance, schema)
    if found:
        raise SchemaValidationError(found[0]["path"], found[0]["problem"])


def repair(instance: object, schema: dict[str, object]) -> object:
    """Return a copy of ``instance`` with enum strings mapped by punctuation, case, and separator.

    A string that those steps map to exactly one listed value is replaced by it. Anything else is left, so
    validation still refuses it. ``instance`` is never changed; the caller writes the result at the next save.
    The alias step is not applied.

    pre: isinstance(schema, dict)
    post: not isinstance(instance, (dict, list)) or __return__ is not instance
    post: not isinstance(instance, str) or isinstance(__return__, str)
    raises: SchemaError
    """
    return _repair(schema, copy.deepcopy(instance), schema, "$")


def _problem(path: str, problem: str, **fields: object) -> dict:
    return {"path": path, "problem": problem, **fields}


def _deref(ref: str, root: dict) -> dict:
    if ref.startswith(CLOSED_REF):
        name = ref[len(CLOSED_REF):]
        if name not in ALL:
            raise SchemaError(f"{ref!r} names no closed list")
        return {"enum": list(ALL[name])}
    if not ref.startswith("#/"):
        raise SchemaError(f"the reference {ref!r} is not a local pointer")
    target: object = root
    for part in ref[2:].split("/"):
        part = part.replace("~1", "/").replace("~0", "~")
        if not isinstance(target, dict) or part not in target:
            raise SchemaError(f"the reference {ref!r} points at nothing")
        target = target[part]
    if not isinstance(target, dict):
        raise SchemaError(f"the reference {ref!r} is not a schema")
    return target


def _reject_unknown(schema: dict, path: str) -> None:
    unknown = [key for key in schema if key not in KEYWORDS and not key.startswith("x-")]
    if unknown:
        raise SchemaError(f"{path}: the keywords {sorted(unknown)} are outside the schema subset")


def _is_integer(value: object) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    return isinstance(value, int) or value.is_integer()


def _is_number(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _canonical(value: object, path: str, depth: int = 0) -> tuple:
    """Return a hashable key; two values have equal keys when JSON equality holds (a boolean is never a number)."""
    if depth > MAX_DEPTH:
        raise SchemaError(f"{path}: nesting is deeper than {MAX_DEPTH} levels")
    if isinstance(value, bool):
        return ("boolean", value)
    if isinstance(value, (int, float)):
        return ("number", value)
    if isinstance(value, list):
        return ("array", tuple(_canonical(item, path, depth + 1) for item in value))
    if isinstance(value, dict):
        return ("object", frozenset((key, _canonical(item, path, depth + 1)) for key, item in value.items()))
    return (type(value).__name__, value)


def _same(left: object, right: object, path: str) -> bool:
    return _canonical(left, path) == _canonical(right, path)


_TYPE_CHECKS = {
    "object": lambda value: isinstance(value, dict),
    "array": lambda value: isinstance(value, list),
    "string": lambda value: isinstance(value, str),
    "boolean": lambda value: isinstance(value, bool),
    "null": lambda value: value is None,
    "integer": _is_integer,
    "number": _is_number,
}


def _type_names(schema: dict, path: str) -> list:
    names = schema["type"]
    if isinstance(names, str):
        return [names]
    if not isinstance(names, list) or not names:
        raise SchemaError(f"{path}: type must be a name or a list of names")
    return names


def _type_problems(schema: dict, value: object, path: str) -> list[dict]:
    names = _type_names(schema, path)
    for name in names:
        if not isinstance(name, str) or name not in _TYPE_CHECKS:
            raise SchemaError(f"{path}: {name!r} is not a type of the subset")
    if any(_TYPE_CHECKS[name](value) for name in names):
        return []
    return [_problem(path, "wrong_type", expected=schema["type"])]


def _address_ok(value: str) -> bool:
    name, mark, fleet = value.partition("@")
    if mark != "@" or "@" in fleet:
        return False
    return _NAME.fullmatch(name) is not None and _NAME.fullmatch(fleet) is not None


def _format_problems(kind: object, value: object, path: str) -> list[dict]:
    if kind not in ("instant", "address"):
        raise SchemaError(f"{path}: x-format {kind!r} is not instant or address")
    if not isinstance(value, str):
        return []
    if kind == "instant" and not time_forms.is_stored(value):
        return [_problem(path, "bad_instant")]
    if kind == "address" and not _address_ok(value):
        return [_problem(path, "bad_address")]
    return []


def _enum_values(schema: dict, path: str) -> list | None:
    if "enum" not in schema:
        return None
    allowed = schema["enum"]
    if not isinstance(allowed, list):
        raise SchemaError(f"{path}: enum must be a list")
    return allowed


def _enum_problems(schema: dict, value: object, path: str) -> list[dict]:
    allowed = _enum_values(schema, path)
    if allowed is None or any(_same(value, item, path) for item in allowed):
        return []
    return [_problem(path, "not_in_list", value=value)]


def _const_problems(schema: dict, value: object, path: str) -> list[dict]:
    if "const" not in schema or _same(value, schema["const"], path):
        return []
    return [_problem(path, "not_const", expected=schema["const"])]


def _one_of_problems(schema: dict, value: object, path: str, root: dict, depth: int) -> list[dict]:
    options = schema["oneOf"]
    if not isinstance(options, list):
        raise SchemaError(f"{path}: oneOf must be a list of schemas")
    matched = 0
    for option in options:
        if not isinstance(option, dict):
            raise SchemaError(f"{path}: oneOf must be a list of schemas")
        if not _problems(option, value, path, root, depth + 1):
            matched += 1
    if matched == 1:
        return []
    return [_problem(path, "one_of", matched=matched)]


def _pattern(source: object, path: str) -> re.Pattern:
    if not isinstance(source, str):
        raise SchemaError(f"{path}: pattern must be a string")
    try:
        return re.compile(source)
    except re.error as error:
        raise SchemaError(f"{path}: pattern {source!r} is not a regular expression ({error})") from error


def _text_problems(schema: dict, value: object, path: str) -> list[dict]:
    if not isinstance(value, str):
        return []
    found = []
    if "minLength" in schema and len(value) < schema["minLength"]:
        found.append(_problem(path, "too_short", minimum=schema["minLength"]))
    if "maxLength" in schema and len(value) > schema["maxLength"]:
        found.append(_problem(path, "too_long", maximum=schema["maxLength"]))
    if "pattern" in schema and _pattern(schema["pattern"], path).search(value) is None:
        found.append(_problem(path, "pattern_mismatch", pattern=schema["pattern"]))
    return found


def _number_problems(schema: dict, value: object, path: str) -> list[dict]:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return []
    found = []
    if "minimum" in schema and value < schema["minimum"]:
        found.append(_problem(path, "too_small", minimum=schema["minimum"]))
    if "maximum" in schema and value > schema["maximum"]:
        found.append(_problem(path, "too_large", maximum=schema["maximum"]))
    return found


def _property_map(schema: dict, path: str) -> dict | None:
    if "properties" not in schema:
        return None
    properties = schema["properties"]
    if not isinstance(properties, dict):
        raise SchemaError(f"{path}: properties must be a schema map")
    return properties


def _required_names(schema: dict, path: str) -> list:
    if "required" not in schema:
        return []
    required = schema["required"]
    if not isinstance(required, list):
        raise SchemaError(f"{path}: required must be a list")
    return required


def _extra_problems(extra: object, item: object, path: str, root: dict, depth: int) -> list[dict]:
    if extra is True:
        return []
    if extra is False:
        return [_problem(path, "unknown_field")]
    if isinstance(extra, dict):
        return _problems(extra, item, path, root, depth + 1)
    raise SchemaError(f"{path}: additionalProperties must be a boolean or a schema")


def _object_problems(schema: dict, value: object, path: str, root: dict, depth: int) -> list[dict]:
    if not isinstance(value, dict):
        return []
    properties = _property_map(schema, path)
    found = [_problem(f"{path}.{name}", "missing_field")
             for name in _required_names(schema, path) if name not in value]
    extra = schema.get("additionalProperties", True)
    for name, item in value.items():
        where = f"{path}.{name}"
        if properties is not None and name in properties:
            found.extend(_problems(properties[name], item, where, root, depth + 1))
        else:
            found.extend(_extra_problems(extra, item, where, root, depth))
    return found


def _has_duplicate(values: list, path: str) -> bool:
    seen: set = set()
    for item in values:
        key = _canonical(item, path)
        if key in seen:
            return True
        seen.add(key)
    return False


def _array_problems(schema: dict, value: object, path: str, root: dict, depth: int) -> list[dict]:
    if not isinstance(value, list):
        return []
    found: list[dict] = []
    if "items" in schema:
        items = schema["items"]
        if not isinstance(items, dict):
            raise SchemaError(f"{path}: items must be a schema")
        for index, item in enumerate(value):
            found.extend(_problems(items, item, f"{path}[{index}]", root, depth + 1))
    if schema.get("uniqueItems") and _has_duplicate(value, path):
        found.append(_problem(path, "not_unique"))
    return found


def _check_values(schema: dict, path: str) -> None:
    """Raise SchemaError for a keyword value of the wrong shape, whether or not the instance reaches it."""
    for name in ("minLength", "maxLength"):
        if name in schema and (not _is_integer(schema[name]) or schema[name] < 0):
            raise SchemaError(f"{path}: {name} must be a whole number of at least 0")
    for name in ("minimum", "maximum"):
        if name in schema and not _is_number(schema[name]):
            raise SchemaError(f"{path}: {name} must be a number")
    if "pattern" in schema:
        _pattern(schema["pattern"], path)
    if "uniqueItems" in schema and not isinstance(schema["uniqueItems"], bool):
        raise SchemaError(f"{path}: uniqueItems must be a boolean")
    if "required" in schema and not all(isinstance(name, str) for name in _required_names(schema, path)):
        raise SchemaError(f"{path}: required must list field names")
    for name, sub in (_property_map(schema, path) or {}).items():
        _check_schema(sub, f"{path}.{name}")
    if isinstance(schema.get("oneOf"), list):
        for option in schema["oneOf"]:
            _check_schema(option, path)
    if "items" in schema:
        _check_schema(schema["items"], path)


def _check_schema(schema: object, path: str) -> None:
    if not isinstance(schema, dict):
        raise SchemaError(f"{path}: a schema must be a map, not {schema!r} (boolean subschemas are not in the subset)")


def _problems(schema: dict, value: object, path: str, root: dict, depth: int = 0) -> list[dict]:
    if depth > MAX_DEPTH:
        raise SchemaError(f"{path}: nesting is deeper than {MAX_DEPTH} levels")
    _check_schema(schema, path)
    schema = resolve(schema, root)
    _reject_unknown(schema, path)
    _check_values(schema, path)
    if "type" in schema:
        typed = _type_problems(schema, value, path)
        if typed:
            return typed
    found: list[dict] = []
    found.extend(_enum_problems(schema, value, path))
    found.extend(_const_problems(schema, value, path))
    if "x-format" in schema:
        found.extend(_format_problems(schema["x-format"], value, path))
    if "oneOf" in schema:
        found.extend(_one_of_problems(schema, value, path, root, depth))
    found.extend(_text_problems(schema, value, path))
    found.extend(_number_problems(schema, value, path))
    found.extend(_object_problems(schema, value, path, root, depth))
    found.extend(_array_problems(schema, value, path, root, depth))
    return found


def _identity(text: str) -> str:
    return text


def _separator_fold(text: str) -> str:
    return text.lower().replace("-", "_").replace(" ", "_")


def _single(allowed: list, probe: str, transform) -> str | None:
    hits = [item for item in allowed if isinstance(item, str) and transform(item) == probe]
    if len(hits) == 1:
        return hits[0]
    return None


def _normalize(value: str, allowed: list) -> str | None:
    base = value.strip(_WRAPPERS)
    for probe, transform in ((base, _identity), (base.lower(), str.lower), (_separator_fold(base), _separator_fold)):
        hit = _single(allowed, probe, transform)
        if hit is not None:
            return hit
    return None


def _apply_enum(schema: dict, value: object, path: str) -> object:
    allowed = _enum_values(schema, path)
    if allowed is None or not isinstance(value, str) or any(_same(value, item, path) for item in allowed):
        return value
    mapped = _normalize(value, allowed)
    if mapped is None:
        return value
    return mapped


def _choose_one_of(schema: dict, value: object, root: dict, path: str) -> tuple:
    options = schema["oneOf"]
    if not isinstance(options, list):
        raise SchemaError(f"{path}: oneOf must be a list of schemas")
    found = []
    for option in options:
        if not isinstance(option, dict):
            raise SchemaError(f"{path}: oneOf must be a list of schemas")
        candidate = _repair(option, copy.deepcopy(value), root, path)
        if not _problems(option, candidate, path, root):
            found.append(candidate)
    if len(found) == 1:
        return (found[0],)
    return ()


def _repair_fields(schema: dict, value: object, root: dict, path: str) -> None:
    if not isinstance(value, dict):
        return
    properties = _property_map(schema, path)
    extra = schema.get("additionalProperties")
    for name in list(value):
        where = f"{path}.{name}"
        if properties is not None and name in properties:
            value[name] = _repair(properties[name], value[name], root, where)
        elif isinstance(extra, dict):
            value[name] = _repair(extra, value[name], root, where)


def _repair_items(schema: dict, value: object, root: dict, path: str) -> None:
    if not isinstance(value, list) or "items" not in schema:
        return
    items = schema["items"]
    if not isinstance(items, dict):
        raise SchemaError(f"{path}: items must be a schema")
    for index, item in enumerate(value):
        value[index] = _repair(items, item, root, f"{path}[{index}]")


def _repair(schema: dict, value: object, root: dict, path: str) -> object:
    schema = resolve(schema, root)
    _reject_unknown(schema, path)
    if "oneOf" in schema:
        chosen = _choose_one_of(schema, value, root, path)
        if chosen:
            value = chosen[0]
    value = _apply_enum(schema, value, path)
    _repair_fields(schema, value, root, path)
    _repair_items(schema, value, root, path)
    return value
