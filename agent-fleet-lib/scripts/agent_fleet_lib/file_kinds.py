"""The closed list of file kinds and the schema that ships with each one.

Satisfies R-LIB-010 (docs/specs/agent-fleet-lib.md, File Envelope). The index is assets/schemas.yaml.
``load_schema`` reads a generated schema with the YAML subset reader. A schema file that reader refuses is
outside this unit: the header checks still run, and the body is not schema-checked.
"""

from __future__ import annotations

from pathlib import Path

from .assets import ASSETS_DIR, load_asset
from .yaml_subset import YamlLiteError, load as load_yaml

ROOT = ASSETS_DIR.parents[1]
_INDEX = load_asset("schemas.yaml")


def kinds() -> tuple[str, ...]:
    """Return the closed list of file kinds, in the order the index publishes them.

    pre: True
    post: isinstance(__return__, tuple) and all(isinstance(item, str) for item in __return__)
    """
    return tuple(_INDEX["kinds"])


def version(kind: str) -> int:
    """Return the schema version the tools implement for ``kind``.

    pre: isinstance(kind, str)
    post: isinstance(__return__, int) and not isinstance(__return__, bool)
    raises: ValueError
    """
    return _row(kind)["version"]


def schema_file(kind: str) -> Path:
    """Return the path of the generated schema that ships for ``kind``.

    pre: isinstance(kind, str)
    post: __return__.name.endswith("-schema.yaml")
    raises: ValueError
    """
    return ROOT / str(_row(kind)["path"])


def index() -> tuple[dict[str, object], ...]:
    """Return each index row that names a kind, its version, and its schema path.

    pre: True
    post: all({"kind", "version", "path"} <= set(row) for row in __return__)
    """
    return tuple(
        {"kind": row["kind"], "version": row["version"], "path": row["path"]} for row in _INDEX["schemas"])


def load_schema(kind: str) -> dict | None:
    """Return the generated schema of ``kind``, or None when the YAML subset cannot read that file.

    pre: isinstance(kind, str)
    post: __return__ is None or isinstance(__return__, dict)
    raises: ValueError, OSError
    """
    try:
        return load_yaml(schema_file(kind).read_text(encoding="utf-8"))
    except YamlLiteError:
        return None


def _row(kind: str) -> dict:
    """Return the index row of ``kind``, or raise ValueError when the kind is not listed."""
    for row in _INDEX["schemas"]:
        if row["kind"] == kind:
            return row
    raise ValueError(f"{kind!r} is not in the closed list of file kinds")
