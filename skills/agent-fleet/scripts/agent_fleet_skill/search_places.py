"""Where a search looks: the current fleet, the fleets with a policy on this host, and the per-user files.

Satisfies R-FLEET-245 and R-FLEET-246 and the "Where a Search Looks" section of docs/specs/fleet-search.md.
The reader never creates a folder or a file.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from agent_fleet_lib import fleet_config
from agent_fleet_lib.errors import FleetError
from agent_fleet_lib.fleet_config import FleetConfig
from agent_fleet_lib.input_repair import MAX_CANDIDATES

from . import entries, inbox
from .search_items import document, problem

USER_FLEET = "user"
POLICY_KIND = "agent-fleet-policy"
_CALLER_ONLY = (fleet_config.WORK_ROOT_VARIABLE, fleet_config.CONFIG_VARIABLE, fleet_config.FLEET_VARIABLE)


@dataclass(frozen=True)
class Place:
    """The files of one fleet to search; `config` is None outside a fleet, where there are no inboxes."""

    fleet: str
    decision: Path
    worklog: Path
    todos: Path
    config: FleetConfig | None = None

    @property
    def key(self) -> Path:
        """What makes two places the same: the work root, or the decision log outside a fleet."""
        return self.config.work_root.resolve() if self.config else self.decision


def _data_home(environ: Mapping[str, str]) -> Path:
    base = environ.get("XDG_DATA_HOME", "").strip()
    return Path(base) if base else Path(environ.get("HOME", "").strip() or Path.home()) / ".local" / "share"


def user_place(environ: Mapping[str, str], cwd: Path) -> Place:
    """Return the per-user files, under the fleet name `user`: the variables name them, else the standard places."""
    return Place(USER_FLEET,
                 Path(environ.get("DECISION_LOG_FILE") or _data_home(environ) / "decision-log" / "decisions.yaml"),
                 Path(environ.get("WORK_LOG_ROOT") or _data_home(environ) / "work-log"),
                 Path(environ.get("TODOS_FILE") or cwd / "todos.yaml"))


def policy_folder(environ: Mapping[str, str]) -> Path:
    """Return the folder that holds one folder for each fleet that has a policy."""
    return fleet_config.config_folder(environ) / "fleets"


def policy_fleets(environ: Mapping[str, str]) -> list[str]:
    """Return the names of the fleets that have a policy on this host, sorted."""
    folder = policy_folder(environ)
    return sorted(path.name for path in folder.iterdir() if (path / "policy.yaml").is_file()) \
        if folder.is_dir() else []


def _policy(environ: Mapping[str, str], fleet: str, problems: list[dict]) -> dict:
    return document(policy_folder(environ) / fleet / "policy.yaml", POLICY_KIND, problems) or {}


def _captain_areas(policy: dict) -> list[tuple[Path, str | None]]:
    """Return each captain's work area with the board path the policy gives, in the captain's order."""
    board = policy.get("work", {}).get("todos") if isinstance(policy.get("work"), dict) else None
    captains = policy.get("captains")
    return [(Path(item["work_area"]), board if isinstance(board, str) else None)
            for item in (captains if isinstance(captains, list) else [])
            if isinstance(item, dict) and isinstance(item.get("work_area"), str)]


def _board(root: Path, policy: dict) -> Path | None:
    """Return the policy's board for a work root a captain uses, else None for the default board."""
    for area, board in _captain_areas(policy):
        if board is not None and area.resolve() == root.resolve():
            return area / board
    return None


def fleet_place(config: FleetConfig, environ: Mapping[str, str], problems: list[dict]) -> Place:
    """Return the places of a fleet configuration: the shared `_data` files, and the policy's board when it has one."""
    name = config.fleet or config.work_root.name
    data = config.work_root / config.root / "_data"
    return Place(name, data / "decisions.yaml", config.work_log_root(environ) or data / "worklog",
                 _board(config.work_root, _policy(environ, name, problems)) or data / "todos.yaml", config)


def current(flag: str | None, environ: Mapping[str, str], cwd: Path, problems: list[dict]) -> Place | None:
    """Return the current fleet's places, or None when no work root is found."""
    try:
        config = fleet_config.load(flag, environ, cwd)
    except FleetError as error:
        if error.code == "work_root_not_found":
            return None
        raise
    return fleet_place(config, environ, problems)


def named(fleet: str, environ: Mapping[str, str], problems: list[dict], report_empty: bool) -> list[Place]:
    """Return one place for each work area of the captains of a fleet that has a policy.

    The caller's work root, configuration file, and fleet name are left out, so each area is read as its own fleet.
    A fleet with no area is a problem when `report_empty`, and is left out quietly otherwise.
    """
    own = {key: value for key, value in environ.items() if key not in _CALLER_ONLY}
    areas = [area for area, _ in _captain_areas(_policy(environ, fleet, problems))]
    if not areas and report_empty:
        problems.append(problem(policy_folder(environ) / fleet / "policy.yaml", "config_invalid",
                                f"the policy of {fleet} names no captain work area"))
    found: list[Place] = []
    for area in areas:
        try:
            config = fleet_config.load(None, {**own, fleet_config.WORK_ROOT_VARIABLE: str(area)}, area, fleet)
        except FleetError as error:
            problems.append(problem(area, error.code, error.message))
        else:
            found.append(fleet_place(config, environ, problems))
    return found


def unknown(name: str, known: list[str]) -> FleetError:
    """Return the error for a fleet that is neither the current one nor one with a policy; it lists the known ones."""
    return FleetError("invalid_input", f"{name!r} is not a fleet with a policy on this host", subject=name,
                      candidates=known[:MAX_CANDIDATES], candidates_total=len(known))


def inboxes(place: Place, problems: list[dict]) -> list[tuple[str, inbox.Paths]]:
    """Return the inbox of every configured or discovered agent of a fleet; outside a fleet there are none."""
    config = place.config
    if config is None:
        return []
    names = sorted({*config.agents, *entries.folder_map(config)})
    found = []
    for name in names:
        try:
            found.append((name, inbox.locate(config, name)))
        except FleetError as error:
            problems.append(problem(config.work_root, error.code, error.message))
    return found
