"""The `names`, `envoy`, and policy-captain items of the setup check.

Satisfies R-SETUP-007 (the captain, or an admiral acting as captain, is found by `role`; every agent has one known
role; the user is asked each name and role, and each name question says the name is the operator's choice),
R-FLEET-222 and R-FLEET-223 (each policy captain's name is compared, without regard to case, with the agents map of
its work area), R-ROLE-027 (the `relays` item), R-SETUP-002 (the envoy, and `setup.envoy: declined`), and Q-ROLES (a
map with entries and no `role` key is refused with `old_format` by `roles.role_of`).
"""

from __future__ import annotations

import re
from pathlib import Path

from agent_fleet_lib import fleet_config
from agent_fleet_lib.errors import FleetError

from . import roles, setup_policy
from .setup_context import Context
from .setup_report import item, step

FRIENDLY = ("Unique names make it easier to tell the agents apart, and they are colorful and make working with them "
            "more fun.")
PLACEHOLDER = re.compile(r"captain\d*", re.IGNORECASE)
DEFAULTS = {"captain": "captain", "envoy": "Envoy"}


def _holders(ctx: Context, role: str) -> list[str]:
    return [key for key in ctx.config.agents if roles.role_of(ctx.config, key) == role]


def _name_step(what: str) -> dict:
    return {"name_question": f"What do you want to name the {what}? The name is your choice.",
            "suggested_name": DEFAULTS[what]}


def _wants_envoy(ctx: Context) -> bool:
    return (ctx.config.value("setup.envoy") != "declined" and roles.standalone_captain(ctx.config) is None
            and not _holders(ctx, "envoy"))


def _next_name(ctx: Context) -> dict:
    if not _holders(ctx, "captain") and not _holders(ctx, "admiral"):
        return _name_step("captain")
    return _name_step("envoy") if _wants_envoy(ctx) else {}


def _captain_item(ctx: Context) -> dict:
    captains, admirals = _holders(ctx, "captain"), _holders(ctx, "admiral")
    if captains:
        return item("names", "captain", "present", f"the captain is {captains[0]}")
    if admirals:
        return item("names", "captain", "present", f"no captain; the admiral {admirals[0]} acts as captain")
    return item("names", "captain", "missing", "no agent has the role captain, and none has the role admiral to act "
                "as captain", step(FRIENDLY, "What do you want to name the captain?",
                                   ["Name it yourself", "Use the default name captain"], 0, **_name_step("captain")))


def _role_step(ctx: Context, key: str) -> dict:
    catalog = roles.merged(ctx.config)
    return step(f"Each agent has one role, so the fleet knows what {key} is for.", f"Which role has {key}?",
                [f"{name}: {role['purpose']}" for name, role in sorted(catalog.items())], None,
                **_next_name(ctx))


def _role_items(ctx: Context) -> list[dict]:
    try:
        catalog = roles.merged(ctx.config)
    except FleetError as error:
        return [item("names", "roles", "wrong", error.message)]
    found = []
    for key, entry in ctx.config.agents.items():
        role = roles.role_of(ctx.config, key)
        if role is None:
            kind = "a detected persistent agent" if entry.get("lifetime") == "persistent" else "an agent"
            found.append(item("names", f"role.{key}", "missing", f"{key} is {kind} with no role",
                              _role_step(ctx, key)))
        elif role not in catalog:
            found.append(item("names", f"role.{key}", "wrong", f"the role {role!r} of {key} is not in the role list",
                              _role_step(ctx, key)))
        else:
            found.append(item("names", f"role.{key}", "present", f"{key} has the role {role}"))
    return found


def _lane_roles(ctx: Context) -> list[dict]:
    lanes: dict[str, set] = {}
    for entry in ctx.config.agents.values():
        if entry.get("lane"):
            lanes.setdefault(entry["lane"], set()).add(entry.get("role"))
    return [item("names", f"lane-roles.{lane}", "wrong", f"the peers of the lane {lane!r} have different roles")
            for lane, found in sorted(lanes.items()) if len(found) > 1]


