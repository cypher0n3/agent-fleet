"""`entry rename OLD NEW [--dry-run]`: rename one agent everywhere it is named
(docs/specs/fleet-config.md#renaming-an-agent).

Satisfies R-FLEET-210 to R-FLEET-212. The command builds the whole plan and runs every check first, writing nothing:
the name rules, a new home that does not clash, a herdr that does not list the old name, no open task claimed by the
agent, and the map change on a copy checked as `entry set` checks it. The steps then run in order, one event each, and a
step already in its end state is left out: the home is renamed; the map is written (the home is renamed back when the
write fails); a configured inbox outside the home moves and the new home is completed; each policy field that names the
agent is set; each open task is reassigned; and the hang watch entries move.

The policy, the hang watch list, and the task board are changed only by their own tools, `fleet_monitor_policy.py` and
`todos.py`, run as subprocesses. This module only reads those files to find what names the agent. The board has no
rename event of its own, so its step is an `agent_rename_move` with the step `board`.
"""

from __future__ import annotations

import copy
import os
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from agent_fleet_lib import fleet_config, identity, yaml_subset
from agent_fleet_lib.errors import FleetError, remedy
from agent_fleet_lib.fleet_config import FleetConfig
from agent_fleet_lib.skill_loader import require_skill

from . import agent_auth, agent_launch, entries, event_writer, inbox, state_paths, tuis

FINAL = ("done", "cancelled", "superseded", "duplicate")
POLICY_TOOL = Path(__file__).resolve().parents[1] / "fleet_monitor_policy.py"


@dataclass
class Step:
    """One step of the plan: its event, a line for the output, and what runs."""

    event: str
    step: str
    text: str
    old: str
    new: str
    run: Callable[[], None]


def _read(path: Path) -> dict:
    found = yaml_subset.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    return found if isinstance(found, dict) else {}


def _same(value: object, name: str) -> bool:
    return str(value or "").lower() == name.lower()


def _tasks(items: object) -> list[dict]:
    """Return every task and subtask of a board's `todos` list."""
    found: list[dict] = []
    for task in items if isinstance(items, list) else []:
        if isinstance(task, dict):
            found += [task, *_tasks(task.get("subtasks"))]
    return found


def _work_area(config: FleetConfig, policy: dict, names: tuple[str, ...]) -> Path:
    """Return the work area of the policy captain named like the agent's captain, the agent, or its new name."""
    captain = str(config.agents.get(names[0], {}).get("captain") or "")
    for item in policy.get("captains") or []:
        if isinstance(item, dict) and item.get("work_area") and any(
                _same(item.get("name"), name) for name in (captain, *names) if name):
            return Path(str(item["work_area"]))
    return config.work_root


def _board(config: FleetConfig, policy: dict, names: tuple[str, ...]) -> Path:
    work = policy.get("work")
    given = work.get("todos") if isinstance(work, dict) else None
    if not given:
        return config.work_root / config.root / "_data" / "todos.yaml"
    return _work_area(config, policy, names) / str(given)


def _open_tasks(board: Path, old: str) -> list[dict]:
    """Return the open tasks and subtasks of the board whose assignee is `old`."""
    return [task for task in _tasks(_read(board).get("todos")) if task.get("status") not in FINAL
            and isinstance(task.get("assignee"), dict) and _same(task["assignee"].get("name"), old)]


def _claims(board: Path, old: str) -> list[object]:
    """Return the ids of the in-progress tasks and subtasks whose claim is held by `old` (`claim.by.name`)."""
    return [task.get("id") for task in _tasks(_read(board).get("todos")) if task.get("status") == "in_progress"
            and isinstance(task.get("claim"), dict) and isinstance(task["claim"].get("by"), dict)
            and _same(task["claim"]["by"].get("name"), old)]


def _policy_sets(policy: dict, old: str, new: str, old_inbox: Path, new_inbox: Path) -> list[tuple[str, str]]:
    """Return the policy fields that name the agent, each with its new value, and the inbox beside a renamed name."""
    groups = [(f"captains.{number}", item) for number, item in enumerate(policy.get("captains") or [])
              if isinstance(item, dict)]
    groups += [(name, policy[name]) for name in ("quartermaster", "admiral") if isinstance(policy.get(name), dict)]
    found: list[tuple[str, str]] = []
    for prefix, group in groups:
        for field in ("name", "quartermaster", "admiral"):
            if _same(group.get(field), old):
                found.append((f"{prefix}.{field}", new))
                if field == "name" and str(group.get("inbox") or "") == str(old_inbox):
                    found.append((f"{prefix}.inbox", str(new_inbox)))
    if _same(policy.get("quartermaster_captain"), old):
        found.append(("quartermaster_captain", new))
    return found


def _watch_name(item: object) -> str | None:
    if not isinstance(item, dict):
        return None
    return str(item["name"]) if item.get("name") else f"pane:{item['pane']}" if item.get("pane") else None


