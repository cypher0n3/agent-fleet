"""A status change: the machine's check, the fields each status needs, the history entry, and the claim.

Satisfies R-STATE-009 and R-STATE-054 (a change follows the declared transitions; a final status goes back to
`pending` only with the explicit reopen switch), R-STATE-010 (every change adds one history entry that no command
edits), R-STATE-041 (a claim exists only while in progress), R-STATE-042 and R-STATE-056 (the field rules; no
stored completion time), R-TODOS-038 to R-TODOS-041 (done and start shortcuts, a blocked reason implies blocked),
R-TODOS-084 (a blocked reason goes when the task leaves blocked), R-TODOS-110 to R-TODOS-112 (backdated changes),
R-PEER-006 (a start by another peer is refused; outside a fleet no claim is recorded).
"""

from __future__ import annotations

from agent_fleet_lib.errors import FleetError, remedy

from . import claims, when
from .models import FIELD_SWITCHES, STATUS_FIELDS, TASK
from .problems import refuse
from .session import Session

OWNER_OF = {field: owner for owner, field in STATUS_FIELDS.items()}


def requested_status(args: dict) -> str | None:
    """Return the status the arguments ask for: `--status`, else the one a status field implies; refuse a clash."""
    given = [field for field in OWNER_OF if field in args]
    implied = {OWNER_OF[field] for field in given}
    status = args.get("status")
    if status is not None and implied - {status}:
        field = next(field for field in given if OWNER_OF[field] != status)
        raise refuse("field_conflict", f"{FIELD_SWITCHES[field]} belongs to the status {OWNER_OF[field]}, not {status}",
                     subject=field, remedies=[remedy(f"use --status {OWNER_OF[field]} or drop the switch")])
    if len(implied) > 1:
        raise refuse("field_conflict", f"{', '.join(FIELD_SWITCHES[f] for f in given)} name different statuses",
                     subject=given)
    return status or next(iter(implied), None)


def apply(task: dict, args: dict, session: Session) -> None:
    """Change the task's status as the arguments ask, or edit the field of the status it already has."""
    requested = requested_status(args)
    if requested is None:
        return
    current = task["status"]
    if requested == current:
        _same_status(task, args, session)
        return
    try:
        TASK.transition(task, requested, field="status", subject=task["id"],
                        guard="reopen" if args.get("reopen") else None)
    except FleetError as error:
        if error.details.get("guarded"):
            command = ["todos.py", "update", task["id"], "--status", "pending", "--reopen"]
            error.remedies.append(remedy("reopen the task with --reopen", command))
        raise
    moment, mark = _moment(task, args, session)
    reopened = current in TASK.final and requested == "pending"
    _set_fields(task, requested, args)
    task["status_history"].append({"status": requested, "at": moment, "actor": session.by,
                                   **({"reopen": True} if reopened else {}), **mark})
    if current == "in_progress":
        claims.release(task)
    if requested == "in_progress":
        _start(task, session, moment)


def _moment(task: dict, args: dict, session: Session) -> tuple[str, dict]:
    if "at" not in args:
        return session.now(), {}
    stored = when.check_past(when.read_instant(args["at"]), session.clock(), task["status_history"][-1]["at"],
                             task["id"])
    return stored, {"historical": True, "recorded_at": session.now()}


def _set_fields(task: dict, status: str, args: dict) -> None:
    for owner, field in STATUS_FIELDS.items():
        if owner != status:
            task.pop(field, None)
    field = STATUS_FIELDS.get(status)
    if field and args.get(field):
        task[field] = args[field].strip()
    if field and field not in task:
        raise refuse("field_missing", f"the status {status} needs {FIELD_SWITCHES[field]}", subject=task["id"],
                     field=field, remedies=[remedy(f"give {FIELD_SWITCHES[field]} with the status")])


def _same_status(task: dict, args: dict, session: Session) -> None:
    status = task["status"]
    if "at" in args:
        raise refuse("field_invalid", f"--at needs a change, and the task is already {status}", subject=task["id"])
    field = STATUS_FIELDS.get(status)
    if field and field in args:
        if args[field].strip():
            task[field] = args[field].strip()
        else:
            task.pop(field, None)
    if status == "in_progress":
        _start(task, session, session.now())


def _start(task: dict, session: Session, moment: str) -> None:
    if not session.in_fleet:
        session.note("claim_skipped_no_fleet")
        return
    assignee = task.get("assignee")
    if assignee and assignee["type"] != "human":
        address = claims.address(assignee)
        member = session.lane == assignee["name"] and session.fleet == assignee["fleet"]
        if address != claims.address(session.by) and not (assignee["type"] == "lane" and member):
            raise refuse("not_assignee", f"task {task['id']!r} is assigned to {address}", subject=task["id"],
                         assignee=assignee["name"])
    claims.take(task, session.by, moment)
