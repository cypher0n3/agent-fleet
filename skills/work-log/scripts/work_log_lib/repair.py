"""Reading and changing the log's files with every repair reported, and the original of a repaired file kept.

Satisfies R-FLEET-094 to R-FLEET-096. The library repairs values and old keys; this module adds the key order, the
copy of the original, and the remedy for a key given under its old and its new name.
"""

from __future__ import annotations

import shutil
import tempfile
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from agent_fleet_lib import envelope, fileio, records, schema_lite, yaml_subset
from agent_fleet_lib.errors import FleetError, remedy

TOOL = "work_log"


@dataclass
class Files:
    """The files of one command: notes collects what was repaired, and moment names the copies."""

    env: Mapping[str, str]
    moment: datetime
    notes: list[dict]

    def load(self, path: Path, schema: schema_lite.Schema) -> dict:
        """Return a file's body, repaired in memory only."""
        found: list[dict] = []
        with _explained(path, schema):
            body = envelope.load(path, schema, found)
        self._report(path, [*found, *_ordered(schema, body, found)])
        return body

    def update(self, path: Path, schema: schema_lite.Schema, change: Callable[[dict], None],
               create: Callable[[], dict] | None = None) -> None:
        """Change a file under its lock; the original of a file that needed repair is copied before the write."""
        found: list[dict] = []

        def repaired(body: dict) -> None:
            found.extend(_ordered(schema, body, found))
            change(body)
            self._report(path, found)
            if found:
                self.save_copy(path)

        with _explained(path, schema):
            envelope.update(path, schema, repaired, create=create, notes=found)

    def _report(self, path: Path, found: list[dict]) -> None:
        self.notes.extend({**note, "file": str(path)} for note in found)

    def save_copy(self, path: Path) -> None:
        """Copy a file, unchanged, to the user's own temporary folder and report where."""
        folder = Path(self.env.get("TMPDIR") or tempfile.gettempdir()) / "agent-tool-repair" / TOOL
        for made in (folder.parent, folder):
            made.mkdir(mode=0o700, parents=True, exist_ok=True)
        name, number = f"{self.moment:%Y%m%dT%H%M%S%z}-{path.name}", 0
        copy = folder / name
        while copy.exists():
            number += 1
            copy = folder / f"{name}-{number}"
        copy.touch(mode=0o600)
        shutil.copyfile(path, copy)
        self.notes.append({**records.note("saved_original", file=str(copy)), "remedies": [
            remedy("move the copy to a permanent place, since the temporary folder may be cleared")]})


def _mappings(schema: dict, value: object, path: str,
              root: dict) -> Iterator[tuple[dict, yaml_subset.CommentedMap, str]]:
    """Yield every mapping of a document with its schema and its place."""
    schema = schema_lite.resolve(schema, root)
    if isinstance(value, dict):
        yield schema, value, path
        for name, item in value.items():
            yield from _mappings(schema.get("properties", {}).get(name, {}), item, f"{path}.{name}", root)
    elif isinstance(value, list):
        for index, item in enumerate(value):
            yield from _mappings(schema.get("items", {}), item, f"{path}[{index}]", root)


def _ordered(schema: schema_lite.Schema, body: dict, found: list[dict]) -> list[dict]:
    """Put each mapping's keys in the schema's order; return a note for each that a renamed key did not move."""
    renamed = {str(note.get("switch")).rpartition(".")[0] for note in found}
    notes = []
    for rules, mapping, place in list(_mappings(schema.root, body, "$", schema.root)):
        keys = [key for key in rules.get("properties", {}) if key in mapping]
        keys += [key for key in mapping if key not in keys]
        if keys == list(mapping):
            continue
        items, entries = dict(mapping), dict(mapping.entries)
        mapping.clear()
        mapping.update({key: items[key] for key in keys})
        mapping.entries.update(entries)
        if place not in renamed:
            notes.append({**records.note("repaired", switch=place), "what": "put the keys in the schema's order"})
    return notes


@contextmanager
def _explained(path: Path, schema: schema_lite.Schema) -> Iterator[None]:
    """Add the remedy to the refusal of a file that holds a key under its old and its new name."""
    try:
        yield
    except FleetError as error:
        if error.code == "file_invalid":
            document = yaml_subset.loads(fileio.read_text(path))
            error.remedies += [
                remedy(f"in {place}, keep one of the two keys {old} and {new}, and delete the other")
                for rules, mapping, place in _mappings(schema.root, document, "$", schema.root)
                for old, new in rules.get("x-key-aliases", {}).items() if old in mapping and new in mapping]
        raise
