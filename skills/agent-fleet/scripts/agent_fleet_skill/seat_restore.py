"""Seat name restore: give a seat back the herdr agent name it lost, when exactly one seat can be it.

Satisfies R-FLEET-213 and docs/specs/agent-fleet.md#seat-name-restore. The daemon keeps an anchor of each name it is
asked to keep (`seat_anchor.<name>` of the monitor state file): the seat's pane, terminal, kind, working folder, and
the herdr server instance it was read under. A name that no seat carries is looked for among the seats that have no
name, first by the whole anchor when the server instance is the same, else, as after a herdr restart, by kind and
working folder with the pane id as the tie-break. Exactly one seat is renamed; every other outcome is reported once
per episode and nothing is guessed.

This module is pure: it is given the herdr listing and two small herdr actions, and it changes the anchors in place.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Collection, Mapping
from dataclasses import dataclass, field

KEYS = ("pane_id", "terminal_id", "tui", "cwd")
UNKNOWN = "unknown"
RESTORED, UNRESTORED = "seat_name_restored", "seat_name_unrestored"


@dataclass
class Restoration:
    """What one pass found: notices for the wake, warnings for the wake and its log entry, and `note` event texts."""

    notices: list[dict] = field(default_factory=list)
    warnings: list[dict] = field(default_factory=list)
    notes: list[tuple[str, str]] = field(default_factory=list)

    def extend(self, other: Restoration) -> None:
        """Add what another pass found."""
        self.notices += other.notices
        self.warnings += other.warnings
        self.notes += other.notes


@dataclass(frozen=True)
class Herdr:
    """The two herdr actions a restore takes: rename a pane's agent (None when done, else the error text), and tell
    whether a pane is at its shell prompt (None when it cannot be read)."""

    rename: Callable[[str, str], str | None]
    at_shell: Callable[[str], bool | None]


@dataclass(frozen=True)
class Plan:
    """The seats that may be a lost name, and the step that found them: `anchor`, `kind_cwd` or `kind_cwd_pane`."""

    seats: list[dict]
    step: str


def _is(row: Mapping, name: str) -> bool:
    return str(row.get("name") or "").casefold() == name.casefold()


def _fields(row: Mapping) -> dict:
    return {"pane_id": row.get("pane_id"), "terminal_id": row.get("terminal_id"), "tui": row.get("agent"),
            "cwd": row.get("cwd")}


def anchor_of(row: Mapping, instance: str | None) -> dict:
    """Return the anchor of a seat: its instance, the four identifying fields it has, and its session."""
    anchor = {"server_instance": instance or UNKNOWN,
              **{key: value for key, value in _fields(row).items() if isinstance(value, str)}}
    session = row.get("agent_session")
    value = session.get("value") if isinstance(session, Mapping) else None
    if isinstance(value, str):
        anchor["session"] = value
    return anchor


def _same_instance(anchor: Mapping, instance: str | None) -> bool:
    return instance is not None and anchor["server_instance"] == instance


def _plan(anchor: Mapping, unnamed: list[dict], instance: str | None) -> Plan:
    if _same_instance(anchor, instance):
        return Plan([row for row in unnamed if _fields(row) == {key: anchor.get(key) for key in KEYS}], "anchor")
    kind = [row for row in unnamed if (row.get("agent"), row.get("cwd")) == (anchor.get("tui"), anchor.get("cwd"))]
    tied = [row for row in kind if row.get("pane_id") == anchor.get("pane_id")] if len(kind) > 1 else []
    return Plan(tied, "kind_cwd_pane") if len(tied) == 1 else Plan(kind, "kind_cwd")


def _exited(anchor: Mapping, instance: str | None, herdr: Herdr) -> bool:
    """Return whether the anchor's seat has exited: same server, and its pane is back at the shell prompt."""
    pane = anchor.get("pane_id")
    return _same_instance(anchor, instance) and pane is not None and herdr.at_shell(pane) is True


def _fail(found: Restoration, anchors: dict, name: str, cause: str) -> None:
    if "unrestored" in anchors[name]:
        return
    anchors[name]["unrestored"] = cause
    found.warnings.append({"code": UNRESTORED, "subject": name, "message": cause})
    found.notes.append((name, f"{UNRESTORED}: {name}: {cause}"))


def _settle(name: str, plan: Plan, claims: Counter, anchors: dict, instance: str | None, herdr: Herdr,
            found: Restoration) -> None:
    if not plan.seats:
        return _fail(found, anchors, name, "no unnamed seat matches")
    if len(plan.seats) > 1:
        return _fail(found, anchors, name, "more than one unnamed seat matches")
    seat = plan.seats[0]
    if claims[seat["pane_id"]] > 1:
        return _fail(found, anchors, name, f"pane {seat['pane_id']} is claimed by more than one name")
    error = herdr.rename(seat["pane_id"], name)
    if error is not None:
        return _fail(found, anchors, name, f"rename failed: {error}")
    seat["name"] = name
    anchors[name] = anchor_of(seat, instance)
    found.notices.append({"code": RESTORED, "subject": name, "message": f"pane={seat['pane_id']} step={plan.step}"})
    return None


def restore(names: Collection[str], anchors: dict, rows: list[dict], instance: str | None,
            herdr: Herdr) -> Restoration:
    """Anchor every named seat, drop the anchor of an exited one, and rename the one seat of each lost name.

    `anchors` is the `seat_anchor` map and is changed in place; `rows` are the `agent list` rows, and a renamed row
    takes its name for the rest of the pass.
    """
    found, lost = Restoration(), []
    for name in dict.fromkeys(names):
        seen = [row for row in rows if _is(row, name)]
        if len(seen) == 1:
            anchors[name] = anchor_of(seen[0], instance)
        elif not seen and name in anchors:
            if _exited(anchors[name], instance, herdr):
                del anchors[name]
            else:
                lost.append(name)
    unnamed = [row for row in rows if not row.get("name")]
    plans = {name: _plan(anchors[name], unnamed, instance) for name in lost}
    claims = Counter(seat["pane_id"] for plan in plans.values() for seat in plan.seats)
    for name, plan in plans.items():
        _settle(name, plan, claims, anchors, instance, herdr, found)
    return found
