"""The keys of the monitor state file that the budget and the notifier own, and the one way to update them.

Satisfies R-STATE-039 and R-STATE-040 (the keys `readings`, `notional`, `notes`, `notifications`, and `grants` each
have one owning module, and only it writes them, under the file's lock), R-STATE-026 (every counter a rule needs
is stored, and no rule reads the event log), R-FMT-024 (the schema is checked on load and before every write),
R-FLEET-019.

The schema nodes below are the shape of those five keys, for the monitor state file's full schema to include
(`STATE_PROPERTIES`). The interface for the state module is `StateAccess.update(key, change)`, and `update_keys`
for several keys in one write. Each takes the file's lock through `envelope.update`, hands `change` the value of
the key, and writes the file back checked against the schema the state module gives it. Until it gives one,
`PARTIAL_SCHEMA` checks these five keys and leaves every other key alone.
"""

from __future__ import annotations

import copy
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from agent_fleet_lib import envelope
from agent_fleet_lib.machine_tables import GRANT, NOTIFICATION as NOTIFICATION_MACHINE
from agent_fleet_lib.schema_lite import Schema, schema_for

KIND = "agent-fleet-monitor-state"
_INSTANT = {"type": "string", "x-format": "instant"}
_NUMBER = {"type": "number"}
_STR = {"type": "string"}


def _object(properties: dict, required: tuple[str, ...] = ()) -> dict:
    return {"type": "object", "properties": properties, "required": list(required), "additionalProperties": False}


def _nullable(node: dict) -> dict:
    return {**node, "type": [node["type"], "null"]}


def _mapping(node: dict) -> dict:
    return {"type": "object", "additionalProperties": node}


READING = _object({
    "read_at": _INSTANT, "result": {"enum": ["ok", "unreadable"]}, "dry_run": {"type": "boolean"},
    "type": {"$ref": "closed-lists#/reading_types"}, "used": _NUMBER, "start": _INSTANT, "resets": _INSTANT,
    "drift": {"$ref": "closed-lists#/drift_states"}, "early_reset": {"type": "boolean"},
    "free_resets": {"type": "integer", "minimum": 0}, "applicable": {"type": "boolean"}, "free_expires": _INSTANT,
    "error": {"$ref": "closed-lists#/meter_error_codes"}}, ("read_at", "result", "dry_run"))
READING_SLOTS = ("latest", "latest_ok", "latest_live", "latest_settled", "last_no_drift", "day_start")
POOL_READINGS = _object({**{slot: _nullable(READING) for slot in READING_SLOTS},
                         "recent": {"type": "array", "items": READING}})
SEAT = _object({"tui": _STR, "model": _STR, "effort": _STR, "started_at": _INSTANT, "used": _NUMBER,
                "resets": _INSTANT}, ("tui", "model", "effort", "started_at", "used", "resets"))
BURN_CHECK = _nullable(_object({"started_at": _INSTANT, "used": _NUMBER, "resets": _INSTANT},
                               ("started_at", "used", "resets")))
POOL_NOTIONAL = _object({
    "seats": _mapping(SEAT), "burn_check": BURN_CHECK,
    "burn": _mapping(_mapping({"type": "array", "items": _NUMBER}))})
GRANT_ENTRY = _object({"status": {"enum": list(GRANT.states)}, "started_at": _nullable(_INSTANT),
                       "baseline": _nullable(_NUMBER)}, ("status", "started_at", "baseline"))
NOTES = _object({
    "last_shown": _mapping(_INSTANT),
    "held": {"type": "array", "items": _object({"key": _STR, "at": _INSTANT,
                                                "cause": {"$ref": "closed-lists#/held_causes"}},
                                               ("key", "at", "cause"))},
    "recent": {"type": "array", "items": _object({
        "at": _INSTANT, "level": {"$ref": "closed-lists#/note_levels"},
        "result": {"$ref": "closed-lists#/notify_results"}, "sender": _STR}, ("at", "level", "result"))}},
                ("last_shown", "held", "recent"))
NOTIFICATION = _object({"state": {"enum": list(NOTIFICATION_MACHINE.states)}, "at": _INSTANT, "detail": _STR},
                       ("state", "at", "detail"))
STATE_PROPERTIES = {"readings": _mapping(POOL_READINGS), "notional": _mapping(POOL_NOTIONAL),
                    "notes": NOTES, "grants": _mapping(GRANT_ENTRY),
                    "notifications": _mapping(NOTIFICATION)}
DEFAULTS = {"readings": {}, "notional": {}, "grants": {}, "notifications": {},
            "notes": {"last_shown": {}, "held": [], "recent": []}}
PARTIAL_SCHEMA = schema_for(KIND, {"properties": STATE_PROPERTIES, "additionalProperties": True})


def empty_pool_readings() -> dict:
    """Return the readings of a pool that has none yet."""
    return {**dict.fromkeys(READING_SLOTS), "recent": []}


def empty_pool_notional() -> dict:
    """Return the notional gate's record of a pool that has none yet."""
    return {"seats": {}, "burn_check": None, "burn": {}}


@dataclass(frozen=True)
class StateAccess:
    """One monitor state file: where it is, the schema it is checked against, and how a missing one starts.

    `create` returns the body of a new file; None never creates one, so a missing file is `file_missing` (the daemon
    owns the file's start).
    """

    path: Path
    schema: Schema = PARTIAL_SCHEMA
    create: Callable[[], dict] | None = None

    def read(self) -> dict:
        """Return the file's body, or an empty one when the file does not exist yet."""
        return envelope.load(self.path, self.schema) if self.path.exists() else {}

    def update(self, key: str, change: Callable[[dict], None]) -> dict:
        """Change one key under the file's lock and write the file; return the key's new value.

        `change` gets the key's current value, or its default, and changes it where it stands.
        """
        return self.update_keys(lambda values: change(values[key]), key)[key]

    def update_keys(self, change: Callable[[dict], None], *keys: str) -> dict:
        """Change several keys in one write under the file's lock; return their new values.

        `change` gets a mapping from each named key to its current value, or its default.
        """
        def apply(body: dict) -> None:
            change({key: body.setdefault(key, copy.deepcopy(DEFAULTS[key])) for key in keys})

        body = envelope.update(self.path, self.schema, apply, self.create)
        return {key: body[key] for key in keys}
