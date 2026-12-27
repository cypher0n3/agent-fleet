"""The budget watch file: the watch's state for each pool, kept in the quartermaster's state folder.

Satisfies R-FMT-024 and R-FMT-025 (kind `agent-fleet-budget-watch`, checked on load and before every write),
R-OUT-012 and R-STATE-040 (only the watch writes it), P-09 (a window is the record `{start, resets, read_at, drift,
early_reset}` and a marker or an alert holds its parts as fields, never one string joined with a bar), P-11 (an
alert's recipient outcomes are from the closed list `delivered`, `queued`, `missing`, `blocked`, `error`),
R-STATE-015 (an alert's `state` is a state of the `ALERT` machine, and its `steps_done` are `logged` and `inbox`).

This module is the format and the file's one update path. The watch's tick, which decides and delivers alerts,
writes through `update`.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from pathlib import Path

from agent_fleet_lib import envelope
from agent_fleet_lib.machine_tables import ALERT
from agent_fleet_lib.schema_lite import schema_for

KIND = "agent-fleet-budget-watch"
FILE_NAME = "budget-watch.yaml"
_STR = {"type": "string"}
_NUMBER = {"type": "number"}
_INSTANT = {"type": "string", "x-format": "instant"}
_DAY = {"type": "string", "pattern": r"^\d{4}-\d\d-\d\d$"}


def _object(properties: dict, required: tuple[str, ...] = ()) -> dict:
    return {"type": "object", "properties": properties, "required": list(required), "additionalProperties": False}


WINDOW = _object({"start": _INSTANT, "resets": _INSTANT, "read_at": _INSTANT,
                  "drift": {"$ref": "closed-lists#/drift_states"}, "early_reset": {"type": "boolean"}},
                 ("start", "resets", "read_at", "drift", "early_reset"))
SAMPLE = _object({"used": _NUMBER, "read_at": _INSTANT, "window": WINDOW, "target": _NUMBER,
                  "day_target": _NUMBER, "spent": _NUMBER}, ("used", "read_at", "window"))
LAST_WINDOW = {**_object({"at": _INSTANT, "used": _NUMBER, "target": _NUMBER, "short": _NUMBER},
                         ("at", "used", "target", "short")), "type": ["object", "null"]}
_ADDRESSED = {"type": "array", "items": _object({"recipient": {"type": "string", "x-format": "address"}},
                                                ("recipient",))}
ALERT_RECORD = _object({
    "day": _DAY, "type": _STR, "pool": _STR, "window": WINDOW, "scope": _STR, "line": _NUMBER,
    "values": {"type": "object"}, "text": _STR, "recipients": _ADDRESSED, "workers": _ADDRESSED, "worker_text": _STR,
    "outcomes": {"type": "array", "items": _object({
        "recipient": {"type": "string", "x-format": "address"},
        "outcome": {"$ref": "closed-lists#/recipient_outcomes"}, "exit_code": {"type": ["integer", "null"]}},
                                                    ("recipient", "outcome", "exit_code"))},
    "state": {"enum": list(ALERT.states)},
    "steps_done": {"type": "array", "items": {"$ref": "closed-lists#/alert_steps"}}},
                     ("day", "type", "pool", "recipients", "outcomes", "state", "steps_done"))
MARKER = _object({"type": _STR, "window": WINDOW, "scope": _STR, "line": _NUMBER, "day": _DAY},
                 ("type", "window", "scope", "line", "day"))
POOL_WATCH = _object({
    "last_sample": {**SAMPLE, "type": ["object", "null"]}, "last_window": LAST_WINDOW,
    "down": {"type": "boolean"}, "failures": {"type": "integer", "minimum": 0},
    "book": {"type": "object", "additionalProperties": ALERT_RECORD},
    "amount_markers": {"type": "array", "items": MARKER}},
                     ("last_sample", "last_window", "down", "failures", "book", "amount_markers"))
SCHEMA = schema_for(KIND, {"properties": {"pools": {"type": "object", "additionalProperties": POOL_WATCH}},
                           "required": ["pools"], "additionalProperties": False})


def path(environ: Mapping[str, str]) -> Path:
    """Return the watch file in the quartermaster's state folder, beside the record store."""
    base = environ.get("XDG_STATE_HOME", "").strip()
    home = environ.get("HOME", "").strip()
    return (Path(base) if base else Path(home or Path.home()) / ".local" / "state") / "quartermaster" / FILE_NAME


def empty_pool() -> dict:
    """Return the watch state of a pool the watch has not seen: no sample, not down, no failures, nothing sent."""
    return {"last_sample": None, "last_window": None, "down": False, "failures": 0, "book": {}, "amount_markers": []}


def load(file: Path) -> dict:
    """Return the `pools` map of the watch file, or an empty one when the file does not exist yet."""
    return envelope.load(file, SCHEMA)["pools"] if file.exists() else {}


def update(file: Path, change: Callable[[dict], None]) -> dict:
    """Change the `pools` map under the file's lock and write it back checked; a missing file starts empty."""
    file.parent.mkdir(parents=True, exist_ok=True)
    return envelope.update(file, SCHEMA, lambda body: change(body["pools"]), lambda: {"pools": {}})["pools"]
