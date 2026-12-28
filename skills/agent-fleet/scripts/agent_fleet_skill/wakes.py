"""Wake ids, wake files, and the records of uncertain wakes.

Satisfies R-FLEET-065 (a wake id is allocated before the delivery form is chosen, in the inbox id form of OQ-17e; an
inline wake carries `Wake id: <id>`; a long wake uses the id as its file stem and in its pointer), R-STATE-030 and
R-STATE-031 (an ambiguous send has one record under its wake id, a retry matches its reason set, a different set
supersedes it, and a protected wake file is derived from the record), R-STATE-026 and R-FMT-031 (one `ack` records
receipt at once and takes the outcome with it or later, a different later outcome replaces the stored one and
appends a new event, the same outcome is a no-op with a note), and R-FMT-013 (a wake file has no `state` and is never
rewritten).

The maps and records here are plain data, so the monitor state file's owner (the event log and state module of the
monitor) loads, passes in, and saves them under its own lock; this module appends no event and writes no state file.
"""

from __future__ import annotations

from collections.abc import Container
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

from agent_fleet_lib import time_forms
from agent_fleet_lib.errors import FleetError, UsageError
from agent_fleet_lib.machine_tables import WAKE_RECORD
from agent_fleet_lib.records import note
from agent_fleet_lib.single_line import one_line

from . import inbox

REASON_CODES = ("stall_likely", "blocked", "work_pending", "routine_duties", "delay_bound")
OUTCOMES = ("read", "acting", "deferred", "declined")
INLINE_LIMIT = 2000
PROTECTED = ("ambiguous", "superseded")


@dataclass(frozen=True)
class Composed:
    """A wake ready to send: its id, delivery form, optional file, the text to send, and its reasons."""

    id: str
    form: str
    file: Path | None
    text: str
    reasons: list[dict]


def reasons_of(pairs: list[tuple[str, str]]) -> list[dict]:
    """Return reason records from `(code, subject)` pairs; a code outside the closed list is refused."""
    found = []
    for code, subject in pairs:
        if code not in REASON_CODES:
            raise FleetError("usage", f"{code!r} is not a wake reason", subject=code, candidates=list(REASON_CODES))
        found.append({"code": code, "subject": subject})
    return found


def same_reasons(first: list[dict], second: list[dict]) -> bool:
    """Return whether two reason lists hold the same `code` and `subject` pairs, in any order."""
    return {(item["code"], item["subject"]) for item in first} == {(item["code"], item["subject"]) for item in second}


def token(reason: dict) -> str:
    """Return the wake text token of a reason: the code, then `:` and the subject when it has one."""
    return f"{reason['code']}:{reason['subject']}" if reason["subject"] else reason["code"]


@dataclass(frozen=True)
class Draft:
    """What a wake says: its reasons, its text, and how long an unread wake file lives."""

    reasons: list[dict]
    text: str
    ttl_seconds: int
    header: str = ""


def compose(paths: inbox.Paths, moment: datetime, sender: str, recipient: str, draft: Draft,
            taken: Container[str] = (), wake_id: str | None = None) -> Composed:
    """Allocate the wake id and render the wake; a body over 2000 characters becomes a file in the inbox.

    A retry passes the `wake_id` of the wake it repeats: the id is kept, and a file already written under it is
    pointed to again and never rewritten (R-FMT-013).

    The first line is `WAKE: <reasons>` and the second `Wake id: <id>`. A long wake is written as `<id>.md` with the
    kind `wake`, an `expires` time, and the reasons, and the text to send is the pointer
    `WAKE <path>: <reasons>; wake=<id>`.
    """
    reasons = draft.reasons
    tokens = ", ".join(token(item) for item in reasons)
    wake_id = wake_id or inbox.allocate(paths, moment, sender, reasons[0]["code"] if reasons else None, taken)
    body = f"{one_line(draft.header)}\n" if draft.header else ""
    body += f"WAKE: {tokens}\nWake id: {wake_id}\n{draft.text}"
    if len(body) <= INLINE_LIMIT:
        return Composed(wake_id, "inline", None, body, reasons)
    front = {"message_kind": "wake", "from": f"{sender}@{recipient.partition('@')[2]}", "to": recipient,
             "sent": time_forms.format_instant(moment), "subject": f"WAKE: {tokens}",
             "expires": time_forms.format_instant(moment + timedelta(seconds=draft.ttl_seconds)), "reasons": reasons}
    path = paths.inbox / f"{wake_id}.md"
    if not path.exists():
        path = inbox.write_with_id(paths, wake_id, front, body)
    return Composed(wake_id, "file", path, f"WAKE {path}: {tokens}; wake={wake_id}", reasons)


