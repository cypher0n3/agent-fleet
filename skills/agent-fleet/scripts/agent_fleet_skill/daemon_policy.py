"""Read the daemon's policy values from the fleet's policy file.

Satisfies R-STATE-018 (the loop reads `tick_seconds`, `prompting.cooldown_seconds`, `prompting.max_prompts_per_hour`,
`prompting.duty_seconds`, `prompting.check_in_delay_bound_seconds`, `prompting.wake_file_ttl_seconds`,
`prompting.wake_file_retention_days`, `log.max_entries`, `evergreen.min_units`, and the captains' names) and
docs/specs/agent-fleet.md#fleet-monitor-daemon (an invalid policy is config-fatal at start and a degraded condition
on a reload). The policy tool belongs to another unit and validates the whole file; this reads only these keys.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from pathlib import Path

from agent_fleet_lib import fleet_config, yaml_subset

from . import duty_schedule, hang_watch
from .daemon_loop import PolicyInvalid
from .daemon_ports import Duties, Holder, Keeping, NoIdle, Pacing, Policy, Roster


def lookup(source: object, keys: tuple[str, ...]) -> object:
    """Return the value at `keys` of nested mappings, or None when any step is not there."""
    value = source
    for key in keys:
        value = value.get(key) if isinstance(value, dict) else None
    return value


def _integer(source: object, keys: tuple[str, ...], default: int | None) -> int | None:
    value = lookup(source, keys)
    if value is None:
        return default
    if not isinstance(value, int) or isinstance(value, bool) or value < 1:
        raise PolicyInvalid(f"{'.'.join(keys)} must be a whole number of at least 1")
    return value


def _text(value: object, where: str) -> str:
    if not isinstance(value, str) or not value:
        raise PolicyInvalid(f"{where} must be a non-empty string")
    return value


def _prompts(document: object) -> dict[str, str]:
    """Return the non-empty `prompt.*` texts the policy holds; a value that is not a string is invalid."""
    held = lookup(document, ("prompt",)) or {}
    if not isinstance(held, dict) or not all(isinstance(value, str) for value in held.values()):
        raise PolicyInvalid("prompt must be a record of strings")
    return {name: value for name, value in held.items() if value}


def _clock(value: object, where: str) -> str:
    try:
        duty_schedule.clock_time(_text(value, where))
    except ValueError as error:
        raise PolicyInvalid(f"{where} must be a local HH:MM time") from error
    return value


def result_path(environ: Mapping[str, str], name: str) -> Path:
    """Return a duty's result file: `~` expanded, and a relative name under `$XDG_STATE_HOME/quartermaster`."""
    path = Path(name).expanduser()
    state = environ.get("XDG_STATE_HOME") or str(Path.home() / ".local" / "state")
    return path if path.is_absolute() else Path(state) / "quartermaster" / path


def _duty(item: object, number: int, environ: Mapping[str, str]) -> duty_schedule.Duty:
    where = f"schedule.duties.{number}"
    if not isinstance(item, dict):
        raise PolicyInvalid(f"{where} must be a record")
    every, at = item.get("every_minutes"), item.get("at")
    if (every is None) == (at is None):
        raise PolicyInvalid(f"{where} needs exactly one of every_minutes and at")
    times = tuple(_clock(text, f"{where}.at") for text in at) if isinstance(at, list) and at else ()
    if at is not None and not times:
        raise PolicyInvalid(f"{where}.at must list HH:MM times")
    result = _text(item.get("result_file"), f"{where}.result_file")
    return duty_schedule.Duty(
        _text(item.get("name"), f"{where}.name"), result_path(environ, result),
        _integer(item, ("max_age_minutes",), None) or _fail(f"{where}.max_age_minutes is required"),
        _integer(item, ("every_minutes",), None), times)


def _fail(message: str) -> int:
    raise PolicyInvalid(message)


def _schedule(document: dict, environ: Mapping[str, str]) -> tuple[duty_schedule.Duty, ...]:
    duties = (document.get("schedule") or {}).get("duties") if isinstance(document.get("schedule"), dict) else None
    if duties is None:
        return ()
    if not isinstance(duties, list):
        raise PolicyInvalid("schedule.duties must be a list")
    return tuple(_duty(item, number, environ) for number, item in enumerate(duties))


