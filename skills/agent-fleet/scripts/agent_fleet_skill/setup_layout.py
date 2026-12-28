"""The `config`, `work-root`, `inboxes`, and `agent-homes` areas of the setup check.

Satisfies R-SETUP-002 (the fleet configuration and where it lives, the work root layout, agent homes, inboxes),
R-PEER-010 (missing homes and inboxes are completed through `inbox.ensure`, with `created` notes, or `would_create`
on a dry run), and the safe-name rule of docs/specs/fleet-setup-check.md#areas: an entry whose `lane` is not a safe
name is a `wrong` item of `config` and is left out of every other area.
"""

from __future__ import annotations

from agent_fleet_lib import fleet_config, identity
from agent_fleet_lib.errors import FleetError

from . import entries, inbox
from .setup_context import Context
from .setup_report import item, step

OLD_PLACES = ("fleet-config.yaml", "agent_files/fleet-config.yaml")
HOME_RULES = ("lane_is_agent", "lane_captains")


def usable(ctx: Context) -> list[str]:
    """Return the agent keys whose `lane` is a safe name (or absent); no path is built from the others."""
    keys = []
    for key, entry in ctx.config.agents.items():
        try:
            if entry.get("lane"):
                identity.check_name(entry["lane"], "lane")
        except FleetError:
            continue
        keys.append(key)
    return keys


def _unsafe_lanes(ctx: Context) -> list[dict]:
    safe = usable(ctx)
    return [item("config", f"lane.{key}", "wrong", f"the lane {entry['lane']!r} of {key} is not a safe name")
            for key, entry in ctx.config.agents.items() if key not in safe]


def _file_item(ctx: Context, error: FleetError | None) -> dict:
    if error is not None:
        return item("config", "file", "wrong", error.message)
    if ctx.config.path is not None:
        return item("config", "file", "present", f"using {ctx.config.path}")
    return item("config", "file", "missing", "no fleet configuration file exists", step(
        "The configuration names the agents and where they live.", "Where should the fleet configuration live?",
        [f"Per-user, under {ctx.folder}", f"Tracked, under {ctx.config.work_root / ctx.config.root}"]))


def config_items(ctx: Context, error: FleetError | None) -> list[dict]:
    """Return the items of the `config` area; `error` is why the selected file could not be read, if it could not."""
    found = [_file_item(ctx, error)]
    tracked = [ctx.config.work_root / fleet_config.DEFAULT_ROOT / name for name in fleet_config.CONFIG_NAMES]
    per_user = [ctx.folder / name for name in fleet_config.CONFIG_NAMES]
    for label, group in (("tracked", tracked), ("per-user", per_user)):
        both = [path for path in group if path.is_file()]
        if len(both) == 2:
            found.append(item("config", f"{label}-both", "wrong",
                              f"both {both[0]} and {both[1]} exist; keep one"))
    shadowed = [path for path in tracked if path.is_file()]
    if shadowed and any(path.is_file() for path in per_user):
        found.append(item("config", "tracked-ignored", "wrong",
                          f"{shadowed[0]} is ignored because a per-user file exists and wins whole"))
    found += [item("config", f"old-place.{name}", "wrong", f"{ctx.config.work_root / name} is at an old place; "
                   "nothing reads it") for name in OLD_PLACES if (ctx.config.work_root / name).is_file()]
    named = ctx.config.body.get("fleet")
    if named and ctx.fleet and named.lower() != ctx.fleet.lower():
        found.append(item("config", "fleet-name", "wrong", f"the file names the fleet {named!r}, not {ctx.fleet!r}"))
    found += _unsafe_lanes(ctx)
    for problem in entries.problems(ctx.config, folders=False):
        if problem["rule"] not in HOME_RULES and problem["rule"] != "role":
            found.append(item("config", f"{problem['rule']}.{problem['agent'] or 'map'}", "wrong", problem["message"]))
    return found


def work_root_items(ctx: Context) -> list[dict]:
    """Return the items of the `work-root` area: the agent root and its `_data` folder."""
    root = ctx.config.work_root / ctx.config.root
    found = []
    for name, path in (("agents", root), ("data", root / "_data")):
        found.append(item("work-root", name, "present", str(path)) if path.is_dir() else item(
            "work-root", name, "missing", f"{path} does not exist", step(
                "The fleet keeps its agents, task board, and logs under this folder.", f"Create {path}?",
                ["Yes, create it", "No, not now"])))
    return found


def inbox_items(ctx: Context) -> list[dict]:
    """Complete each known agent's home, inbox, `read/`, and `.gitignore`; return the items of `inboxes`."""
    found = []
    for key in usable(ctx):
        added: list[dict] = []
        try:
            paths = inbox.ensure(ctx.config, key, ctx.dry_run, added)
        except FleetError as error:
            found.append(item("inboxes", f"inbox.{key}", "wrong", error.message, code="inbox_unusable", subject=key))
            continue
        ctx.notes.extend(added)
        left = [note["file"] for note in added if note["file"] != str(paths.home)] if ctx.dry_run else []
        if left:
            found.append(item("inboxes", f"inbox.{key}", "missing", f"missing: {', '.join(left)}", step(
                "An agent reads its messages from its inbox.", f"Create the inbox of {key}?",
                ["Yes, create it", "No, not now"])))
        else:
            found.append(item("inboxes", f"inbox.{key}", "present", str(paths.inbox)))
    return found


def _home_item(ctx: Context, key: str) -> dict:
    try:
        home = inbox.locate(ctx.config, key).home
    except FleetError as error:
        return item("agent-homes", f"home.{key}", "wrong", error.message)
    if home.is_dir():
        return item("agent-homes", f"home.{key}", "present", str(home))
    return item("agent-homes", f"home.{key}", "missing", f"{home} does not exist", step(
        f"{key} starts in its own folder.", f"Create the folder of {key}?", ["Yes, create it", "No, not now"]))


def _folder_items(ctx: Context) -> list[dict]:
    found = []
    for name, (lane, path) in entries.folder_map(ctx.config).items():
        key = ctx.config.entry_key(name)
        if key is None:
            found.append(item("agent-homes", f"unlisted.{name}", "wrong",
                              f"the folder {path} has no entry in the agents map"))
        elif (ctx.config.agents[key].get("lane") or None) != lane:
            found.append(item("agent-homes", f"lane.{key}", "wrong",
                              f"the lane of {key} is {ctx.config.agents[key].get('lane')!r} but its folder is in "
                              f"{lane!r}; move the folder or change the lane"))
    return found


def home_items(ctx: Context) -> list[dict]:
    """Return the items of the `agent-homes` area."""
    found = [_home_item(ctx, key) for key in usable(ctx)]
    found += _folder_items(ctx)
    found += [item("agent-homes", f"{problem['rule']}.{problem['agent'] or 'lanes'}", "wrong", problem["message"])
              for problem in entries.problems(ctx.config, folders=False) if problem["rule"] in HOME_RULES]
    return found