def open_wake(wakes: dict, composed: Composed, actor: str, role: str, moment: datetime) -> dict:
    """Add the record of an ambiguous send under its wake id and return it; a known id is a conflict."""
    if composed.id in wakes:
        raise FleetError("config_conflict", f"wake {composed.id} already has a record", subject=composed.id)
    WAKE_RECORD.enter("send_ambiguous", composed.id)
    record = {"actor": actor, "role": role, "reasons": composed.reasons, "form": composed.form,
              "file": str(composed.file) if composed.file else None,
              "first_attempt_at": time_forms.format_instant(moment), "state": "ambiguous"}
    wakes[composed.id] = record
    return record


def retried(wakes: dict, wake_id: str, reasons: list[dict]) -> str:
    """Settle the record of `wake_id` after a retry delivered; return `acknowledged` or `superseded`.

    A retry that matches the saved reason set ends the record; any other reason set supersedes it.
    """
    record = _record(wakes, wake_id)
    target = "acknowledged" if same_reasons(record["reasons"], reasons) else "superseded"
    WAKE_RECORD.transition(record, target, subject=wake_id)
    return target


def abandon(wakes: dict, wake_id: str) -> None:
    """Abandon a protected record, because its actor left the policy or its retention period ended."""
    WAKE_RECORD.transition(_record(wakes, wake_id), "abandoned", subject=wake_id)


def protected(wakes: dict, file: str | Path) -> bool:
    """Return whether a wake file is protected from cleanup: a record in `ambiguous` or `superseded` names it."""
    return any(record["state"] in PROTECTED and record.get("file") == str(file) for record in wakes.values())


def _record(wakes: dict, wake_id: str) -> dict:
    if wake_id not in wakes:
        raise FleetError("wake_not_found", f"no wake record has the id {wake_id!r}", subject=wake_id)
    return wakes[wake_id]


@dataclass(frozen=True)
class Acknowledged:
    """The result of `ack`: the audit event to append, if any, and the notes."""

    event: dict | None
    notes: list[dict]
    state: str | None


def acknowledge(wakes: dict, wake_id: str, outcome: str | None, actor: str, moment: datetime) -> Acknowledged:
    """Record the acknowledgement of a wake: the receipt at once, the outcome with it or later.

    A wake with no record, because it was delivered cleanly, still gets its `ack` event. A pending record becomes
    `acknowledged`. A different outcome than the stored one appends a new `ack` event and the latest wins; the same
    outcome again appends nothing and says so in a note.
    """
    if outcome is not None and outcome not in OUTCOMES:
        raise UsageError(f"{outcome!r} is not an ack outcome; use one of {', '.join(OUTCOMES)}", "outcome")
    record = wakes.get(wake_id)
    if record is not None and outcome is not None and record.get("outcome") == outcome:
        return Acknowledged(None, [note("ignored", "outcome", old=outcome, new=outcome)], record["state"])
    if record is not None:
        if record["state"] in PROTECTED:
            WAKE_RECORD.transition(record, "acknowledged", subject=wake_id)
        if outcome is not None:
            record["outcome"] = outcome
    data = {"wake_id": wake_id} if outcome is None else {"wake_id": wake_id, "outcome": outcome}
    event = {"at": time_forms.format_instant(moment), "event": "ack", "subject": wake_id, "actor": actor, "data": data}
    return Acknowledged(event, [], record["state"] if record is not None else None)
