"""The changes `fleet_backends.py` makes to the registry body: add, set, unset, limit, and remove.

Satisfies R-FLEET-142 (each change validates the whole result before it is written, `add` refuses a taken name and
names `set`, the other commands refuse an unknown name and list the known ones, `remove` refuses while an agent
entry names the backend, a limit move keeps the total), R-FLEET-143 (`add`, `remove`, and `set NAME lanes` need a
`--ruling` of a caller who is not the operator), R-FLEET-176 (an event names old and new values and never an
endpoint), docs/specs/state-machines-agent-fleet.md#backend-status (a status moves only along the `BACKEND` table, the
operator may override any status, and the quartermaster role does not set `suspect`).

Every function changes the body where it stands and returns the `Change` of each thing it did; the caller holds the
file's lock, checks the result with `backend_registry.check`, and writes. Comments and untouched keys stay, because
the body is the commented mapping the file was read as.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

from agent_fleet_lib.errors import FleetError, UsageError, remedy
from agent_fleet_lib.machine_tables import BACKEND

from . import backend_registry

RULING = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]*:[0-9]+$")
SCALARS = ("lanes", "status", "notes", "endpoint", "type")
UNSETTABLE = ("notes", "load")
SECRET_KEYS = ("endpoint",)
SUSPECT_KEYS = ("suspect_since", "last_check_at", "consecutive_failures")


@dataclass(frozen=True)
class Change:
    """One thing a command did: the event to log, and the changes its result record shows."""

    event: str
    data: dict
    changes: list[dict] = field(default_factory=list)


@dataclass(frozen=True)
class Stamp:
    """Who changed a status and when: the address and the instant the registry records (R-STATE-068)."""

    by: str
    at: str


def _pair(name: str, label: str, old: object, new: object) -> dict:
    return {"field": f"{name}.{label}", "old": old, "new": new}


def entry_of(body: Mapping, name: str) -> dict:
    """Return the entry called `name`, or raise an error that lists the known names."""
    found = next((entry for entry in body["backends"] if entry["name"] == name), None)
    if found is None:
        raise FleetError("record_not_found", f"there is no backend {name!r}", subject=name,
                         candidates=[entry["name"] for entry in body["backends"]])
    return found


def ruling_of(text: object, needed: bool) -> str | None:
    """Return the ruling `<log-id>:<number>`; refuse a missing one when `needed` and a malformed one always."""
    if text is None:
        if needed:
            raise UsageError("this change needs --ruling LOG:N when the caller is not the operator", subject="ruling")
        return None
    if not isinstance(text, str) or not RULING.fullmatch(text):
        raise UsageError(f"--ruling {text!r} must look like LOG:N, such as quartermaster:12", subject="ruling")
    return text


def _event(name: str, backend: str, ruling: str | None, **data: object) -> tuple[str, dict]:
    return name, {"backend": backend, **{key: value for key, value in data.items() if value is not None},
                  **({"ruling": ruling} if ruling else {})}


def add(body: dict, name: str, values: Mapping, stamp: Stamp, ruling: str | None) -> list[Change]:
    """Add a new entry; a taken name is refused and `set` is named."""
    if any(entry["name"] == name for entry in body["backends"]):
        raise FleetError("field_conflict", f"the backend {name!r} exists; change it with set", subject=name,
                         remedies=[remedy("change the existing entry", ["fleet_backends.py", "set", name])])
    entry: dict = {"name": name, "type": values["type"], "lanes": values["lanes"],
                   "status": values.get("status") or "available"}
    for key in ("endpoint", "models", "tuis", "notes"):
        if values.get(key):
            entry[key] = values[key]
    entry["set_by"], entry["set_at"] = stamp.by, stamp.at
    body["backends"].append(entry)
    event, data = _event("backend_add", name, ruling, type=entry["type"])
    return [Change(event, data, [_pair(name, "entry", None, "created")])]


def _pairs_of(name: str, key: str, old: object, new: object) -> list[dict]:
    return [_pair(name, key, None if key in SECRET_KEYS and old is not None else old,
                  None if key in SECRET_KEYS else new)]


def _set_scalar(entry: dict, key: str, value: object, ruling: str | None) -> Change:
    old = entry.get(key)
    entry[key] = value
    event, data = _event("backend_set", entry["name"], ruling, field=key,
                         old=None if key in SECRET_KEYS else old, new=None if key in SECRET_KEYS else value)
    return Change(event, data, _pairs_of(entry["name"], key, old, value))


def apply_status(entry: dict, requested: str, extras: Mapping, stamp: Stamp, operator: bool) -> Change | None:
    """Move the entry to `requested` along the status table; the operator may move it anywhere.

    The quartermaster role never sets `suspect`, and `reserved` and `away` carry their own `reserved_for` and
    `away_until`; leaving a status drops the keys that belong to it. A status that is already set, and holds no
    keys of its own, is not a change: the result is None.
    """
    old = entry["status"]
    if old == requested and requested in ("available", "suspect"):
        return None
    if not operator and requested == "suspect":
        raise FleetError("status_not_allowed", f"the status {requested} is set by the fleet monitor or the operator, "
                         "not by the quartermaster role", subject=entry["name"], status=requested)
    if operator:
        entry["status"] = requested
    else:
        BACKEND.transition(entry, requested, field="status", subject=entry["name"])
    for key in ("reserved_for", "away_until", *SUSPECT_KEYS):
        entry.pop(key, None)
    for key, wanted in (("reserved_for", "reserved"), ("away_until", "away")):
        if requested == wanted:
            entry[key] = extras.get(key)
    if requested == "suspect":
        entry["suspect_since"], entry["consecutive_failures"] = stamp.at, 0
    entry["set_by"], entry["set_at"] = stamp.by, stamp.at
    event, data = _event("backend_set", entry["name"], None, field="status", old=old, new=requested)
    return Change(event, data, [_pair(entry["name"], "status", old, requested)])


def set_value(body: dict, name: str, key: str, value: object, stamp: Stamp, caller: Mapping) -> list[Change]:
    """Change one setting: a scalar, the `models`, `tuis`, or `load` lists, or the status with its own keys.

    `caller` holds `operator` (bool), `ruling`, and for a status the `reserved_for` and `away_until` values.
    """
    entry = entry_of(body, name)
    if key == "status":
        done = apply_status(entry, str(value), caller, stamp, bool(caller.get("operator")))
        return [done] if done else []
    if key == "lanes":
        ruling_of(caller.get("ruling"), not caller.get("operator"))
        value = _count(value, "lanes", 1)
    elif key in ("models", "tuis", "load"):
        pass
    elif key not in SCALARS:
        raise UsageError(f"set KEY is one of {', '.join((*SCALARS, 'models', 'tuis', 'load'))}", subject="key")
    return [_set_scalar(entry, key, value, caller.get("ruling"))]


def _count(value: object, label: str, minimum: int) -> int:
    try:
        number = int(str(value))
    except ValueError as error:
        raise UsageError(f"{label} must be a whole number", subject=label) from error
    if number < minimum:
        raise UsageError(f"{label} must be at least {minimum}", subject=label)
    return number


def count_of(value: object, label: str, minimum: int = 0) -> int:
    """Return `value` as a whole number of at least `minimum`, or raise a usage error naming `label`."""
    return _count(value, label, minimum)


def unset(body: dict, name: str, key: str) -> list[Change]:
    """Clear an optional setting: `notes` or `load`."""
    entry = entry_of(body, name)
    if key not in UNSETTABLE:
        raise UsageError(f"unset KEY is one of {', '.join(UNSETTABLE)}", subject="key")
    old = entry.pop(key, None)
    event, data = _event("backend_unset", name, None, field=key, old=old)
    return [Change(event, data, [_pair(name, key, old, None)])]


def _limits(entry: dict) -> list:
    return entry.setdefault("lane_limits", [])


def _find_limit(entry: dict, holder: str) -> dict | None:
    return next((item for item in entry.get("lane_limits", []) if item["holder"] == holder), None)


def _check_within(entry: dict, lanes: int) -> None:
    if lanes > entry["lanes"]:
        raise FleetError("validation_failed", f"a limit of {lanes} is above the {entry['lanes']} lanes of "
                         f"{entry['name']}", subject=entry["name"], lanes=entry["lanes"])


def set_limit(body: dict, name: str, holder: str, lanes: int, ruling: str) -> list[Change]:
    """Set or replace one fleet's limit on the backend."""
    entry = entry_of(body, name)
    _check_within(entry, lanes)
    found = _find_limit(entry, holder)
    old = found["lanes"] if found else None
    if found:
        found["lanes"], found["ruling"] = lanes, ruling
    else:
        _limits(entry).append({"holder": holder, "lanes": lanes, "ruling": ruling})
    event, data = _event("backend_limit_set", name, ruling, fleet=holder, old=old, new=lanes)
    return [Change(event, data, [_pair(name, f"limit.{holder}", old, lanes)])]


