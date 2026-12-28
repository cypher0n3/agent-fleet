"""The role catalog, the role of an agent, the standalone captain, and the relay and routine-work lists.

Satisfies R-ROLE-001 (the shipped list is data, `references/roles.yaml`), R-ROLE-002 (the project's `roles` map is
merged over it by role name, and a role may redefine a shipped one), R-ROLE-005 (a role's subagent is a definition in
`agent_sources/`; one that is not there is a configuration error), R-ROLE-003 and R-ROLE-004 (the role is the entry's
`role` field and never the name; a map with no `role` keys is refused as `old_format`, owner ruling Q-ROLES),
R-ROLE-023 (the standalone captain), R-ROLE-027 and R-ROLE-028 (`relays` and `routine_work`).

The catalog is read only when a caller asks for it, so a caller with no role overrides or entry roles never loads it.
"""

from __future__ import annotations

from agent_fleet_lib import caller, identity, yaml_subset
from agent_fleet_lib.errors import FleetError, remedy
from agent_fleet_lib.fileio import read_text
from agent_fleet_lib.fleet_config import FleetConfig
from agent_fleet_lib.input_repair import MAX_CANDIDATES

from .tuis import REFERENCES

ROLE_KEYS = frozenset({"purpose", "subagent", "dispatched", "read_only"})
ROUTINE_ITEMS = ("status-report", "read-only-check", "written-plan", "skills-sync")


def _bad(message: str, subject: object, **details: object) -> FleetError:
    return FleetError("config_invalid", message, subject=str(subject), **details)


def shipped() -> dict:
    """Return the shipped role catalog."""
    return yaml_subset.loads(read_text(REFERENCES / "roles.yaml"))["roles"]


def _check_role(name: str, role: object, known: frozenset[str]) -> dict:
    if not isinstance(role, dict) or set(role) - ROLE_KEYS or not {"purpose", "subagent", "dispatched"} <= set(role):
        raise _bad(f"the role {name!r} holds `purpose`, `subagent`, `dispatched`, and optional `read_only`", name)
    if not isinstance(role["purpose"], str) or not isinstance(role["dispatched"], bool) \
            or not isinstance(role.get("read_only", False), bool):
        raise _bad(f"the role {name!r} has a value of the wrong type", name)
    if role["subagent"] is not None and role["subagent"] not in known:
        raise _bad(f"the role {name!r} names the subagent {role['subagent']!r}, which has no definition",
                   name, candidates=sorted(known)[:MAX_CANDIDATES])
    return role


def subagents(config: FleetConfig) -> frozenset[str]:
    """Return the subagent definitions: the file stems of the agent definitions folder."""
    folder = identity.definitions_folder(caller.SKILLS_ROOT, config.body.get("agent_types", {}).get("source"))
    return frozenset(identity.definitions_source(folder)())


def merged(config: FleetConfig) -> dict:
    """Return the shipped roles with the project's `roles` merged over them by name, every one checked."""
    found = {**shipped(), **config.body.get("roles", {})}
    known = subagents(config)
    return {name: _check_role(name, role, known) for name, role in found.items()}


def _require_roles(config: FleetConfig) -> None:
    """Refuse a map with no `role` key in any entry: it is the old format, and no role is read from a name."""
    if config.agents and not any("role" in entry for entry in config.agents.values()):
        raise FleetError("old_format", "no entry of the agents map has a role key; the map is in the old format",
                         subject="agents", remedies=[remedy("migrate the fleet files", ["agent-fleet-migrate"])])


def role_of(config: FleetConfig, key: str) -> str | None:
    """Return the `role` of the agent `key`, or None for an entry with none; a map with no `role` keys is refused."""
    _require_roles(config)
    return config.agents[key].get("role")


def check_entry_roles(config: FleetConfig) -> list[str]:
    """Return a problem for each entry whose role is not in the merged list, and for each lane whose peers differ."""
    _require_roles(config)
    entries = config.agents
    names = sorted(merged(config))
    problems = [f"{key}: the role {entry['role']!r} is not in the role list" for key, entry in entries.items()
                if "role" in entry and entry["role"] not in names]
    lanes: dict[str, set[object]] = {}
    for entry in entries.values():
        if entry.get("lane"):
            lanes.setdefault(entry["lane"], set()).add(entry.get("role"))
    problems += [f"the peers of the lane {lane!r} have different roles" for lane, found in sorted(lanes.items())
                 if len(found) > 1]
    return problems


def standalone_captain(config: FleetConfig) -> str | None:
    """Return the name of the captain of a map that holds exactly that one entry, else None (R-ROLE-023)."""
    if len(config.agents) != 1:
        return None
    key = next(iter(config.agents))
    return key if role_of(config, key) == "captain" else None


def _safe_address(text: object) -> str:
    if not isinstance(text, str) or text.count("@") != 1:
        raise _bad("a relay is written name@fleet", text)
    for part in text.split("@"):
        identity.check_name(part.lower())
    return text


def relays(config: FleetConfig) -> list[str]:
    """Return the trusted relays, unique without regard to case; unset or empty means only the owner."""
    found = config.value("relays", [])
    if not isinstance(found, list):
        raise _bad("relays is a list of name@fleet identities", "relays")
    seen: dict[str, str] = {}
    for item in found:
        if seen.setdefault(_safe_address(item).lower(), item) != item:
            raise _bad(f"the relays {seen[item.lower()]!r} and {item!r} differ only in case", "relays")
    return list(found)


def routine_work(config: FleetConfig) -> list[str]:
    """Return the routine-work items: all four when unset; a set list replaces them and holds only known items."""
    found = config.value("routine_work")
    if found is None:
        return list(ROUTINE_ITEMS)
    if not isinstance(found, list) or len(set(found)) != len(found) or set(found) - set(ROUTINE_ITEMS):
        raise _bad(f"routine_work is a list of distinct items from {list(ROUTINE_ITEMS)}", "routine_work",
                   candidates=list(ROUTINE_ITEMS))
    return list(found)
