"""The closed list of event names and the typed `data` of each, read from `assets/event-names.yaml`.

Satisfies R-FMT-004 (an event name is accepted only when it is in the closed list), R-FMT-002 (the `data` of an event
is a mapping of typed values), R-FMT-030 and R-FMT-031 (`note` and `ack` events), OQ-11 (no key named `kind` holds
anything but a file format). The list is the single home of the names; no other file repeats it.
"""

from __future__ import annotations

import difflib
from pathlib import Path

from agent_fleet_lib import time_forms, yaml_subset
from agent_fleet_lib.closed_lists import ALL
from agent_fleet_lib.errors import FleetError
from agent_fleet_lib.identity import parse_address
from agent_fleet_lib.input_repair import MAX_CANDIDATES

ASSET = Path(__file__).resolve().parents[2] / "assets" / "event-names.yaml"
EVENTS: dict[str, dict] = yaml_subset.loads(ASSET.read_text(encoding="utf-8"))["events"]
NAMES = tuple(EVENTS)


def _is_number(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _is_instant(value: object) -> bool:
    try:
        return isinstance(value, str) and time_forms.parse(value) is not None
    except FleetError:
        return False


def _is_address(value: object) -> bool:
    try:
        return isinstance(value, str) and bool(parse_address(value))
    except FleetError:
        return False


SCALARS = {
    "string": lambda value: isinstance(value, str),
    "integer": lambda value: isinstance(value, int) and not isinstance(value, bool),
    "number": _is_number,
    "boolean": lambda value: isinstance(value, bool),
    "instant": _is_instant,
    "address": _is_address,
    "addresses": lambda value: isinstance(value, list) and all(_is_address(item) for item in value),
    "any": lambda value: True,
    "scalar": lambda value: isinstance(value, (str, bool)) or _is_number(value),
}


def type_holds(spec: str, value: object) -> bool:
    """Return whether `value` is of the type `spec` names; a trailing `?` also allows null."""
    if spec.endswith("?") and value is None:
        return True
    spec = spec.removesuffix("?")
    if spec.startswith("enum:"):
        return value in spec[len("enum:"):].split(",")
    if spec.startswith("closed:"):
        return value in ALL[spec[len("closed:"):]]
    return SCALARS[spec](value)


def _refuse(event: str, message: str, **details: object) -> FleetError:
    return FleetError("validation_failed", f"event {event}: {message}", subject=event, **details)


def check_name(event: object) -> str:
    """Return the event name when it is in the closed list; else raise `validation_failed` with close names."""
    if not isinstance(event, str) or event not in EVENTS:
        close = difflib.get_close_matches(str(event), NAMES, n=MAX_CANDIDATES)
        raise FleetError("validation_failed", f"{event!r} is not an event name", subject=str(event),
                         candidates=close or None, value=event)
    return event


def check_data(event: str, data: object) -> None:
    """Raise `validation_failed` unless `data` holds exactly the keys the event allows, each of its type."""
    entry = EVENTS[check_name(event)]
    required, optional = entry.get("required", {}), entry.get("optional", {})
    if not isinstance(data, dict):
        raise _refuse(event, "data must be a mapping", value=data)
    for key in sorted(set(required) - set(data)):
        raise _refuse(event, f"data.{key} is required", key=key)
    for key, value in data.items():
        spec = required.get(key, optional.get(key))
        if spec is None:
            raise _refuse(event, f"data.{key} is not a key of this event",
                          candidates=sorted({*required, *optional})[:MAX_CANDIDATES] or None, key=key)
        if not type_holds(spec, value):
            raise _refuse(event, f"data.{key} must be {spec}", key=key, value=value)
    for key, cases in entry.get("when", {}).items():
        for needed in cases.get(data[key], ()):
            if needed not in data:
                raise _refuse(event, f"data.{needed} is required when {key} is {data[key]}", key=needed)