def remove_limit(body: dict, name: str, holder: str) -> list[Change]:
    """Remove one fleet's limit from the backend."""
    entry = entry_of(body, name)
    found = _find_limit(entry, holder)
    if found is None:
        raise FleetError("record_not_found", f"{holder!r} has no limit on {name}", subject=holder,
                         candidates=[item["holder"] for item in entry.get("lane_limits", [])])
    entry["lane_limits"].remove(found)
    if not entry["lane_limits"]:
        del entry["lane_limits"]
    event, data = _event("backend_limit_remove", name, None, fleet=holder, old=found["lanes"])
    return [Change(event, data, [_pair(name, f"limit.{holder}", found["lanes"], None)])]


def move_limit(body: dict, name: str, source: str, target: str, amount: int, ruling: str) -> list[Change]:
    """Lower one fleet's limit and raise another's by the same amount, so the total never changes."""
    entry = entry_of(body, name)
    lowered = _find_limit(entry, source)
    if lowered is None or lowered["lanes"] < amount:
        raise FleetError("validation_failed", f"{source!r} has {lowered['lanes'] if lowered else 'no'} lanes on "
                         f"{name}, fewer than the {amount} to move", subject=source)
    raised = _find_limit(entry, target)
    _check_within(entry, (raised["lanes"] if raised else 0) + amount)
    old_from, old_to = lowered["lanes"], raised["lanes"] if raised else None
    lowered["lanes"] -= amount
    lowered["ruling"] = ruling
    if raised:
        raised["lanes"] += amount
        raised["ruling"] = ruling
    else:
        _limits(entry).append({"holder": target, "lanes": amount, "ruling": ruling})
    return [Change(*_event("backend_limit_move", name, ruling, fleet=source, old=old_from, new=lowered["lanes"]),
                   [_pair(name, f"limit.{source}", old_from, lowered["lanes"])]),
            Change(*_event("backend_limit_move", name, ruling, fleet=target, old=old_to, new=(old_to or 0) + amount),
                   [_pair(name, f"limit.{target}", old_to, (old_to or 0) + amount)])]


