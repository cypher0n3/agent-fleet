"""A validator for the JSON Schema subset the tool-maintained files are written in.

Satisfies R-FMT-024 (one schema per file type, checked on every load and before every write), R-FMT-021 (an id
counter is declared with the annotation `x-id-counter: true`), R-FMT-014 and R-FMT-018 (the extension
`x-format`: `instant` or `address`), R-STATE-006 (an enum rejects a value outside the closed list, naming it),
and the Schema Subset of `docs/specs/yaml-lite.md`.

A schema describes the whole file: `schema` is a `const` integer and `kind` a `const` string, both required
(`schema_for` builds that wrapper around a body schema). The subset is `type` (one name or a list, over
`object`, `array`, `string`, `integer`, `number`, `boolean`, `null`), `enum`, `const`, `properties`,
`required`, `additionalProperties`, `items`, `uniqueItems`, `minLength`, `maxLength`, `pattern`, `minimum`,
`maximum`, `oneOf`, `$defs` and `$ref`, and the annotations `$schema`, `$id`, `$comment`, `title`,
`description`, `default`, `examples`, and `format`. A keyword outside the subset raises `SchemaError` when
validation reaches it.

Extensions, all with an `x-` prefix: `x-format` asserts `instant` or `address`; `x-id-counter`, `x-aliases`
(the alias dictionary domain of a closed value), `x-key-aliases` (stored key synonyms of an object, synonym to
key), and `x-exact` (a closed value that repair never corrects by a close match) annotate. `$ref` also takes
`closed-lists#/<name>`, which is an enum of that list in `assets/closed-lists.yaml`, so no schema copies a closed
list.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from . import yaml_subset
from .closed_lists import ALL
from .errors import FleetError, remedy
from .file_kinds import SCHEMA_VERSIONS, check_kind
from .fileio import read_text
from .address import parse_address
from .time_forms import parse

MAX_PROBLEMS = 20
CLOSED_REF = "closed-lists#/"
ANNOTATIONS = frozenset({"$schema", "$id", "$comment", "title", "description", "default", "examples", "format",
                         "$defs", "x-id-counter", "x-aliases", "x-key-aliases", "x-exact"})
KEYWORDS = ANNOTATIONS | {"type", "enum", "const", "properties", "required", "additionalProperties", "items",
                          "uniqueItems", "minLength", "maxLength", "pattern", "minimum", "maximum", "oneOf", "$ref",
                          "x-format"}
TYPES = {
    "object": lambda v: isinstance(v, dict), "array": lambda v: isinstance(v, list),
    "string": lambda v: isinstance(v, str), "boolean": lambda v: isinstance(v, bool),
    "null": lambda v: v is None,
    "integer": lambda v: isinstance(v, int) and not isinstance(v, bool) or isinstance(v, float) and v.is_integer(),
    "number": lambda v: isinstance(v, (int, float)) and not isinstance(v, bool),
}


class SchemaError(ValueError):
    """A schema uses a keyword outside the subset, or a reference that cannot be followed."""


class SchemaValidationError(ValueError):
    """The first failure of `validate`: the JSON path of the failing value and the problem record."""

    def __init__(self, problem: dict) -> None:
        super().__init__(f"{problem['path']}: {problem['problem']}")
        self.problem = problem


@dataclass(frozen=True)
class Schema:
    """The format of one file type: its kind, its integer version, and the schema of the whole file."""

    kind: str
    version: int
    root: dict


def _problem(path: str, problem: str, **fields: object) -> dict:
    return {"path": path, "problem": problem, **fields}


def resolve(schema: dict, root: dict) -> dict:
    """Follow `$ref` pointers until the schema names no other; `closed-lists#/name` is an enum of that list.

    The keywords written beside a `$ref`, such as `x-aliases` and `default`, are kept and win over the target's.
    """
    seen: set[str] = set()
    beside: dict = {}
    while "$ref" in schema:
        beside = {**{key: value for key, value in schema.items() if key != "$ref"}, **beside}
        ref = schema["$ref"]
        if ref in seen:
            raise SchemaError(f"the reference {ref!r} loops")
        seen.add(ref)
        if ref.startswith(CLOSED_REF):
            name = ref[len(CLOSED_REF):]
            if name not in ALL:
                raise SchemaError(f"{ref!r} names no closed list")
            schema = {"enum": list(ALL[name])}
            continue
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
        schema = target
    return {**schema, **beside} if beside else schema


def _type_problems(schema: dict, value: object, path: str) -> list[dict]:
    names = schema["type"] if isinstance(schema["type"], list) else [schema["type"]]
    for name in names:
        if name not in TYPES:
            raise SchemaError(f"{path}: {name!r} is not a type of the subset")
    if any(TYPES[name](value) for name in names):
        return []
    return [_problem(path, "wrong_type", expected=schema["type"])]


def _format_problems(kind: str, value: object, path: str) -> list[dict]:
    if kind not in ("instant", "address"):
        raise SchemaError(f"{path}: x-format {kind!r} is not instant or address")
    if not isinstance(value, str):
        return []
    try:
        parse(value) if kind == "instant" else parse_address(value)
    except FleetError:
        return [_problem(path, f"bad_{kind}")]
    return []


def _text_problems(schema: dict, value: str, path: str) -> list[dict]:
    found = []
    if "minLength" in schema and len(value) < schema["minLength"]:
        found.append(_problem(path, "too_short", minimum=schema["minLength"]))
    if "maxLength" in schema and len(value) > schema["maxLength"]:
        found.append(_problem(path, "too_long", maximum=schema["maxLength"]))
    if "pattern" in schema and not re.search(schema["pattern"], value):
        found.append(_problem(path, "pattern_mismatch", pattern=schema["pattern"]))
    return found


def _number_problems(schema: dict, value: float, path: str) -> list[dict]:
    found = []
    if "minimum" in schema and value < schema["minimum"]:
        found.append(_problem(path, "too_small", minimum=schema["minimum"]))
    if "maximum" in schema and value > schema["maximum"]:
        found.append(_problem(path, "too_large", maximum=schema["maximum"]))
    return found


def _object_problems(schema: dict, value: dict, path: str, root: dict) -> list[dict]:
    properties = schema.get("properties", {})
    found = [_problem(f"{path}.{name}", "missing_field") for name in schema.get("required", ()) if name not in value]
    for name, item in value.items():
        where = f"{path}.{name}"
        if name in properties:
            found.extend(_problems(properties[name], item, where, root))
        elif schema.get("additionalProperties") is False:
            twin = schema.get("x-key-aliases", {}).get(name)
            found.append(_problem(where, "unknown_field", same_as=f"{path}.{twin}") if twin in value
                         else _problem(where, "unknown_field"))
        elif isinstance(schema.get("additionalProperties"), dict):
            found.extend(_problems(schema["additionalProperties"], item, where, root))
    return found


def _array_problems(schema: dict, value: list, path: str, root: dict) -> list[dict]:
    found = []
    if "items" in schema:
        for index, item in enumerate(value):
            found.extend(_problems(schema["items"], item, f"{path}[{index}]", root))
    if schema.get("uniqueItems") and any(value[index] in value[:index] for index in range(len(value))):
        found.append(_problem(path, "not_unique"))
    return found


def _problems(schema: dict, value: object, path: str, root: dict) -> list[dict]:
    schema = resolve(schema, root)
    unknown = set(schema) - KEYWORDS
    if unknown:
        raise SchemaError(f"{path}: the keywords {sorted(unknown)} are outside the schema subset")
    found: list[dict] = []
    if "type" in schema:
        found = _type_problems(schema, value, path)
        if found:
            return found
    if "enum" in schema and value not in schema["enum"]:
        found.append(_problem(path, "not_in_list", value=value))
    if "const" in schema and value != schema["const"]:
        found.append(_problem(path, "not_const", expected=schema["const"]))
    if "x-format" in schema:
        found.extend(_format_problems(schema["x-format"], value, path))
    if "oneOf" in schema:
        matched = sum(not _problems(option, value, path, root) for option in schema["oneOf"])
        if matched != 1:
            found.append(_problem(path, "one_of", matched=matched))
    if isinstance(value, str):
        found.extend(_text_problems(schema, value, path))
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        found.extend(_number_problems(schema, value, path))
    if isinstance(value, dict):
        found.extend(_object_problems(schema, value, path, root))
    if isinstance(value, list):
        found.extend(_array_problems(schema, value, path, root))
    return found


def matches(schema: dict, value: object, root: dict) -> bool:
    """Return whether `value` has no failure against `schema`, whose references are read from `root`."""
    return not _problems(schema, value, "$", root)


def iter_errors(instance: object, schema: dict) -> list[dict]:
    """Return every failure of instance against schema, each a record of its JSON path (`$`) and a problem."""
    return _problems(schema, instance, "$", schema)


def validate(instance: object, schema: dict) -> None:
    """Raise `SchemaValidationError` for the first failure of instance against schema."""
    found = iter_errors(instance, schema)
    if found:
        raise SchemaValidationError(found[0])


def schema_for(kind: str, body: dict) -> Schema:
    """Return the whole-file schema of `kind`: `schema` and `kind` as required constants beside the body's keys.

    `body` is an object schema (`properties`, `required`, `additionalProperties`, `$defs`); its version comes
    from the schema index.
    """
    version = SCHEMA_VERSIONS[check_kind(kind)]
    properties = {"schema": {"const": version}, "kind": {"const": kind}, **body.get("properties", {})}
    root = {**body, "type": "object", "properties": properties,
            "required": ["schema", "kind", *body.get("required", [])]}
    return Schema(kind, version, root)


def load_schema(path: Path) -> Schema:
    """Read a whole-file schema (YAML or JSON) and check that its `schema` and `kind` constants match the index."""
    root = yaml_subset.loads(read_text(path))
    constants = root.get("properties", {})
    kind = constants.get("kind", {}).get("const")
    version = constants.get("schema", {}).get("const")
    missing = {"schema", "kind"} - set(root.get("required", ()))
    if kind is None or version != SCHEMA_VERSIONS[check_kind(kind)] or missing:
        raise SchemaError(f"{path}: the schema must require `schema` as the current version and `kind` as a kind")
    return Schema(kind, version, root)


def check(schema: Schema, document: object, subject: str, code: str = "validation_failed") -> None:
    """Raise an error naming `subject` with up to MAX_PROBLEMS problem paths when the whole file breaks the schema.

    The code is `validation_failed` for a value about to be written, and `file_invalid` for a stored file.
    """
    found = iter_errors(document, schema.root)
    if found:
        twins = [remedy(f"remove one of the keys {item['path']} and {item['same_as']}")
                 for item in found if "same_as" in item]
        raise FleetError(code, f"{subject} does not match the {schema.kind} schema", subject=subject,
                         problem_count=len(found), problems=found[:MAX_PROBLEMS], remedies=twins)
