"""What the gate evidence on a unit's task says about each child: the one reading `landing` and `pin` share.

Satisfies R-META-003, R-META-004, and R-META-005 (docs/specs/meta-repos.md#gate-evidence and #lands-together-failure):
the latest entry of a child decides; a gate entry counts when its `command` is `meta.gates[child]` and its
`exit_status` is 0, and a request entry counts when it says `passed: true`.
"""

from __future__ import annotations

from agent_fleet_lib.errors import FleetError
from agent_fleet_lib.fleet_config import FleetConfig

from . import board, git_run, meta_board, meta_inventory


def unit_repos(config: FleetConfig, task: dict) -> list[str]:
    """Return the task's `repos` in landing order without the meta repository's own name; each must be a child."""
    meta_name = meta_inventory.meta_root(config).resolve().name
    known = [item.name for item in meta_inventory.children(config)]
    names = [name for name in board.repos_of(task) if name != meta_name]
    for name in names:
        if name not in known:
            raise FleetError("invalid_input", f"the task {task['id']} names {name!r}, which is not a child",
                             subject=name, candidates=known)
    return names


def problem(config: FleetConfig, name: str, entry: dict) -> str | None:
    """Return why the pin would refuse `entry` apart from where its commit is, or None when it would accept it."""
    if "request" in entry:
        return None if entry.get("passed") is True else "the request is not recorded as passed"
    gate = meta_inventory.gates(config).get(name)
    if gate is None:
        return f"no gate is configured for {name} in meta.gates"
    if entry.get("command") != gate:
        return f"the gate command {entry.get('command')!r} is not the configured {gate!r}"
    if entry.get("exit_status") not in (0,):
        return f"the gate exited with {entry.get('exit_status')}"
    return None


def reachable(item: meta_inventory.Child, commit: str, tip: str) -> bool:
    """Whether `commit` is reachable from `tip` in the child."""
    return git_run.succeeds(item.folder, "merge-base", "--is-ancestor", commit, tip)


def states(config: FleetConfig, task: dict) -> list[dict]:
    """Return the landing state of each child of the unit: `landed`, `green`, `red`, or `pending`."""
    found = []
    for name in unit_repos(config, task):
        item = meta_inventory.child(config, name)
        entry = meta_board.latest(task, name)
        row: dict = {"name": name}
        if entry is None:
            row["state"] = "pending"
        else:
            row["commit"] = str(entry.get("commit"))
            why = problem(config, name, entry)
            if why:
                row["state"], row["problem"] = "red", why
            else:
                row["state"] = "landed" if reachable(item, row["commit"], meta_inventory.tip(item)) else "green"
        found.append(row)
    return found


def verdict(rows: list[dict]) -> dict:
    """Return the landing result of the children's states: `hold`, `land`, `ready_to_pin`, or `blocked`."""
    names = {state: [row["name"] for row in rows if row["state"] == state] for state in
             ("landed", "green", "red", "pending")}
    if names["landed"] and names["red"]:
        return {"result": "blocked", "exit": "general_error",
                "detail": f"landed: {', '.join(names['landed'])}; failed: {', '.join(names['red'])}"}
    if names["red"] or names["pending"]:
        return {"result": "hold", "exit": "refused_retryable",
                "detail": f"not green: {', '.join(names['red'] + names['pending'])}"}
    if names["green"]:
        return {"result": "land", "next": next(row["name"] for row in rows if row["state"] == "green"),
                "detail": "every child is green or landed"}
    return {"result": "ready_to_pin", "detail": "every child has landed"}
