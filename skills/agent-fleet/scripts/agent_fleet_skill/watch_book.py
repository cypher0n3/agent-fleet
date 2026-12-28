"""The delivery book of one pool: its alerts of today and yesterday, each with its recipients and their outcomes.

Satisfies docs/specs/fleet-budget.md#delivery-book (an outcome of `delivered` or `missing` is settled and never sent
again, a `blocked` or other outcome is sent again on the next tick until it is delivered or the local day ends, a
change of outcome is one `delivery` event, and the state keeps today and yesterday only), #stops-and-breaches (a
second alert of a day is armed only when its line differs by `restop_points` or more, so a reset time that shifts by
seconds sends nothing twice), P-09 (a window is the record of `budget_windows.record`), P-11, and R-STATE-015 (an
alert's `state` is a state of the `ALERT` machine and its `steps_done` are `logged` and `inbox`).

The book is the `book` map of a pool's entry of `budget-watch.yaml`, keyed by the alert's key.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import date, timedelta

SETTLED = ("delivered", "missing")


def address(name: str, fleet: str) -> str:
    """Return the address of a seat in the fleet: its name, lower case, and the fleet."""
    return f"{name.lower()}@{fleet}"


def name_of(recipient: str) -> str:
    """Return the herdr name part of an address."""
    return recipient.partition("@")[0]


def key_of(kind: str, scope: str, line: float | None) -> str:
    """Return the key of an alert: its type, its scope (a day or a window), and its line."""
    return f"{kind}:{scope}:{'-' if line is None else format(line, 'g')}"


def find(book: dict, kind: str, scope: str, line: float | None, restop: float) -> str | None:
    """Return the key of the entry that already covers this alert, or None when it is a new one.

    An entry covers it when its type and scope are the same and its line is the same, or differs by less than
    `restop` points.
    """
    for key, entry in book.items():
        if (entry["type"], entry["scope"]) != (kind, scope):
            continue
        if line is None or entry.get("line") is None or abs(entry["line"] - line) < restop:
            return key
    return None


def new_entry(fields: dict, day: str, recipients: tuple[str, ...], workers: tuple[str, ...], fleet: str) -> dict:
    """Return a pending entry of the day: the given `fields` (those that are not None), its recipients, and workers."""
    entry = {"day": day, **{name: value for name, value in fields.items() if value is not None},
             "recipients": [{"recipient": address(name, fleet)} for name in recipients], "outcomes": [],
             "state": "pending", "steps_done": []}
    if workers:
        entry["workers"] = [{"recipient": address(name, fleet)} for name in workers]
    return entry


def outcome_of(entry: dict, recipient: str) -> str | None:
    """Return the recipient's recorded outcome, or None when none was recorded."""
    return next((item["outcome"] for item in entry["outcomes"] if item["recipient"] == recipient), None)


def waiting(entry: dict) -> list[str]:
    """Return the addresses of the recipients with no settled outcome, in order."""
    return [item["recipient"] for item in entry["recipients"] if outcome_of(entry, item["recipient"]) not in SETTLED]


def text_for(entry: dict, recipient: str) -> str:
    """Return the text a recipient gets: the worker text for a worker, else the alert's."""
    workers = {item["recipient"] for item in entry.get("workers", [])}
    return entry["worker_text"] if recipient in workers and "worker_text" in entry else entry["text"]


def record(entry: dict, recipient: str, outcome: str, exit_code: int | None = None) -> bool:
    """Record an outcome for the recipient; return whether it differs from the one recorded before."""
    before = outcome_of(entry, recipient)
    entry["outcomes"] = [item for item in entry["outcomes"] if item["recipient"] != recipient]
    entry["outcomes"].append({"recipient": recipient, "outcome": outcome, "exit_code": exit_code})
    return before != outcome


def settle_state(entry: dict, today: str) -> str:
    """Return the entry's state: `delivered` when all are settled, `abandoned` after its day, else partial or not."""
    left, total = len(waiting(entry)), len(entry["recipients"])
    if not left:
        return "delivered"
    if entry["day"] != today:
        return "abandoned"
    return "partly_delivered" if left < total else "pending"


def deliver(entry: dict, send: Callable[[str, str], str], today: str,
            changed: Callable[[str, str], None]) -> None:
    """Send the entry's text to each recipient still waiting; `changed(recipient, outcome)` is told of each change."""
    if entry["day"] == today:
        for recipient in waiting(entry):
            outcome = send(name_of(recipient), text_for(entry, recipient))
            if record(entry, recipient, outcome):
                changed(recipient, outcome)
    entry["state"] = settle_state(entry, today)


def prune(book: dict, today: date) -> dict:
    """Return the book with the entries of today and yesterday only."""
    keep = {today.isoformat(), (today - timedelta(days=1)).isoformat()}
    return {key: entry for key, entry in book.items() if entry["day"] in keep}
