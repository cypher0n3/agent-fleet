"""The closed list of file kinds and the schema that ships with each one.

Satisfies R-LIB-010 (docs/specs/agent-fleet-lib.md, File Envelope). The index is assets/schemas.yaml.
``load_schema`` reads a generated schema with the YAML subset reader. A schema that is missing or that the
reader refuses is an error that names the schema path, never a skipped check.
"""

from __future__ import annotations

from pathlib import Path

from .assets import ASSETS_DIR, load_asset
from .errors import FleetError
from .yaml_subset import load as load_yaml

ROOT = ASSETS_DIR.parents[1]
_INDEX = load_asset("schemas.yaml")
FRONT_MATTER = frozenset({"agent-fleet-message"})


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


def load_schema(kind: str) -> dict:
    """Return the generated schema of ``kind``.

    A schema file that is missing, unreadable, not the YAML subset, or not a mapping is ``file_unreadable``
    with the schema path as its subject.

    pre: isinstance(kind, str)
    post: isinstance(__return__, dict)
    raises: FleetError, ValueError
    """
    path = schema_file(kind)
    try:
        schema = load_yaml(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise FleetError("file_unreadable", subject=str(path)) from error
    if not isinstance(schema, dict):
        raise FleetError("file_unreadable", subject=str(path))
    return dict(schema)


def _row(kind: str) -> dict:
    """Return the index row of ``kind``, or raise ValueError when the kind is not listed."""
    for row in _INDEX["schemas"]:
        if row["kind"] == kind:
            return row
    raise ValueError(f"{kind!r} is not in the closed list of file kinds")
