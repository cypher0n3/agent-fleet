"""The `agents` map: the checks of an entry and of the map, and the changes `entry add`, `set`, `unset`, `remove` make.

Satisfies R-FLEET-126 to R-FLEET-129 (the entry fields, `tui` in the merged TUIs, a
`model` or `effort` the TUI has no template for is an error), R-FLEET-020 and R-FLEET-138 (every change goes through
the one validating writer: the whole map is checked after the change and a failed check changes nothing), R-PEER-008
and R-PEER-009 (peers of a lane name one captain and one role, a lane value matches its folder, a lane is not an agent
name), R-ROLE-009 (a reserved name is no map key: refused by the reader on load and here on `add`), R-ROLE-004 (an
unknown role is an error), R-ROLE-011 (`lifetime`).

The checks return problems, each a record of `agent`, `rule`, and `message`, so one run reports every error.
"""

from __future__ import annotations

from pathlib import Path

from agent_fleet_lib import envelope, fleet_config, identity
from agent_fleet_lib.errors import FleetError, UsageError, remedy
from agent_fleet_lib.fleet_config import FleetConfig
from agent_fleet_lib.records import change

from . import roles, tuis

SETTABLE = ("purpose", "tui", "model", "effort", "backend", "captain", "args", "lane", "lifetime", "role",
            "specializations", "seat_dir")
REQUIRED = ("purpose", "tui")


def _problem(agent: str | None, rule: str, message: str) -> dict:
    return {"agent": agent, "rule": rule, "message": message}


def _entry_problems(config: FleetConfig, known: dict, key: str, entry: dict) -> list[dict]:
    found: list[tuple[str, str]] = []
    if entry["tui"] not in known:
        found.append(("unknown_tui", f"the TUI {entry['tui']!r} is not defined; known: {sorted(known)}"))
    if "captain" in entry and config.entry_key(entry["captain"]) is None:
        found.append(("unknown_captain", f"the captain {entry['captain']!r} is not in the agents map"))
    if entry.get("lane") and config.entry_key(entry["lane"]) is not None:
        found.append(("lane_is_agent", f"the lane {entry['lane']!r} is also the name of the agent "
                                       f"{config.entry_key(entry['lane'])!r}"))
    found += [("setting_unsupported", text) for text in tuis.check_settings(known, entry, key)]
    return [_problem(key, rule, message) for rule, message in found]


def _lane_problems(config: FleetConfig) -> list[dict]:
    lanes: dict[str, list[str]] = {}
    for key, entry in config.agents.items():
        if entry.get("lane"):
            lanes.setdefault(entry["lane"], []).append(key)
    found = []
    for lane, peers in sorted(lanes.items()):
        captains = {str(config.agents[peer].get("captain")).lower() for peer in peers}
        if len(captains) > 1:
            found.append(_problem(None, "lane_captains", f"the peers of the lane {lane!r} name different captains"))
    return found


def folder_map(config: FleetConfig) -> dict[str, tuple[str | None, Path]]:
    """Return each existing agent folder by name, with its lane (or None) and its path."""
    root = config.work_root / config.root
    if not root.is_dir():
        return {}
    folders: dict[str, tuple[str | None, Path]] = {}
    for path in sorted(root.iterdir()):
        if path.is_dir() and path.name.startswith("+"):
            folders.update({child.name: (path.name[1:], child) for child in sorted(path.iterdir()) if child.is_dir()})
        elif path.is_dir() and not path.name.startswith(("_", ".")):
            folders[path.name] = (None, path)
    return folders


def _folder_problems(config: FleetConfig) -> list[dict]:
    """Compare each existing agent folder's lane with the entry's, and report a folder that has no entry."""
    found = []
    for name, (lane, _path) in folder_map(config).items():
        key = config.entry_key(name)
        if key is None:
            found.append(_problem(None, "unlisted_folder", f"the folder of {name!r} has no entry in the agents map"))
        elif (config.agents[key].get("lane") or None) != lane:
            found.append(_problem(key, "lane_folder", f"the lane of {key} is {config.agents[key].get('lane')!r} but "
                                                      f"its folder is in {lane!r}"))
    return found


def problems(config: FleetConfig, folders: bool = True) -> list[dict]:
    """Return every problem of the `agents` map, the roles, `relays`, and `routine_work`; an empty list is a pass.

    `folders` adds the comparison with the agent folders on disk, which a change to the map does not make worse.
    """
    known = tuis.merged(config)
    found = [item for key, entry in config.agents.items() for item in _entry_problems(config, known, key, entry)]
    found += _lane_problems(config) + (_folder_problems(config) if folders else [])
    try:
        found += [_problem(None, "role", text) for text in roles.check_entry_roles(config)]
    except FleetError as error:
        found.append(_problem(None, "role", error.message))
    for rule, read in (("relays", roles.relays), ("routine_work", roles.routine_work)):
        try:
            read(config)
        except FleetError as error:
            found.append(_problem(None, rule, error.message))
    return found


