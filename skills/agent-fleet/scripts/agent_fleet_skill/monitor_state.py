"""The monitor state file: one for each fleet, each top-level key written only by its owning module.

Satisfies R-STATE-039 (one state file for each fleet, kind `agent-fleet-monitor-state`), R-STATE-040 (every key has
an owning module, or a stated owner for each part of it; a write that touches another module's key is refused as
an `internal_error`, so the ownership is code and not a comment), R-FMT-024 (the schema is checked on load and
before every write), and R-STATE-001 to R-STATE-004 (every write is under the file's lock, by `envelope.update`).

The schema is `assets/monitor-state-schema.yaml`. Ownership, from
docs/specs/file-formats-agent-fleet.md#monitor-state-file:

- `WHOLE` names the module that owns a key as a whole.
- `FIELDS` names the fields of the existing records of a key that a second module may change, and nothing else.
- `EXCLUDED` names the fields of the records of a key that its owner may not change (the seat's `session`).
- `degraded` is split by the component in its record key (`fleet-monitor.<condition>`, `seat-watch.<condition>`).
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from agent_fleet_lib import envelope, file_kinds
from agent_fleet_lib.errors import FleetError
from agent_fleet_lib.schema_lite import Schema, load_schema

from . import owned_state, state_paths

KIND = "agent-fleet-monitor-state"
_BASE = load_schema(file_kinds.schema_file(KIND))
SCHEMA = Schema(_BASE.kind, _BASE.version, {
    **_BASE.root, "properties": {**_BASE.root["properties"], **owned_state.STATE_PROPERTIES}})

WHOLE = {
    "heartbeat": "fleet_monitor", "daemon": "fleet_monitor", "seats": "seat_watch", "seat_anchor": "fleet_monitor",
    "captains": "fleet_monitor",
    "checks": "fleet_monitor", "wakes": "fleet_monitor", "episodes": "fleet_monitor", "degraded": None,
    "notifications": "fleet_notify", "readings": "meter_reader", "notional": "fleet_monitor_policy",
    "notes": "fleet_notify", "send_exceptions": "event_log", "grants": "fleet_backends",
}
FIELDS = {
    ("fleet_agents", "seats"): frozenset({"session"}),
    ("fleet_monitor", "seats"): frozenset({"output_hash", "pane", "since", "watch"}),
    ("event_log", "wakes"): frozenset({"state", "outcome"}),
    ("event_log", "checks"): frozenset({"state", "outcome", "flagged", "reset_outcome"}),
}
EXCLUDED = {"seats": frozenset({"session"})}
# A second writer may start a record only with these exact values: `fleet_agents` records the session of a seat the
# watch has not seen yet, with the seat's `state` unknown.
CREATED = {("fleet_agents", "seats"): {"state": "unknown"}}
DEGRADED_PREFIX = {"fleet_monitor": "fleet-monitor.", "fleet_notify": "notifier.", "seat_watch": "seat-watch."}
OWNERS = frozenset(WHOLE.values()) - {None} | {owner for owner, _ in FIELDS} | set(DEGRADED_PREFIX)
_UNOWNED = ("meta", "schema", "kind")


def new_body(at: str) -> dict:
    """Return the body of a new state file: every map empty, `meta` set to `at`."""
    return {
        "meta": {"created": at, "updated": at}, "seats": {}, "captains": {}, "checks": {}, "wakes": {},
        "episodes": {"hung_pane": {}, "missing_captain": {}, "board_unparsable": {}}, "degraded": {},
        "notifications": {}, "readings": {},
        "notional": {}, "notes": {"last_shown": {}, "held": [], "recent": []}, "send_exceptions": {}, "grants": {},
    }


def plain(value: object) -> object:
    """Return value as plain dicts and lists, so two states compare without their layout."""
    if isinstance(value, dict):
        return {key: plain(item) for key, item in value.items()}
    if isinstance(value, list):
        return [plain(item) for item in value]
    return value


def _changed_fields(before: dict, after: dict) -> set[str]:
    return {name for name in {*before, *after} if before.get(name) != after.get(name)}


def _refuse(owner: str, key: str, why: str) -> FleetError:
    return FleetError("internal_error", f"{owner} may not change {key} of the monitor state file: {why}",
                      subject=key, owner=owner)


def _check_excluded(owner: str, key: str, before: dict, after: dict, excluded: frozenset[str]) -> None:
    """A whole-key owner may not change the excluded fields of a record, nor start one holding them."""
    for name in set(before) | set(after):
        if name in before and name in after:
            touched = _changed_fields(before[name], after[name]) & excluded
        else:
            touched = set(after.get(name, {})) & excluded
        if touched:
            raise _refuse(owner, f"{key}.{name}", f"the fields {sorted(touched)} belong to another module")


def _check_fields(owner: str, key: str, before: dict, after: dict, allowed: frozenset[str]) -> None:
    """A second writer changes only the allowed fields of records, and starts one only where `CREATED` says."""
    if set(before) - set(after):
        raise _refuse(owner, key, "it may not remove a record")
    starting = CREATED.get((owner, key))
    for name in set(after) - set(before):
        if starting is None:
            raise _refuse(owner, key, "it may change fields of existing records only")
        if set(after[name]) - allowed - set(starting) or any(after[name].get(item) != value
                                                             for item, value in starting.items()):
            raise _refuse(owner, f"{key}.{name}", f"it may start a record only as {starting} with {sorted(allowed)}")
    for name, record in before.items():
        stray = _changed_fields(record, after[name]) - allowed
        if stray:
            raise _refuse(owner, f"{key}.{name}", f"only {sorted(allowed)} may change, not {sorted(stray)}")


def check_owner(owner: str, before: dict, after: dict) -> None:
    """Raise `internal_error` unless every difference between two plain bodies is the owner's to make."""
    if owner not in OWNERS:
        raise ValueError(f"{owner!r} is not an owning module")
    for key in _changed_fields(before, after):
        old, new = before.get(key, {}), after.get(key, {})
        if key in _UNOWNED:
            continue
        if key == "degraded":
            stray = sorted(name for name in _changed_fields(old, new)
                           if not name.startswith(DEGRADED_PREFIX.get(owner, "\0")))
            if stray:
                raise _refuse(owner, key, f"the conditions {stray} belong to the other component")
        elif WHOLE.get(key) == owner:
            if key in EXCLUDED:
                _check_excluded(owner, key, old, new, EXCLUDED[key])
        elif (owner, key) in FIELDS:
            _check_fields(owner, key, old, new, FIELDS[(owner, key)])
        else:
            raise _refuse(owner, key, f"its owner is {WHOLE.get(key)}")


def load(path: Path, notes: list[dict] | None = None) -> dict:
    """Return the body of the state file, checked against its schema; a missing file is `file_missing`."""
    return envelope.load(path, SCHEMA, notes)


def update(path: Path, owner: str, change: Callable[[dict], None], at: str, notes: list[dict] | None = None) -> dict:
    """Change the state file under its lock as `owner`, starting a new file when none exists; return the new body.

    The change is checked against the keys the owner may write before anything is written, and `meta.updated`
    is set to `at`. A refused change leaves the file as it was.
    """
    def checked(body: dict) -> None:
        before = plain(body)
        change(body)
        check_owner(owner, before, plain(body))
        body["meta"]["updated"] = at

    state_paths.ensure_folder(path, notes)
    return envelope.update(path, SCHEMA, checked, lambda: new_body(at), notes)


def access(path: Path, now: Callable[[], str]) -> owned_state.StateAccess:
    """Return the budget and notifier modules' access to the state file: the full schema, a new file made on demand.

    `now` gives the stored instant a new file's `meta` starts at.
    """
    return owned_state.StateAccess(path, SCHEMA, lambda: new_body(now()))