def _relays_item(ctx: Context) -> dict:
    if "relays" in ctx.config.body:
        return item("names", "relays", "present", "relays are set")
    return item("names", "relays", "missing", "the configuration has no relays key", step(
        "Relays are the agents trusted to pass on the owner's words.", "Which agents may relay for the owner?",
        ["Only the owner, no relays", "Name the relays"]))


def _target(ctx: Context, area: object) -> tuple[dict | None, bool]:
    """Return the agents map of a work area, and whether the area's configuration was readable."""
    if setup_policy.same_folder(area, ctx.config.work_root):
        return ctx.config.agents, True
    if not isinstance(area, str) or not Path(area).is_dir():
        return None, False
    try:
        config = fleet_config.load(None, {**ctx.environ, fleet_config.WORK_ROOT_VARIABLE: area,
                                          fleet_config.CONFIG_VARIABLE: ""}, Path(area), ctx.fleet)
    except FleetError:
        return None, False
    return config.agents, True


def _compare(ctx: Context, item_id: str, name: str, area: object, command: str) -> dict:
    agents, readable = _target(ctx, area)
    placeholder = PLACEHOLDER.fullmatch(name) is not None
    if not readable:
        return item("names", item_id, "info", f"the configuration of {area} cannot be read, so {name} is not compared")
    if not agents:
        return item("names", item_id, "info" if placeholder else "present",
                    f"{name} is a placeholder and the agents map of {area} has no entries" if placeholder
                    else f"{name} is not compared: the agents map of {area} has no entries")
    if name.lower() in {key.lower() for key in agents}:
        return item("names", item_id, "present", f"{name} is in the agents map of {area}")
    seat = next((key for key, entry in agents.items() if entry.get("role") == "captain"), "SEAT")
    seeded = " It is a seeded placeholder name." if placeholder else ""
    return item("names", item_id, "wrong", f"the policy names {name}, which has no entry in the agents map of "
                f"{area}.{seeded} Fix: fleet_monitor_policy.py --fleet {ctx.fleet} set {command} {seat}")


def policy_items(ctx: Context) -> list[dict]:
    """Return one item for each policy captain, or the acting admiral, comparing its name with the agents map."""
    body, unread = setup_policy.read(ctx)
    if unread is not None:
        return [item("names", "policy", "info", unread)]
    if body is None:
        return []
    found = [_compare(ctx, f"policy-captains.{number}.name", str(entry.get("name") or "captain"),
                      entry.get("work_area"), f"captains.{number}.name")
             for number, entry in enumerate(setup_policy.captains(body))]
    admiral = setup_policy.acting_admiral(body)
    if admiral:
        found.append(_compare(ctx, "policy-admiral.name", str(admiral.get("name") or "admiral"),
                              admiral.get("work_area"), "admiral.name"))
    return found


def check(ctx: Context) -> list[dict]:
    """Return the items of the `names` area."""
    return [_captain_item(ctx), *_role_items(ctx), *_lane_roles(ctx), _relays_item(ctx), *policy_items(ctx)]


def envoy(ctx: Context) -> list[dict]:
    """Return the item of the `envoy` area."""
    holders = _holders(ctx, "envoy")
    if holders:
        return [item("envoy", "envoy-agent", "present", f"the envoy is {holders[0]}")]
    if ctx.config.value("setup.envoy") == "declined":
        return [item("envoy", "envoy-agent", "present", "an envoy was declined (setup.envoy: declined)")]
    if roles.standalone_captain(ctx.config) is not None:
        return [item("envoy", "envoy-agent", "info", "a standalone captain needs no envoy")]
    return [item("envoy", "envoy-agent", "missing", "no agent has the role envoy", step(
        "An envoy gives the user one clean thread to direct the fleet.", "Do you want an envoy agent?",
        ["Yes, add an envoy", "No, not now"], 0, **_name_step("envoy")))]