def _checked(config: FleetConfig, body: dict, before: list[dict]) -> None:
    """Refuse a change that adds a problem to the `agents` map, so one that breaks it is never written.

    A problem the map already had does not block a change, so the entry that has it can still be fixed or removed.
    """
    found = [item for item in problems(FleetConfig(config.work_root, config.path, config.fleet, body), False)
             if item not in before]
    if found:
        raise FleetError("validation_failed", f"the change adds {len(found)} problems to the agents map",
                         subject="agents", problems=found)


def _find(body: dict, name: str) -> str:
    key = next((item for item in body.get("agents", {}) if item.lower() == name.lower()), None)
    if key is None:
        raise FleetError("agent_not_found", f"{name!r} is not in the agents map", subject=name,
                         candidates=sorted(body.get("agents", {}))[:8])
    return key


def _rename(body: dict, old: str, new: str) -> list[dict]:
    """Rename the key `old` to `new` in place, keep its place in the map, and move the `captain` values naming it."""
    agents = body["agents"]
    if new == old:
        raise FleetError("invalid_input", f"{new!r} is already the name of the agent", subject=new)
    if any(item.lower() == new.lower() and item != old for item in agents):
        raise FleetError("config_conflict", f"{new!r} already has an entry", subject=new)
    if any(entry.get("lane") == new for entry in agents.values()):
        raise FleetError("config_conflict", f"{new!r} is the name of a lane", subject=new)
    held = list(agents.items())
    agents.clear()
    changes = [change("name", old, new)]
    for key, entry in held:
        if str(entry.get("captain") or "").lower() == old.lower():
            changes.append(change(f"{new if key == old else key}.captain", entry["captain"], new))
            entry["captain"] = new
        agents[new if key == old else key] = entry
    return changes


def apply(config: FleetConfig, body: dict, action: str, name: str, fields: dict, key: str | None) -> list[dict]:
    """Change `body` as `action` says, check the whole map, and return the changed fields (old and new).

    `add` takes `fields`; `set` takes `key` and `fields[key]`; `unset` takes `key`; `remove` takes neither. A refused
    change raises before anything is written.
    """
    identity.check_agent_name(name.lower())
    before = problems(FleetConfig(config.work_root, config.path, config.fleet, body), False)
    agents = body.setdefault("agents", {})
    if action == "add":
        if any(item.lower() == name.lower() for item in agents):
            raise FleetError("config_conflict", f"{name!r} already has an entry", subject=name)
        missing = [item for item in REQUIRED if item not in fields]
        if missing:
            raise UsageError(f"entry add needs {', '.join('--' + item for item in missing)}", subject=name)
        agents[name] = {item: fields[item] for item in SETTABLE if item in fields}
        changes = [change(item, None, value) for item, value in agents[name].items()]
    elif action == "remove":
        old = agents.pop(_find(body, name))
        changes = [change(item, value, None) for item, value in old.items()]
    elif action == "rename":
        identity.check_agent_name(str(fields["new"]).lower())
        changes = _rename(body, _find(body, name), str(fields["new"]))
    else:
        entry = agents[_find(body, name)]
        if action == "set":
            changes = [change(key, entry.get(key), fields[key])]
            entry[key] = fields[key]
        else:
            if key in REQUIRED:
                raise UsageError(f"{key} is required and cannot be unset", subject=key)
            changes = [change(key, entry.pop(key, None), None)]
    _checked(config, body, before)
    return changes


def _schema(path: Path):
    """Return the schema of the selected file: the multi-fleet file or the single-fleet one."""
    return fleet_config.FLEETS_SCHEMA if path.name == "fleets.yaml" else fleet_config.FLEET_SCHEMA


def write(config: FleetConfig, action: str, name: str, fields: dict, key: str | None, dry_run: bool) -> list[dict]:
    """Change the selected file with `apply`; a dry run checks the change and writes nothing."""
    path = config.path
    if path is None:
        raise FleetError("config_missing", "no fleet configuration file is selected; create one in the agent root",
                         subject="config", remedies=[remedy("create fleet-config.yaml in the agent root")])
    schema = _schema(path)
    changes: list[dict] = []

    def edit(document: dict) -> None:
        body = document["fleets"][config.fleet] if path.name == "fleets.yaml" else document
        changes.extend(apply(config, body, action, name, fields, key))

    if dry_run:
        edit(envelope.load(path, schema))
    else:
        envelope.update(path, schema, edit)
    return changes