def _watch_moves(watch: dict, old: str, new: str) -> list[tuple[str, str, str, str]]:
    """Return the watch edits as (captain to add to, name to add, captain to remove from, name to remove)."""
    moves: list[tuple[str, str, str, str]] = []
    captains = watch.get("captains") if isinstance(watch.get("captains"), dict) else {}
    for captain, items in captains.items():
        names = [name for name in (_watch_name(item) for item in items or []) if name]
        moves += [(captain, new, captain, name) for name in names if _same(name, old)]
        if _same(captain, old):
            moves += [(new, name, captain, name) for name in names]
    return moves


def _sessions(config: FleetConfig, key: str, old_home: Path, new_home: Path) -> dict | None:
    definition = tuis.merged(config)[config.agents[key]["tui"]]
    if definition.get("session_scope") != "start_folder":
        return None
    files = (definition.get("session_files") or {}).get("transcripts")
    if not files:
        return {"note": "the sessions of this TUI stay filed under the old folder"}
    return {"from": files.replace("{folder}", _slug(old_home)), "to": files.replace("{folder}", _slug(new_home)),
            "note": "agent launch moves and copies nothing; move or link the old folder before the launch"}


def _slug(folder: Path) -> str:
    return "".join(char if char.isascii() and char.isalnum() else "-" for char in str(folder))


def _checks(config: FleetConfig, process: object, key: str, new: str, policy: dict) -> FleetConfig:
    """Run every check of the plan and return the configuration as it would be after the rename."""
    after = copy.deepcopy(config.body)
    entries.apply(config, after, "rename", key, {"new": new}, None)
    renamed = FleetConfig(config.work_root, config.path, config.fleet, after)
    old_home = agent_launch.home_of(config, key)
    new_home = agent_launch.home_of(renamed, new)
    if old_home.exists() and new_home.exists() and old_home != new_home:
        raise FleetError("config_conflict", f"the home {new_home} already exists", subject=str(new_home))
    if agent_launch.running(process.herdr(), key) is not None:
        raise FleetError("agent_already_running", f"{key} is running; a running agent is not renamed", subject=key,
                         remedies=[remedy("stop it first", ["fleet_agents.py", "agent", "stop", key])])
    claimed = _claims(_board(config, policy, (key, new)), key)
    if claimed:
        raise FleetError("rename_refused", f"{key} has claimed tasks in progress: {', '.join(map(str, claimed))}",
                         subject=key, tasks=claimed,
                         remedies=[remedy("have the captain release each claim, then run the rename again")])
    return renamed


def _plan_file(process: object, fleet: str, name: str, new: str) -> Path:
    """Return the stored plan of the rename `name` to `new`: written before its first step, removed after its last."""
    return state_paths.event_log_file(process.environ, fleet).with_name(f"rename-{name.lower()}-{new.lower()}.yaml")


def _resumed(config: FleetConfig, process: object, name: str, new: str) -> FleetConfig | None:
    """Return the configuration as it was before the map step, when the stored plan of this very rename exists and
    `new` is listed while `name` is not; a running `name` is refused. Else None."""
    held = config.entry_key(new)
    if held is None or config.entry_key(name) is not None or not _plan_file(process, config.fleet, name, new).is_file():
        return None
    if agent_launch.running(process.herdr(), name) is not None:
        raise FleetError("agent_already_running", f"{name} is running; a running agent is not renamed", subject=name,
                         remedies=[remedy("stop it first", ["fleet_agents.py", "agent", "stop", name])])
    before = copy.deepcopy(config.body)
    entries.apply(config, before, "rename", held, {"new": name}, None)
    return FleetConfig(config.work_root, config.path, config.fleet, before)


def rename(config: FleetConfig, process: object, name: str, new: str, dry_run: bool, notes: list[dict]) -> dict:
    """Rename the agent `name` to `new`, or finish a rename whose map step is done; return the steps and the result."""
    key = config.entry_key(name)
    earlier = _resumed(config, process, name, new) if key is None else None
    if key is None and earlier is None:
        raise FleetError("agent_not_found", f"{name!r} is not in the agents map", subject=name,
                         candidates=sorted(config.agents)[:8])
    policy = _read(fleet_config.config_folder(process.environ) / "fleets" / config.fleet / "policy.yaml")
    old_config, renamed = (earlier, config) if earlier else (config, _checks(config, process, key or name, new, policy))
    key = key or name
    old_paths, new_paths = inbox.locate(old_config, key), inbox.locate(renamed, new)
    steps = _steps(old_config, process, key, new, (old_paths, new_paths, earlier is not None), policy, notes)
    if not dry_run:
        _run(config, process, steps, (key, new, (old_paths.home, new_paths.home)), notes)
    document: dict = {"agent": key, "new_name": new, "dry_run": dry_run, "steps": [step.text for step in steps],
                      "relaunch": f"fleet_agents.py agent launch {new}"}
    sessions = _sessions(old_config, key, old_paths.home, new_paths.home)
    return {**document, **({"sessions": sessions} if sessions else {})}