def remove(body: dict, name: str, users: list[str], ruling: str | None) -> list[Change]:
    """Delete the entry; refuse while an agent entry names it, and list those agents."""
    entry = entry_of(body, name)
    if users:
        raise FleetError("field_conflict", f"the backend {name!r} is named by {', '.join(users)}", subject=name,
                         agents=users, remedies=[remedy("name another backend in those entries first")])
    body["backends"].remove(entry)
    event, data = _event("backend_remove", name, ruling, type=entry["type"])
    return [Change(event, data, [_pair(name, "entry", "present", None)])]


def validate_names(body: Mapping, agents_by_fleet: Mapping[str, Mapping | None]) -> list[dict]:
    """Return a problem for each agent whose `backend` names no registry entry, or lists several cloud entries.

    A fleet whose agents cannot be read has the value `None` and is a problem of its own.
    """
    known = {entry["name"] for entry in body["backends"]}
    registry = backend_registry.Registry(Path("."), tuple(body["backends"]))
    found = []
    for fleet, agents in agents_by_fleet.items():
        if agents is None:
            found.append({"fleet": fleet, "problem": "the agents of the fleet cannot be read"})
            continue
        for agent, entry in agents.items():
            named = entry.get("backend")
            for each in [named] if isinstance(named, str) else list(named or []):
                if each not in known:
                    found.append({"fleet": fleet, "agent": agent, "backend": each,
                                  "problem": f"the backend {each!r} is not in the registry"})
            if not named and len(registry.kind_backends(entry.get("tui"))) > 1:
                found.append({"fleet": fleet, "agent": agent, "problem": "several cloud backends list the TUI "
                              f"{entry.get('tui')!r}; the entry must name its backend"})
    return found