def _quiet_hours(document: dict) -> tuple[str, str] | None:
    schedule = document.get("schedule")
    quiet = schedule.get("quiet_hours") if isinstance(schedule, dict) else None
    if quiet is None:
        return None
    if not isinstance(quiet, dict):
        raise PolicyInvalid("schedule.quiet_hours must be a record")
    start, end = quiet.get("start"), quiet.get("end")
    return _clock(start, "schedule.quiet_hours.start"), _clock(end, "schedule.quiet_hours.end")


def _holders(document: dict) -> dict[str, Holder]:
    found = {}
    for role in ("quartermaster", "admiral"):
        block = document.get(role)
        if block is None:
            continue
        if not isinstance(block, dict):
            raise PolicyInvalid(f"{role} must be a record")
        push = block.get("urgent_push", [])
        if not isinstance(push, list) or not all(isinstance(part, str) for part in push):
            raise PolicyInvalid(f"{role}.urgent_push must be a list of strings")
        inbox = block.get("operator_inbox", document.get("operator_inbox"))
        found[role] = Holder(_text(block.get("name"), f"{role}.name"),
                             None if inbox is None else _text(inbox, f"{role}.operator_inbox"), tuple(push))
    return found


def read(environ: Mapping[str, str], fleet: str) -> Policy:
    """Return the policy values of `fleet`; a missing, unparsable or invalid file raises `PolicyInvalid`."""
    path = fleet_config.config_folder(environ) / "fleets" / fleet / "policy.yaml"
    try:
        document = yaml_subset.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, yaml_subset.YamlError) as error:
        raise PolicyInvalid(f"{path} cannot be read: {error}") from error
    captains = document.get("captains") if isinstance(document, dict) else None
    names = tuple(item.get("name") for item in captains) if isinstance(captains, list) and all(
        isinstance(item, dict) and isinstance(item.get("name"), str) for item in captains) else None
    if names is None:
        raise PolicyInvalid(f"{path} must list the captains, each with a name")
    defaults = Policy()
    return Policy(
        tick_seconds=_integer(document, ("tick_seconds",), defaults.tick_seconds),
        pacing=Pacing(_integer(document, ("prompting", "cooldown_seconds"), defaults.pacing.cooldown_seconds),
                      _integer(document, ("prompting", "max_prompts_per_hour"), defaults.pacing.max_prompts_per_hour),
                      _integer(document, ("prompting", "stuck_input_ticks"), defaults.pacing.stuck_input_ticks),
                      _integer(document, ("prompting", "wake_file_ttl_seconds"), defaults.pacing.wake_file_ttl_seconds),
                      _integer(document, ("prompting", "wake_file_retention_days"),
                               defaults.pacing.wake_file_retention_days),
                      _prompts(document)),
        no_idle=NoIdle(
            _integer(document, ("no_idle", "outcome_window_minutes"), defaults.no_idle.window_minutes),
            _integer(document, ("no_idle", "missing_captain_refire_hours"), defaults.no_idle.refire_hours),
            {item["name"]: item["admiral"] for item in document["captains"] if isinstance(item.get("admiral"), str)
             and isinstance(item.get("admiral_inbox"), str)}),
        duties=Duties(_integer(document, ("prompting", "duty_seconds"), defaults.duties.seconds),
                      _integer(document, ("prompting", "check_in_delay_bound_seconds"), None),
                      _schedule(document, environ), _quiet_hours(document), _holders(document)),
        keep=Keeping(_integer(document, ("log", "max_entries"), defaults.keep.max_log_entries),
                     _integer(document, ("evergreen", "min_units"), defaults.keep.evergreen_min_units)),
        captains=Roster(names, {item["name"]: item["work_area"] for item in document["captains"]
                                if isinstance(item.get("work_area"), str)}), hang=hang_watch.Settings(
            stall_seconds=_integer(document, ("stall", "seconds"), defaults.hang.stall_seconds),
            miss_ticks=_integer(document, ("hang_watch", "miss_ticks"), defaults.hang.miss_ticks),
            min_minutes_between_wakes=_integer(document, ("hang_watch", "min_minutes_between_wakes"),
                                               defaults.hang.min_minutes_between_wakes)))


def reader(environ: Mapping[str, str], fleet: str) -> Callable[[], Policy]:
    """Return a function that reads the policy afresh each time it is called."""
    return lambda: read(environ, fleet)