def _run(config: FleetConfig, process: object, steps: list[Step], names: tuple, notes: list[dict]) -> None:
    """Run each step and log it; a log that cannot be written after the home step puts the home back."""
    key, new, (old_home, new_home) = names
    plan = _plan_file(process, config.fleet, key, new)
    state_paths.ensure_folder(plan, notes)
    plan.write_text(yaml_subset.dumps({"old": key, "new": new}), encoding="utf-8")
    for step in steps:
        try:
            step.run()
        except (FleetError, OSError):
            if step.step == "map":
                plan.unlink(missing_ok=True)
            raise
        try:
            event_writer.record(process.environ, config.fleet, process.clock(),
                                (step.event, identity.format_address(new.lower(), config.fleet),
                                 agent_auth.actor(config, process.cwd)),
                                {"agent": key.lower(), "step": step.step, "old": step.old, "new": step.new,
                                 "count": 1},
                                notes=notes)
        except (FleetError, OSError):
            if step.step == "home":
                os.rename(new_home, old_home)
                plan.unlink()
            raise
    plan.unlink()


def _steps(config: FleetConfig, process: object, key: str, new: str, paths: tuple, policy: dict,
           notes: list[dict]) -> list[Step]:
    old_paths, new_paths, resumed = paths
    steps: list[Step] = []
    env = process.environ

    def move_home() -> None:
        new_paths.home.parent.mkdir(parents=True, exist_ok=True)
        os.rename(old_paths.home, new_paths.home)

    def write_map() -> None:
        try:
            entries.write(config, "rename", key, {"new": new}, None, False)
        except (FleetError, OSError) as error:
            if new_paths.home.exists() and not old_paths.home.exists():
                os.rename(new_paths.home, old_paths.home)
            if isinstance(error, OSError):
                raise FleetError("tool_failed", f"the agents map could not be written: {error}",
                                 subject=str(config.path)) from error
            raise

    def complete() -> None:
        later = fleet_config.load(None if config.path is None else str(config.path), env, process.cwd, config.fleet)
        if old_paths.inbox.exists() and not old_paths.inbox.is_relative_to(old_paths.home) \
                and not new_paths.inbox.exists():
            new_paths.inbox.parent.mkdir(parents=True, exist_ok=True)
            os.rename(old_paths.inbox, new_paths.inbox)
        inbox.ensure(later, new, False, notes)

    if old_paths.home.exists() and old_paths.home != new_paths.home:
        steps.append(Step("agent_rename_move", "home", f"rename the home {old_paths.home} to {new_paths.home}",
                          str(old_paths.home), str(new_paths.home), move_home))
    if not resumed:
        steps.append(Step("agent_rename_map", "map", f"rename the entry {key} to {new} in the agents map", key, new,
                          write_map))
    if not (resumed and (new_paths.inbox / "read").is_dir() and not old_paths.inbox.exists()):
        steps.append(Step("agent_rename_move", "inbox", f"move the inbox to {new_paths.inbox} and complete the home",
                          str(old_paths.inbox), str(new_paths.inbox), complete))
    steps += _policy_steps(process, config, key, new, policy, paths)
    steps += _board_steps(process, config, (key, new), policy)
    steps += _watch_steps(process, config, key, new)
    return steps


def _tool(process: object, script: Path, *commands: list[str]) -> Callable[[], None]:
    """Return what runs each command of `script` in order through the process's tool runner."""
    def run() -> None:
        for argv in commands:
            process.tools.run_tool(script, argv, process.environ)

    return run


def _policy_steps(process: object, config: FleetConfig, key: str, new: str, policy: dict, paths: tuple) -> list[Step]:
    return [Step("agent_rename_policy", field, f"set the policy field {field} to {value}", key, value,
                 _tool(process, POLICY_TOOL, ["--fleet", config.fleet, "set", field, value]))
            for field, value in _policy_sets(policy, key, new, paths[0].inbox, paths[1].inbox)]


def _board_steps(process: object, config: FleetConfig, names: tuple[str, str], policy: dict) -> list[Step]:
    key, new = names
    board = _board(config, policy, names)
    steps = []
    for task in _open_tasks(board, key):
        script = require_skill("task-management") / "todos.py"
        argv = ["update", str(task["id"]), "--file", str(board), "--assignee", new, "--assignee-type",
                str(task["assignee"].get("type") or "agent")]
        steps.append(Step("agent_rename_board", "board", f"reassign the task {task['id']} to {new}", key, new,
                          _tool(process, script, argv)))
    return steps


def _watch_steps(process: object, config: FleetConfig, key: str, new: str) -> list[Step]:
    watch = _read(fleet_config.config_folder(process.environ) / "fleets" / config.fleet / "hang_watch.yaml")
    steps = []
    for add_to, add, remove_from, remove in _watch_moves(watch, key, new):
        steps.append(Step("agent_rename_watch", "watch", f"move the watch entry {remove} under {remove_from} to {add} "
                          f"under {add_to}", remove, add, _tool(
                              process, POLICY_TOOL, ["--fleet", config.fleet, "watch", "add", add_to, add],
                              ["--fleet", config.fleet, "watch", "remove", remove_from, remove])))
    return steps
