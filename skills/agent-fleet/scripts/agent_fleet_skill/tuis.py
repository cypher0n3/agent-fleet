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
from agent_fleet_lib.errors import FleetError, remedy
from agent_fleet_lib.fileio import read_text
from agent_fleet_lib.fleet_config import FleetConfig
from agent_fleet_lib.schema_lite import iter_errors

REFERENCES = Path(__file__).resolve().parents[2] / "references"
SCHEMA = yaml_subset.loads(read_text(Path(__file__).resolve().parents[2] / "assets" / "agent-tuis-schema.yaml"))
PLACEHOLDERS = frozenset({"session_uuid", "model", "effort", "backend", "seat_dir", "home", "name"})
SETTINGS = ("model", "effort", "backend")
KEYS = frozenset({"command", "launch", "start_args", "session_args", "setting_args", "ready", "title", "naming", "quit",
                  "quit_line", "exit_prompt", "trust", "verified", "notes", "session_scope", "session_files",
                  "session_source", "compacting", "goal_loop", "state_field", "stall_ignore", "stall_ignore_reason",
                  "worker_only", "meter_timeout_seconds"})
TEMPLATE_KEYS = ("launch", "start_args", "session_args", "setting_args", "title")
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


def _check_patterns(name: str, definition: dict) -> None:
    """Refuse a `quit_line.session` or `exit_prompt` that is not a regular expression, or a session with no `id`."""
    found = {"exit_prompt": definition.get("exit_prompt"), "quit_line.session":
             (definition.get("quit_line") or {}).get("session")}
    for where, pattern in found.items():
        try:
            compiled = re.compile(pattern) if pattern is not None else None
        except re.error as error:
            raise _bad(name, f"{where} is not a regular expression ({error})", template=where) from error
        if where == "quit_line.session" and compiled and "id" not in compiled.groupindex:
            raise _bad(name, "quit_line.session needs the named group `id`", template=where)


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
    found = iter_errors({name: definition}, SCHEMA)
    if found:
        raise _bad(name, f"it does not match the agent-tuis schema ({found[0]})", problems=found[:8])
    _check_patterns(name, definition)
    for key in TEMPLATE_KEYS:
        _check_templates(name, key, definition.get(key))
    _check_templates(name, "naming", (definition.get("naming") or {}).get("command"))
    return definition


def builtin() -> dict:
    """Return the built-in TUI definitions."""
    return yaml_subset.loads(read_text(REFERENCES / "agent-tuis.yaml"))


def require_verified(name: str, definition: dict) -> None:
    """Refuse a TUI that is not `verified: true` before anything starts (`template_unconfirmed`, step 1 of launch)."""
    if definition.get("verified") is not True:
        raise FleetError("template_unconfirmed", f"the TUI {name!r} has no live-confirmed template", subject=name,
                         remedies=[remedy("run the live check for the TUI, then set verified: true and a notes date"),
                                   remedy("start the agent by hand")])


def arguments(definition: dict, entry: dict, session: str | None = None, name: str | None = None) -> list[str]:
    """Return the start arguments: the fixed ones, a resume of `session`, the settings the entry sets, its own args."""
    values = {"name": name, "session_uuid": session, "model": entry.get("model"), "effort": entry.get("effort"),
              "backend": entry.get("backend"), "seat_dir": entry.get("seat_dir")}
    templates = [*definition.get("start_args", []), *(definition.get("session_args", []) if session else [])]
    for setting in SETTINGS:
        if entry.get(setting) is not None and setting in definition.get("setting_args", {}):
            templates += definition["setting_args"][setting]
    return [_TOKEN.sub(lambda match: str(values.get(match.group(1), match.group(0))), text)
            for text in templates] + [str(item) for item in entry.get("args", [])]


def merged(config: FleetConfig) -> dict:
    """Return the built-in TUIs with the project's `tuis` merged over them by TUI name, every one checked."""
    found = {**builtin(), **config.tuis}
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
