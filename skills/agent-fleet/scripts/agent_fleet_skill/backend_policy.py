"""The policy keys that backend capacity reads, and the fleets configured on the host.

Satisfies docs/specs/backend-capacity.md#backend-registry (`backends.registry`, `backends.holders` with the fleet name
as its default, `backends.timeout_seconds` with default 3), docs/specs/backend-capacity.md#minimum-working-agents
(`gates.min_other_agents_working`, default 1, and an existing value kept), and R-FLEET-146 (the admiral holds the
quartermaster's duties unless a quartermaster is configured).

The policy tool validates the whole file and belongs to another unit; this reads only the keys capacity needs, and a
file that breaks one of them is `policy_invalid` (exit 16), which names the fleet.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from agent_fleet_lib import fleet_config, yaml_subset
from agent_fleet_lib.errors import FleetError

from . import backend_registry

DEFAULT_TIMEOUT_SECONDS = 3
DEFAULT_MINIMUM_WORKING = 1


@dataclass(frozen=True)
class FleetPolicy:
    """What capacity reads of one fleet's policy; `holder` is the name that holds the quartermaster's duties: the
    quartermaster, else the admiral (R-FLEET-146)."""

    fleet: str
    registry: Path
    holders: tuple[str, ...]
    timeout_seconds: int = DEFAULT_TIMEOUT_SECONDS
    minimum_working: int = DEFAULT_MINIMUM_WORKING
    captains: tuple[str, ...] = ()
    holder: str | None = None


def policy_file(environ: Mapping[str, str], fleet: str) -> Path:
    """Return where the policy of `fleet` lives."""
    return fleet_config.config_folder(environ) / "fleets" / fleet / "policy.yaml"


def configured_fleets(environ: Mapping[str, str]) -> list[str]:
    """Return the fleets configured on the host: a folder under `fleets/` holding a policy, in name order."""
    folder = fleet_config.config_folder(environ) / "fleets"
    return sorted(path.name for path in folder.iterdir() if (path / "policy.yaml").is_file()) \
        if folder.is_dir() else []


def _bad(fleet: str, message: str) -> FleetError:
    return FleetError("policy_invalid", f"the policy of {fleet}: {message}", subject=fleet)


def _section(document: dict, key: str, fleet: str) -> dict:
    found = document.get(key)
    if found is not None and not isinstance(found, dict):
        raise _bad(fleet, f"{key} must be a mapping")
    return found or {}


def _count(section: dict, key: str, default: int, minimum: int, fleet: str, label: str) -> int:
    value = section.get(key, default)
    if not isinstance(value, int) or isinstance(value, bool) or value < minimum:
        raise _bad(fleet, f"{label}.{key} must be a whole number of at least {minimum}")
    return value


def _names(document: dict, key: str, fleet: str) -> tuple[str, ...]:
    items = document.get(key)
    if items is None:
        return ()
    if not isinstance(items, list) or not all(isinstance(item, dict) and isinstance(item.get("name"), str)
                                              for item in items):
        raise _bad(fleet, f"{key} must list entries that each have a name")
    return tuple(item["name"] for item in items)


def _role_name(document: dict, key: str, fleet: str) -> str | None:
    name = _section(document, key, fleet).get("name")
    if name is not None and not isinstance(name, str):
        raise _bad(fleet, f"{key}.name must be a string")
    return name


def _registry_path(environ: Mapping[str, str], configured: object, fleet: str) -> Path:
    if configured is None:
        return backend_registry.default_path(environ)
    if not isinstance(configured, str) or not configured:
        raise _bad(fleet, "backends.registry must be a path")
    home = environ.get("HOME", "").strip() or str(Path.home())
    path = Path(home) / configured[2:] if configured.startswith("~/") else Path(os.path.expanduser(configured))
    return path if path.is_absolute() else fleet_config.config_folder(environ) / path


def read(environ: Mapping[str, str], fleet: str) -> FleetPolicy:
    """Return the capacity keys of `fleet`; a missing file gives the defaults, a broken key is `policy_invalid`."""
    path = policy_file(environ, fleet)
    try:
        document = yaml_subset.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    except (OSError, UnicodeDecodeError, yaml_subset.YamlError) as error:
        raise _bad(fleet, f"{path} cannot be read: {error}") from error
    if not isinstance(document, dict):
        raise _bad(fleet, "the file must be a mapping")
    backends, gates = _section(document, "backends", fleet), _section(document, "gates", fleet)
    holders = backends.get("holders", [fleet])
    if not isinstance(holders, list) or not holders or not all(isinstance(item, str) for item in holders):
        raise _bad(fleet, "backends.holders must be a list of names")
    return FleetPolicy(
        fleet, _registry_path(environ, backends.get("registry"), fleet), tuple(holders),
        _count(backends, "timeout_seconds", DEFAULT_TIMEOUT_SECONDS, 1, fleet, "backends"),
        _count(gates, "min_other_agents_working", DEFAULT_MINIMUM_WORKING, 0, fleet, "gates"),
        _names(document, "captains", fleet),
        _role_name(document, "quartermaster", fleet) or _role_name(document, "admiral", fleet))
