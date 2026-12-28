"""The `task-board`, `decision-log`, and `work-log` areas of the setup check.

Satisfies R-SETUP-002 (the task board, the decision log, the work log root and its time zone) and
docs/specs/fleet-setup-check.md#work-log-root-repair (the check reports the repair question and writes nothing: it
never guesses a zone, and the repair is applied only on the user's answer).
"""

from __future__ import annotations

from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from agent_fleet_lib import file_check, yaml_subset
from agent_fleet_lib.errors import FleetError
from agent_fleet_lib.fileio import read_text

from . import roles
from .setup_context import Context
from .setup_report import item, step

ROOT_KIND = "agent-fleet-work-log-root"
ROOT_FILE = "work-log.yaml"
FILES = {"task-board": ("todos.yaml", "agent-fleet-todo", "task file", "todos.py init"),
         "decision-log": ("decisions.yaml", "agent-fleet-decision-log", "decision log", "decision_log.py init")}


def _valid_zone(name: object) -> bool:
    try:
        ZoneInfo(str(name))
    except (ZoneInfoNotFoundError, ValueError, OSError):
        return False
    return isinstance(name, str)


def _read_file(area: str, ctx: Context) -> dict:
    name, kind, label, command = FILES[area]
    path = ctx.config.work_root / ctx.config.root / "_data" / name
    standalone = roles.standalone_captain(ctx.config) is not None
    if not path.is_file():
        if standalone:
            return item(area, area, "info", f"{path} does not exist; a standalone captain needs none")
        return item(area, area, "missing", f"{path} does not exist", step(
            f"The fleet keeps its {label} here.", f"Create the {label} with {command}?",
            ["Yes, create it", "No, not now"]))
    try:
        file_check.read_header(path, kind)
        yaml_subset.loads(read_text(path))
    except (FleetError, yaml_subset.YamlError, OSError, UnicodeDecodeError) as error:
        return item(area, area, "wrong", f"{path} is not a valid {label}: {getattr(error, 'message', error)}")
    return item(area, area, "present", str(path))


def board_items(ctx: Context) -> list[dict]:
    """Return the item of the `task-board` area: the file exists and reads as a task file."""
    return [_read_file("task-board", ctx)]


def log_items(ctx: Context) -> list[dict]:
    """Return the item of the `decision-log` area; `info` when the decision-log skill is not installed."""
    if not (ctx.skills_root / "decision-log" / "SKILL.md").is_file():
        return [item("decision-log", "decision-log", "info", "the decision-log skill is not installed; not checked")]
    return [_read_file("decision-log", ctx)]


def work_log_root(ctx: Context) -> Path:
    """Return the work log root: `work_log.root` of the configuration, else `<agent root>/_data/worklog/`."""
    return ctx.config.work_log_root(ctx.environ) or ctx.config.work_root / ctx.config.root / "_data" / "worklog"


def _recovered(root: Path) -> tuple[str, Path] | None:
    """Return the zone and the newest day file (by name) that supplies a valid `meta.timezone`."""
    for day in sorted(root.glob("*/*.yaml"), key=lambda path: path.name, reverse=True):
        try:
            zone = yaml_subset.loads(read_text(day))["meta"]["timezone"]
        except (yaml_subset.YamlError, OSError, UnicodeDecodeError, KeyError, TypeError):
            continue
        if _valid_zone(zone):
            return zone, day
    return None


def _repair_step(root: Path, why: str) -> dict:
    found = _recovered(root)
    ask = "Which IANA time zone does the work log use? The check never guesses one."
    if found is None:
        return step(why, ask, ["Name the zone"], None)
    zone, day = found
    return step(why, f"Write the root file with the zone {zone} from {day.name}?",
                ["Yes, write it (copy the old file first)", "No, I will name another zone"], 0,
                zone=zone, source=str(day))


def _root_state(root: Path) -> tuple[str, str | None]:
    """Return `ok`, `missing`, `unreadable`, or `zone`, and the detail."""
    path = root / ROOT_FILE
    if not path.is_file():
        return "missing", None
    try:
        file_check.read_header(path, ROOT_KIND)
        zone = yaml_subset.loads(read_text(path))["timezone"]
    except (FleetError, yaml_subset.YamlError, OSError, UnicodeDecodeError, KeyError, TypeError) as error:
        return "unreadable", str(getattr(error, "message", error))
    return ("ok", zone) if _valid_zone(zone) else ("zone", str(zone))


def work_log_items(ctx: Context) -> list[dict]:
    """Return the item of the `work-log` area."""
    root = work_log_root(ctx)
    state, detail = _root_state(root)
    days = sorted(root.glob("*/*.yaml")) if root.is_dir() else []
    if state == "ok":
        return [item("work-log", "root", "present", f"{root} uses the zone {detail}")]
    if state == "missing" and not days:
        return [item("work-log", "root", "present", f"{root} has no day files yet; the first entry creates the root")]
    why = "Day boundaries of the work log follow the zone of its root file."
    if state == "missing":
        return [item("work-log", "root", "wrong", f"{root} has day files and no {ROOT_FILE}", _repair_step(root, why))]
    if state == "unreadable":
        return [item("work-log", "root", "wrong", f"{root / ROOT_FILE} cannot be read: {detail}",
                     _repair_step(root, why))]
    return [item("work-log", "root", "wrong", f"{root / ROOT_FILE} names the unknown time zone {detail!r}",
                 step(why, "Which IANA time zone does the work log use? The check never guesses one.",
                      ["Name the zone"], None))]
