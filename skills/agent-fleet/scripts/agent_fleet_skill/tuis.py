"""The TUI definitions: the built-in set, the project's `tuis` merged over it, and the checks of their templates.

Satisfies R-FLEET-013 (`relaunch_command` is refused), R-FLEET-130 and R-FLEET-131 (a command is generated from a
TUI's templates; a setting template ships only when confirmed live, so a setting a TUI has no template for is a
configuration error naming the TUI and the setting, never dropped), and the placeholder rule of
docs/specs/fleet-config.md#generated-commands (any other placeholder is an error naming the template and the token).
"""

from __future__ import annotations

import re
from pathlib import Path

from agent_fleet_lib import yaml_subset
from agent_fleet_lib.errors import FleetError
from agent_fleet_lib.fileio import read_text
from agent_fleet_lib.fleet_config import FleetConfig

REFERENCES = Path(__file__).resolve().parents[2] / "references"
PLACEHOLDERS = frozenset({"session_uuid", "model", "effort", "backend", "seat_dir", "home"})
SETTINGS = ("model", "effort", "backend")
KEYS = frozenset({"start_args", "session_args", "setting_args", "launch"})
LAUNCH_KEYS = frozenset({"env", "command", "final_args"})
_TOKEN = re.compile(r"\{([^{}]*)\}")


def _bad(name: str, message: str, **details: object) -> FleetError:
    return FleetError("config_invalid", f"the TUI {name!r}: {message}", subject=name, **details)


def _strings(value: object) -> list[str]:
    """Return every string inside a template: a list's items, a mapping's values, or the string itself."""
    if isinstance(value, str):
        return [value]
    items = value.values() if isinstance(value, dict) else value if isinstance(value, list) else []
    return [text for item in items for text in _strings(item)]


def _check_templates(name: str, where: str, value: object) -> None:
    for text in _strings(value):
        for token in _TOKEN.findall(text):
            if token not in PLACEHOLDERS:
                raise _bad(name, f"{where} holds the unknown placeholder {{{token}}}", template=where, token=token)


def check(name: str, definition: object) -> dict:
    """Return one TUI definition after checking its keys, shapes, and placeholders; else raise `config_invalid`."""
    if not isinstance(definition, dict):
        raise _bad(name, "its definition must be a mapping")
    if "relaunch_command" in definition:
        raise _bad(name, "`relaunch_command` is refused: the tool generates every relaunch command")
    unknown = sorted(set(definition) - KEYS)
    if unknown:
        raise _bad(name, f"unknown keys {unknown}", keys=unknown)
    for key in ("start_args", "session_args"):
        if key in definition and not isinstance(definition[key], list):
            raise _bad(name, f"{key} must be a list of arguments")
    settings = definition.get("setting_args", {})
    if not isinstance(settings, dict) or set(settings) - set(SETTINGS):
        raise _bad(name, f"setting_args holds only {list(SETTINGS)}")
    launch = definition.get("launch", {})
    if not isinstance(launch, dict) or set(launch) - LAUNCH_KEYS or not isinstance(launch.get("command", []), list):
        raise _bad(name, f"launch holds only {sorted(LAUNCH_KEYS)}, and `command` is a list")
    for key, value in definition.items():
        _check_templates(name, key, value)
    return definition


def builtin() -> dict:
    """Return the built-in TUI definitions."""
    return yaml_subset.loads(read_text(REFERENCES / "agent-tuis.yaml"))["tuis"]


def merged(config: FleetConfig) -> dict:
    """Return the built-in TUIs with the project's `tuis` merged over them by TUI name, every one checked."""
    found = {**builtin(), **config.body.get("tuis", {})}
    return {name: check(name, definition) for name, definition in found.items()}


def check_settings(tuis: dict, entry: dict, name: str) -> list[str]:
    """Return the problems of one agent entry against its TUI: a `model` or `effort` with no template, or a missing
    `seat_dir`. A `backend` with no template is not a problem: it is passed only when the TUI has one."""
    definition = tuis.get(entry.get("tui"), {})
    problems = [f"{name}: the TUI {entry['tui']!r} has no template for {setting!r}"
                for setting in SETTINGS[:2]
                if entry.get(setting) is not None and setting not in definition.get("setting_args", {})]
    if "{seat_dir}" in "".join(_strings(definition.get("launch", {}))) and not entry.get("seat_dir"):
        problems.append(f"{name}: the TUI {entry['tui']!r} launches with {{seat_dir}}, so the entry needs `seat_dir`")
    return problems
