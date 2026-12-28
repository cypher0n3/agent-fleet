"""The two things kickoff takes from the fleet policy: the captain of this work root, and where the board is.

Satisfies R-FLEET-015 and docs/specs/agent-fleet.md#kickoff-ritual: when a fleet is named and one of its captains has
the work root as its `work_area`, the captain name and the board path (`work.todos`, relative to that `work_area`)
come from that fleet's policy; a work root no captain of the fleet uses keeps the defaults; a missing or invalid
policy is an error record and the defaults apply. The pool size, `evergreen.min_units`, defaults to 3.

The policy tool validates the policy; this reads four keys only, so it never refuses a call over the rest of it.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from agent_fleet_lib import file_check, fleet_config, yaml_subset
from agent_fleet_lib.errors import FleetError
from agent_fleet_lib.fileio import read_text
from agent_fleet_lib.fleet_config import FleetConfig

KIND = "agent-fleet-policy"
DEFAULT_CAPTAIN = "captain"
DEFAULT_MIN_UNITS = 3


@dataclass(frozen=True)
class Policy:
    """The captain name, the board path, and the pool size kickoff uses."""

    captain: str
    board: Path | None = None
    min_units: int = DEFAULT_MIN_UNITS


def policy_file(config: FleetConfig, environ: Mapping[str, str]) -> Path:
    """Return the fleet's policy file, `<config folder>/fleets/<fleet>/policy.yaml`; the fleet is named by now."""
    return fleet_config.config_folder(environ) / "fleets" / str(config.fleet) / "policy.yaml"


def _same(first: Path, second: Path) -> bool:
    return first == second or first.resolve() == second.resolve()


def _expand(text: str, environ: Mapping[str, str]) -> Path:
    home = environ.get("HOME", "").strip() or str(Path.home())
    return Path(home) / text[2:] if text.startswith("~/") else Path(text)


def _bad(path: Path, message: str) -> FleetError:
    return FleetError("config_invalid", f"{path}: {message}", subject=str(path))


def _captain_entry(policy: dict, work_root: Path, path: Path, environ: Mapping[str, str]) -> dict | None:
    captains = policy.get("captains", [])
    if not isinstance(captains, list) or not all(isinstance(item, dict) for item in captains):
        raise _bad(path, "`captains` must be a list of mappings")
    for item in captains:
        area = item.get("work_area")
        if isinstance(area, str) and _same(_expand(area, environ), work_root):
            if not isinstance(item.get("name"), str):
                raise _bad(path, "a captain with this work_area has no `name`")
            return item
    return None


def read(config: FleetConfig, environ: Mapping[str, str], captain_name: str | None,
         problems: list[FleetError], lenient: bool = False) -> Policy:
    """Return the policy kickoff uses; each failure is appended to `problems` and the defaults apply.

    `captain_name` is the `--captain-name` value, which wins over the policy. `lenient` is a standalone captain's
    call: it runs no fleet monitor, so a missing policy is expected and is no problem (docs/specs/fleet-roles.md).
    """
    fallback = Policy(captain_name or DEFAULT_CAPTAIN)
    path = policy_file(config, environ)
    if not path.is_file():
        if not lenient:
            problems.append(FleetError("config_missing", f"the fleet policy {path} does not exist; the defaults "
                                       "apply", subject=str(path)))
        return fallback
    try:
        text = read_text(path)
        file_check.check_text(text, path, KIND)
        policy = yaml_subset.loads(text)
        entry = _captain_entry(policy, config.work_root, path, environ)
        evergreen = policy.get("evergreen", {})
        units = evergreen.get("min_units", DEFAULT_MIN_UNITS) if isinstance(evergreen, dict) else DEFAULT_MIN_UNITS
        if not isinstance(units, int) or isinstance(units, bool) or units < 0:
            raise _bad(path, "`evergreen.min_units` must be a whole number")
        work = policy.get("work", {})
        todos = work.get("todos") if isinstance(work, dict) else None
    except yaml_subset.YamlError as error:
        problems.append(FleetError("yaml_invalid", f"{path}: {error}", subject=str(path), line=error.line))
        return fallback
    except FleetError as error:
        problems.append(error)
        return fallback
    if entry is None:
        return Policy(captain_name or DEFAULT_CAPTAIN, None, units)
    board = _expand(str(entry["work_area"]), environ) / todos if isinstance(todos, str) else None
    return Policy(captain_name or entry["name"], board, units)
