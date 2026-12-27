"""Who a message is from: the sender's `name@fleet`, its role, and the rules that keep an agent from posing.

Satisfies R-FMT-018 and R-FMT-019 (a stored sender is `name@fleet`; a bare name gets the fleet), R-FMT-020 and
R-FMT-032 (`fleet-monitor` only from an external caller, `operator` and any name that begins with it never),
R-FLEET-017 (the header names the sender, the role when known, the pane, and says it is not the operator),
R-FLEET-218 (the fleet is the flag, `FLEET_MONITOR_FLEET`, or the configuration's `fleet`, else the lowercase name
of the caller's workspace), R-SEND-016 (the caller check prevents mistakes and is not a security boundary).
"""

from __future__ import annotations

from dataclasses import dataclass, replace

from agent_fleet_lib import caller, identity
from agent_fleet_lib.records import note

from .context import Context
from .outcomes import refuse
from .runner import list_workspaces

OPERATOR = "operator"


@dataclass(frozen=True)
class Sender:
    """The sender of one message: `name@fleet`, its role from the agents map when it has one."""

    address: str
    role: str | None = None


def check_flags(ctx: Context, given: str | None, external: bool) -> None:
    """Refuse a misused `--external-caller` and a reserved `--from`; each is a usage error."""
    if external and not given:
        raise refuse("external_caller_misuse", "--external-caller needs --from")
    if external and (ctx.environ.get("HERDR_ENV") == "1" or ctx.own_pane):
        raise refuse("external_caller_misuse", "--external-caller is refused inside a herdr pane "
                                               "(HERDR_ENV=1 or HERDR_PANE_ID is set)")
    name = (given or "").partition("@")[0]
    if name.casefold().startswith(OPERATOR):
        raise refuse("reserved_sender", f"--from {given} is reserved: no sender may claim the operator name")
    if identity.is_reserved(name) and not external:
        raise refuse("reserved_sender", f"--from {given} is reserved for --external-caller")


def _workspace_fleet(ctx: Context) -> str | None:
    """Return the lowercase label of the caller's workspace, the last fallback for the fleet name."""
    workspace = ctx.environ.get("HERDR_WORKSPACE_ID")
    for row in list_workspaces(ctx.runner) if workspace else ():
        if (row.get("workspace_id") or row.get("id")) == workspace and (row.get("label") or row.get("name")):
            return str(row.get("label") or row.get("name")).lower()
    return None


def fleet_name(ctx: Context) -> str | None:
    """Return the fleet name: the configuration's (flag, environment, or its `fleet` key), else the workspace's."""
    config = ctx.config()
    return (config.fleet if config else None) or ctx.fleet_flag or _workspace_fleet(ctx)


def address(name: str, fleet: str) -> str:
    """Return `name@fleet` with the name in its map key's spelling; both parts must be valid names in lowercase."""
    identity.check_name(name.lower())
    identity.check_name(fleet, "fleet")
    return f"{name}@{fleet}"


def _missing(what: str) -> Exception:
    return refuse("missing_header_part", f"{what}; pass --from NAME@FLEET")


def resolve(ctx: Context, given: str | None) -> Sender:
    """Return the sender: `--from NAME@FLEET`, a bare `--from NAME` in the caller's fleet, or the agent whose home
    holds the working directory. The name takes the spelling of its agents map key, with a `normalized` note."""
    config = ctx.config()
    if given is None:
        if config is None:
            raise _missing("no fleet configuration was found to name the caller")
        fleet = fleet_name(ctx)
        if fleet is None:
            raise _missing("no fleet name is known")
        found = caller.identify(replace(config, fleet=fleet), ctx.cwd)
        name, fleet = found.name, found.fleet
    else:
        name, _, fleet = given.partition("@")
        fleet = fleet or fleet_name(ctx) or ""
        if not fleet:
            raise _missing(f"{given!r} has no fleet")
        key = config.entry_key(name) if config else None
        if key is not None and key != name:
            ctx.notes.append(note("normalized", switch="from", old=name, new=key))
            name = key
    agent = (config.agents.get(config.entry_key(name) or "") or {}) if config else {}
    return Sender(address(name, fleet), agent.get("role"))
