"""Read the daemon's policy values from the fleet's policy file.

Satisfies R-STATE-018 (the loop reads `tick_seconds`, `prompting.cooldown_seconds`, `prompting.max_prompts_per_hour`,
`prompting.duty_seconds`, `prompting.check_in_delay_bound_seconds`, `prompting.wake_file_ttl_seconds`,
`prompting.wake_file_retention_days`, `log.max_entries`, `evergreen.min_units`, and the captains' names) and
docs/specs/agent-fleet.md#fleet-monitor-daemon (an invalid policy is config-fatal at start and a degraded condition
on a reload). The policy tool belongs to another unit and validates the whole file; this reads only these keys.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping

from agent_fleet_lib import fleet_config, yaml_subset

from . import hang_watch
from .daemon_loop import PolicyInvalid
from .daemon_ports import Duties, Keeping, NoIdle, Pacing, Policy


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
                               defaults.pacing.wake_file_retention_days)),
        no_idle=NoIdle(
            _integer(document, ("no_idle", "outcome_window_minutes"), defaults.no_idle.window_minutes),
            _integer(document, ("no_idle", "missing_captain_refire_hours"), defaults.no_idle.refire_hours),
            {item["name"]: item["admiral"] for item in document["captains"] if isinstance(item.get("admiral"), str)
             and isinstance(item.get("admiral_inbox"), str)}),
        duties=Duties(_integer(document, ("prompting", "duty_seconds"), defaults.duties.seconds),
                      _integer(document, ("prompting", "check_in_delay_bound_seconds"), None)),
        keep=Keeping(_integer(document, ("log", "max_entries"), defaults.keep.max_log_entries),
                     _integer(document, ("evergreen", "min_units"), defaults.keep.evergreen_min_units)),
        captains=names, hang=hang_watch.Settings(
            stall_seconds=_integer(document, ("stall", "seconds"), defaults.hang.stall_seconds),
            miss_ticks=_integer(document, ("hang_watch", "miss_ticks"), defaults.hang.miss_ticks),
            min_minutes_between_wakes=_integer(document, ("hang_watch", "min_minutes_between_wakes"),
                                               defaults.hang.min_minutes_between_wakes)))


def reader(environ: Mapping[str, str], fleet: str) -> Callable[[], Policy]:
    """Return a function that reads the policy afresh each time it is called."""
    return lambda: read(environ, fleet)
