"""The daemon's real ports: herdr, the task board, and the sender, built from the fleet's files.

Satisfies docs/specs/agent-fleet.md#fleet-monitor-daemon (the daemon reads herdr through the herdr skill, the board
through `todos.py`, and sends through `herdr_send.py`; the board path is the policy's `work.todos`, which wins when
set). A skill that is not installed is a `skill_missing` error that names it; a policy with no `work.todos` is a
`config_invalid` error.
"""

from __future__ import annotations

import os
from collections.abc import Callable, Iterable, Mapping
from dataclasses import replace
from pathlib import Path

from agent_fleet_lib import fleet_config, yaml_subset
from agent_fleet_lib.errors import FleetError
from agent_fleet_lib.skill_loader import require_skill

from . import detected_agents, notice_policy, notifier
from .board_source import TodosBoard
from .daemon_ports import Clock, Escalation, Ports, Upkeep
from .desk_notes import DeskNotes
from .duty_alerts import AlertFiles
from .escalation_ports import DecisionCards, TodosEvidence
from .fleet_capacity import LiveCapacity
from .herdr_ports import HerdrFleetReader, HerdrSender, Kit, load_kit
from .herdr_restore import HerdrSeatRestorer
from .herdr_watch import HerdrWatcher
from .pool_board import PENDING, TodosPool
from .wake_files import WakeTidy
from .watch_list import FileLists


MONITOR_POLICY = Path(__file__).parents[1] / "fleet_monitor_policy.py"


def policy_document(environ: Mapping[str, str], fleet: str) -> dict:
    """Return the fleet's policy file as a mapping; an unreadable one is a `config_invalid` error."""
    path = fleet_config.config_folder(environ) / "fleets" / fleet / "policy.yaml"
    try:
        document = yaml_subset.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, yaml_subset.YamlError) as error:
        raise FleetError("config_invalid", f"{path} cannot be read: {error}", subject=str(path)) from error
    return document if isinstance(document, dict) else {}


def todos_name(document: Mapping) -> Path:
    """Return the board path the policy names in `work.todos`; a policy that names none is a `config_invalid` error."""
    work = document.get("work")
    named = work.get("todos") if isinstance(work, dict) else None
    if not isinstance(named, str) or not named:
        raise FleetError("config_invalid", "the policy must set work.todos, the fleet's board", subject="work.todos")
    return Path(os.path.expanduser(named))


def board_path(document: Mapping, config: fleet_config.FleetConfig) -> Path:
    """Return the board file the policy names in `work.todos`, relative to the work root when not absolute."""
    return config.work_root / todos_name(document)


def boards_of(document: Mapping) -> dict[str, Path]:
    """Return each captain's board: `work.todos` relative to the captain's `work_area`, for those that set one.

    A captain with no `work_area` is not listed and reads the board of the work root (`board_path`).
    """
    named = todos_name(document)
    return {name: Path(area) / named for name, area in work_areas(document).items()}


def captains_of(document: Mapping) -> list[dict]:
    """Return the policy's captain entries that have a name."""
    captains = document.get("captains")
    return [item for item in captains if isinstance(item, dict) and isinstance(item.get("name"), str)] if isinstance(
        captains, list) else []


def work_areas(document: Mapping) -> dict[str, str]:
    """Return each captain's `work_area`, for the captains that set one."""
    return {item["name"]: item["work_area"] for item in captains_of(document)
            if isinstance(item.get("work_area"), str)}


def load_area(environ: Mapping[str, str], fleet: str, area: Path) -> fleet_config.FleetConfig:
    """Return the configuration of the work root a policy's `work_area` is in; the work root variable names one root
    for the whole host, so it does not override an area the policy names."""
    kept = {key: value for key, value in environ.items() if key != fleet_config.WORK_ROOT_VARIABLE}
    return fleet_config.load(None, kept, area, fleet)


def work_config(environ: Mapping[str, str], fleet: str, cwd: Path) -> fleet_config.FleetConfig:
    """Return the configuration of the first captain's work area, else of the root found from `cwd`."""
    area = work_start(environ, fleet)
    return fleet_config.load(None, environ, cwd, fleet) if area is None else load_area(environ, fleet, area)


def work_start(environ: Mapping[str, str], fleet: str) -> Path | None:
    """Return the first captain's `work_area` in the fleet's policy, or None when the policy names none or cannot be
    read. A tool run from a unit starts in the home folder, so the policy says where the work is."""
    try:
        areas = work_areas(policy_document(environ, fleet))
    except FleetError:
        return None
    return Path(next(iter(areas.values()))) if areas else None


def worker_workspaces(document: Mapping) -> dict[str, str]:
    """Return each captain's `worker_workspace_id`, for the captains that set one."""
    return {item["name"]: item["worker_workspace_id"] for item in captains_of(document)
            if isinstance(item.get("worker_workspace_id"), str)}


