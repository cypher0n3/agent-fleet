"""The assignee of a task: one identity record, from a bare name or a `name@fleet` address.

Satisfies R-TODOS-043 (an agent assignee needs an agent type), R-TODOS-044 (a person has no fleet and no human
review flag; the flag is for agents only), R-TODOS-045 (assignee switches edit the current assignee), R-TODOS-046
(clearing), R-FMT-033 and R-FMT-034 (the record is `name`, `fleet`, `type`, and the type is from the closed list),
R-FMT-019 (a bare name is resolved to `name@fleet`).
"""

from __future__ import annotations

from agent_fleet_lib import identity

from .problems import refuse
from .session import Session

SWITCHES = ("assignee", "assignee_type", "requires_human_review", "no_requires_human_review")


def apply(task: dict, args: dict, session: Session) -> None:
    """Set, edit, or clear the task's assignee from the arguments."""
    if args.get("clear_assignee"):
        task.pop("assignee", None)
        return
    if not any(key in args for key in SWITCHES):
        return
    current = task.get("assignee", {})
    name = args.get("assignee") or current.get("name")
    kind = args.get("assignee_type") or current.get("type")
    if not name:
        raise refuse("field_missing", "an assignee switch needs the task to have an assignee, or --assignee NAME",
                     subject=task["id"], field="assignee")
    if not kind:
        raise refuse("field_missing", f"the assignee {name!r} needs --assignee-type", subject=task["id"],
                     field="assignee_type", candidates=sorted(session.types()))
    record = _person(name, kind, args) if kind == "human" else _agent(name, kind, current, session)
    if _review(args, current) and kind != "human":
        _check_review(record)
        record["requires_human_review"] = True
    task["assignee"] = record


def _review(args: dict, current: dict) -> bool:
    if args.get("no_requires_human_review"):
        return False
    return bool(args.get("requires_human_review", current.get("requires_human_review")))


def _person(name: str, kind: str, args: dict) -> dict:
    if "@" in name:
        raise refuse("field_conflict", f"a person has no fleet: {name!r}", subject=name)
    if args.get("requires_human_review"):
        raise refuse("field_conflict", "requires-human-review applies only to an agent assignee", subject=name)
    return {"name": name, "type": kind}


def _agent(name: str, kind: str, current: dict, session: Session) -> dict:
    fleet = current.get("fleet") if current.get("name") == name.partition("@")[0] else None
    address = identity.resolve(name, fleet or session.fleet)
    bare, fleet = identity.parse_address(address)
    return identity.make_identity(bare, fleet, kind, session.types()).record()


def _check_review(record: dict) -> None:
    if record["type"] == "lane":
        raise refuse("field_conflict", "requires-human-review applies only to an agent assignee",
                     subject=record["name"])
