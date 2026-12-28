"""`agent check`: the differences between the agents map and what herdr reports running.

Satisfies R-FLEET-132 (each difference comes with the command that settles it: `unlisted`, `not_running`,
`wrong_tui`, `wrong_home`, `unmapped`), R-FLEET-212 (an agent folder with no entry is reported, and the rest of the map
is still checked), and the model and effort rule (herdr reports neither, so the check lists both as `unverified` and
never claims they match). Faults come first; `not_running` is information and is counted unless `--all` lists it.

A herdr row is a mapping with `name`, `agent` (the TUI it runs), `cwd`, and the pane. The rows come from herdr's
agent list, read by the caller, so this module runs no herdr command.
"""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path

from agent_fleet_lib.errors import remedy
from agent_fleet_lib.fleet_config import FleetConfig

from . import entries

FAULTS = ("unlisted", "wrong_tui", "wrong_home", "unmapped")


def _finding(code: str, agent: str, detail: dict, command: list[str]) -> dict:
    return {"code": code, "agent": agent, "detail": detail, "command": command}


def _home(config: FleetConfig, key: str) -> Path:
    return config.resolve_path(config.agents_file, key).parent.resolve()


def _is_home_of_fleet(config: FleetConfig, cwd: Path) -> bool:
    root = (config.work_root / config.root).resolve()
    parent = cwd.parent
    return parent == root or parent.parent == root and parent.name.startswith("+")


def _row_findings(config: FleetConfig, row: dict) -> list[dict]:
    name, cwd = str(row.get("name") or ""), Path(str(row.get("cwd") or "")).resolve()
    key = config.entry_key(name)
    if key is None:
        if _is_home_of_fleet(config, cwd):
            return [_finding("unlisted", name, {"cwd": str(cwd), "tui": row.get("agent")},
                             ["fleet_agents.py", "entry", "add", name, "--purpose", "TEXT", "--tui", "TUI"])]
        return []
    found = []
    entry = config.agents[key]
    if row.get("agent") != entry.get("tui"):
        found.append(_finding("wrong_tui", key, {"entry": entry.get("tui"), "live": row.get("agent")},
                              ["fleet_agents.py", "agent", "relaunch", key]))
    if cwd != _home(config, key):
        found.append(_finding("wrong_home", key, {"home": str(_home(config, key)), "cwd": str(cwd)},
                              ["fleet_agents.py", "agent", "relaunch", key]))
    return found


def check(config: FleetConfig, rows: Iterable[dict], show_all: bool) -> dict:
    """Return the `agent check` document; `exit: general_error` when any fault was found."""
    rows = list(rows)
    faults = [item for row in rows for item in _row_findings(config, row)]
    for name, (_lane, path) in entries.folder_map(config).items():
        if config.entry_key(name) is None:
            faults.append(_finding("unmapped", name, {"folder": str(path)},
                                   ["fleet_agents.py", "entry", "add", name, "--purpose", "TEXT", "--tui", "TUI"]))
    live = {str(row.get("name") or "").lower() for row in rows}
    idle = [_finding("not_running", key, {}, ["fleet_agents.py", "agent", "launch", key])
            for key in config.agents if key.lower() not in live]
    unverified = [{"agent": key, "model": "unverified", "effort": "unverified"}
                  for key, entry in config.agents.items()
                  if key.lower() in live and ("model" in entry or "effort" in entry)]
    counts = {code: sum(item["code"] == code for item in faults) for code in FAULTS}
    counts["not_running"] = len(idle)
    document: dict = {"findings": faults + (idle if show_all else []), "unverified": unverified,
                      "summary": {"text": f"{len(faults)} faults, {len(idle)} not running", "counts": counts}}
    if idle and not show_all:
        document["left_out"] = len(idle)
        command = ["fleet_agents.py", "agent", "check", "--all"]
        document["remedies"] = [remedy("list the agents that are not running", command)]
    return {**document, "exit": "general_error"} if faults else document
