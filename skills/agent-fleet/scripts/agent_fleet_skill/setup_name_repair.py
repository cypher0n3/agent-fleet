"""The safe repair of `@` in agent and fleet names of the selected configuration file.

Satisfies docs/specs/fleet-setup-check.md#the-report (name repairs replace each `@` in agent and fleet names with
`_`, update the agent references, and report the old and new names; a collision refuses the whole write) and
R-OUT-011 (a `repaired` note, or `would_create` on a dry run, with the old name in `from` and the new in `to`).
`@` is the separator of `name@fleet`, so the reader refuses it in a name.
"""

from __future__ import annotations

from pathlib import Path

from agent_fleet_lib import envelope, fleet_config
from agent_fleet_lib.errors import FleetError
from agent_fleet_lib.records import note

from .setup_report import item


def _new(name: str) -> str:
    return name.replace("@", "_")


def _renames(names: list[str]) -> dict[str, str]:
    """Return the new name of each name that holds `@`."""
    return {name: _new(name) for name in names if "@" in name}


def _collision(names: list[str], renames: dict[str, str]) -> str | None:
    """Return a description of the first rename that lands on a name already taken, or None."""
    taken = {name.lower() for name in names if name not in renames}
    for old, new in renames.items():
        if new.lower() in taken:
            return f"{old!r} would become {new!r}, which another name already has"
        taken.add(new.lower())
    return None


def _bodies(document: dict, multi: bool) -> list[dict]:
    return list(document["fleets"].values()) if multi else [document]


def _plan(document: dict, multi: bool) -> tuple[list[tuple[str, str]], str | None]:
    """Return the renames (old, new) a document needs and the first collision, if there is one."""
    found: list[tuple[str, str]] = []
    problem = None
    groups = [list(body.get("agents", {})) for body in _bodies(document, multi)]
    groups += [list(document["fleets"])] if multi else []
    for names in groups:
        renames = _renames(names)
        problem = problem or _collision(names, renames)
        found += list(renames.items())
    for body in _bodies(document, multi):
        if "@" in str(body.get("fleet", "")):
            found.append((body["fleet"], _new(body["fleet"])))
    return found, problem


def _rename_keys(mapping: dict, renames: dict[str, str]) -> None:
    held = list(mapping.items())
    mapping.clear()
    for key, value in held:
        mapping[renames.get(key, key)] = value


def _apply(document: dict, multi: bool) -> None:
    if multi:
        _rename_keys(document["fleets"], _renames(list(document["fleets"])))
    for body in _bodies(document, multi):
        renames = _renames(list(body.get("agents", {})))
        _rename_keys(body.get("agents", {}), renames)
        for entry in body.get("agents", {}).values():
            if entry.get("captain") in renames:
                entry["captain"] = renames[entry["captain"]]
        if "fleet" in body:
            body["fleet"] = _new(body["fleet"])


def repair(path: Path | None, dry_run: bool, notes: list[dict]) -> list[dict]:
    """Replace `@` in the names of the file at `path`; return a `config` item when the repair was refused.

    A file that cannot be read here is left for the reader to report. The whole write is refused when any
    rename collides with a name already in use.
    """
    if path is None:
        return []
    multi = path.name == "fleets.yaml"
    schema = fleet_config.FLEETS_SCHEMA if multi else fleet_config.FLEET_SCHEMA
    try:
        found, problem = _plan(envelope.load(path, schema), multi)
    except FleetError:
        return []
    if not found:
        return []
    if problem:
        return [item("config", "name-repair", "wrong", f"{path}: {problem}; nothing was written")]
    if not dry_run:
        envelope.update(path, schema, lambda document: _apply(document, multi))
    notes.extend(note("would_create" if dry_run else "repaired", file=str(path), old=old, new=new)
                 for old, new in found)
    return []