def assemble(environ: Mapping[str, str], fleet: str, clock: Clock, tool_file: str | Path | None) -> Ports:
    """Return the real ports of `fleet`, the sibling skills found from the tool at `tool_file`."""
    document = policy_document(environ, fleet)
    config = work_config(environ, fleet, Path.cwd())
    boards, configs = boards_of(document), captain_configs(environ, fleet, document, config)
    config = fleet_view(config, configs.values())
    kit, herdr_scripts = load_kit(tool_file)
    todos = require_skill("task-management", tool_file) / "todos.py"
    board = TodosBoard(todos, board_path(document, config), environ, boards=boards)
    names = [item["name"] for item in captains_of(document)]
    desk = DeskNotes(notifier.real_host(environ), notice_policy.notice_of(document), clock.now)
    cards = DecisionCards(require_skill("decision-log", tool_file) / "decision_log.py", environ, fleet,
                          work_areas(document), show=desk.show)
    capacity = LiveCapacity(environ, config, clock.now)
    escalation = Escalation(TodosEvidence(todos, board.board, environ, capacity=capacity, boards=boards), cards,
                            AlertFiles(fleet, clock.now))
    upkeep = Upkeep(desk.found, WakeTidy(config, fleet, configs),
                    HerdrSeatRestorer(kit, environ, root_agents(names, configs)),
                    TodosPool(TodosBoard(todos, board.board, environ, filters=PENDING),
                              [boards.get(name, board.board) for name in names]), capacity,
                    detector=detector(kit, environ, fleet, areas_of(document, config.work_root),
                                      captain_workspaces(document), clock))
    sender = HerdrSender(herdr_scripts, environ, fleet, config, configs=configs)
    return Ports(HerdrFleetReader(kit, environ), board, sender, clock,
                 watcher=HerdrWatcher(kit, environ, worker_workspaces(document), config.tuis, names,
                                      FileLists(environ, fleet, MONITOR_POLICY)),
                 escalation=escalation, upkeep=upkeep)


def root_agents(names: list[str], configs: Mapping[str, fleet_config.FleetConfig]) -> dict[str, list[str]]:
    """Return, for the first captain of each work root, the agents of that root's map. A root's agents are restored by
    one captain; an agent in the maps of two roots is restored by each, since the maps are kept apart."""
    owners: dict[Path, str] = {}
    for name in names:
        owners.setdefault(configs[name].work_root, name)
    return {name: list(configs[name].agents) for name in owners.values()}


def fleet_view(first: fleet_config.FleetConfig, others: Iterable[fleet_config.FleetConfig]) -> fleet_config.FleetConfig:
    """Return the first configuration with the agents and TUIs of the others added where it has none, for a port
    that sees the whole fleet."""
    agents: dict = {}
    tuis: dict = {}
    for config in (*others, first):
        agents.update(config.agents)
        tuis.update(config.tuis)
    return replace(first, body={**first.body, "agents": agents, "tuis": tuis})


def areas_of(document: Mapping, default: Path) -> list[Path]:
    """Return the distinct `work_area` folders of the captains, in order, else `default`."""
    return [Path(area) for area in dict.fromkeys(work_areas(document).values())] or [default]


def captain_workspaces(document: Mapping) -> set[str]:
    """Return every workspace a captain names: its own `workspace_id` and its `worker_workspace_id`."""
    return {item[key] for item in captains_of(document) for key in ("workspace_id", "worker_workspace_id")
            if isinstance(item.get(key), str)}


def captain_configs(environ: Mapping[str, str], fleet: str, document: Mapping,
                    default: fleet_config.FleetConfig) -> dict:
    """Return each captain's own configuration, read from the work root of its `work_area`; a captain with none has
    the default."""
    areas = work_areas(document)
    return {item["name"]: load_area(environ, fleet, Path(areas[item["name"]])) if item["name"] in areas else default
            for item in captains_of(document)}


def detector(kit: Kit, environ: Mapping[str, str], fleet: str, areas: list[Path], scope: set[str],
             clock: Clock) -> Callable[[], dict[str, str]]:
    """Return what the daemon runs each tick to record the detected agents of `scope`, as temporary agents.

    The map is read again each time, so an agent made permanent leaves the record. The result names each detected
    agent that could not be recorded, with the reason.
    """
    runner = kit.runner.HerdrRunner(environ)

    def detect() -> dict[str, str]:
        if not scope:
            return {}
        found = [load_area(environ, fleet, area) for area in areas]
        config = fleet_view(found[0], found[1:])
        rows = kit.runner.list_agents(runner)
        keep, refused = detected_agents.candidates(config, rows, scope)
        detected_agents.record(config, environ, rows, keep, clock.now())
        return refused

    return detect


def policy_changes(environ: Mapping[str, str], fleet: str) -> Callable[[], Callable[[], None] | None]:
    """Return a function that gives None while the fleet's policy file is as it was last taken, and else the call that
    takes the file as it is now. A change stays reported until that call is made, so a failed rebuild is tried again."""
    path = fleet_config.config_folder(environ) / "fleets" / fleet / "policy.yaml"

    def read() -> bytes | None:
        try:
            return path.read_bytes()
        except OSError:
            return None

    last = [read()]

    def changed() -> Callable[[], None] | None:
        found = read()
        return None if found == last[0] else lambda: last.__setitem__(0, found)

    return changed


def build(environ: Mapping[str, str], fleet: str, clock: Clock) -> Ports:
    """Return the real ports of `fleet`, the sibling skills found from the running tool."""
    return assemble(environ, fleet, clock, None)
