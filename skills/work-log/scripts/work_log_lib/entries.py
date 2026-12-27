"""Entries of one day file: adding, appending, removing, and checking them (R-WORKLOG-001, R-WORKLOG-002)."""

from __future__ import annotations

import re
from collections.abc import Collection
from datetime import datetime

from agent_fleet_lib import time_forms
from agent_fleet_lib.errors import FleetError

FIELDS = ("id", "key", "kind", "title", "body", "agent", "task", "repos", "refs", "created", "historical",
          "recorded_at", "appends")
# Two entries with the same values in all of these are one request made twice.
_REQUEST = ("kind", "title", "body", "agent", "task", "repos", "refs", "historical")
_URL = re.compile(r"https?://\S+")
_REF = re.compile(r"(?P<kind>[A-Za-z][A-Za-z0-9_-]*)(?:@(?P<tracker>[a-z][a-z0-9_-]*))?:(?P<id>\S.*)")


def parse_ref(text: str, kinds: Collection[str]) -> dict[str, str]:
    """Read KIND:ID or KIND@TRACKER:ID; a web address or any other text is a reference of kind other."""
    value = text.strip()
    if _URL.fullmatch(value):
        return {"kind": "other", "id": value, "url": value}
    match = _REF.fullmatch(value)
    if match is None or match["kind"].lower() not in kinds:
        return {"kind": "other", "id": value}
    tracker = {"tracker": match["tracker"]} if match["tracker"] else {}
    return {"kind": match["kind"].lower(), **tracker, "id": match["id"]}


def add(body: dict, entry: dict, stamp: str) -> tuple[int, bool]:
    """Add an entry with the next number; return the number and whether it is new, not a repeat."""
    prior = _repeat(body["entries"], entry)
    if prior is not None:
        return prior["id"], False
    meta = body["meta"]
    number = meta["last_entry"] + 1
    values = {"id": number, **{key: value for key, value in entry.items() if value not in (None, "", [])}}
    body["entries"].append({key: values[key] for key in FIELDS if key in values})
    meta.update(last_entry=number, updated=stamp)
    return number, True


def _repeat(entries: list[dict], new: dict) -> dict | None:
    """Return the entry that already holds the key, or the keyless entry that says exactly the same."""
    if new.get("key"):
        return next((entry for entry in entries if entry.get("key") == new["key"]), None)
    return next((entry for entry in entries if "key" not in entry
                 and all((entry.get(key) or None) == (new.get(key) or None) for key in _REQUEST)), None)


def append(entry: dict, item: dict) -> None:
    """Add an item to an entry, whose times never go back."""
    appends = entry.get("appends")
    last = appends[-1]["at"] if appends else entry.get("recorded_at", entry["created"])
    if _instant(item["at"]) < _instant(last):
        raise FleetError("clock_moved_back", f"The clock reads {item['at']}, before the entry's last time {last}.",
                         str(entry["id"]))
    entry.setdefault("appends", []).append({key: value for key, value in item.items() if value})


def remove(body: dict, numbers: Collection[int], stamp: str) -> list[dict]:
    """Remove entries and return them; the counter stays, so no number is used again."""
    gone = [entry for entry in body["entries"] if entry["id"] in numbers]
    body["entries"] = [entry for entry in body["entries"] if entry["id"] not in numbers]
    body["meta"]["updated"] = stamp
    return gone


def changed_at(entry: dict) -> str:
    """Return when an entry was last added to, else when it happened."""
    appends = entry.get("appends")
    return appends[-1]["at"] if appends else entry["created"]


def problem(body: dict) -> str | None:
    """Return what is wrong in a day file that its schema cannot express."""
    numbers = [entry["id"] for entry in body["entries"]]
    if len(set(numbers)) != len(numbers):
        return "two entries have the same id"
    if max(numbers, default=0) > body["meta"]["last_entry"]:
        return "last_entry is lower than the highest entry id"
    for entry in body["entries"]:
        if ("historical" in entry) != ("recorded_at" in entry):
            return f"entry {entry['id']} has only one of historical and recorded_at"
        times = [_instant(item["at"]) for item in entry.get("appends", [])]
        if times != sorted(times):
            return f"the appends of entry {entry['id']} are out of order"
    return None


def _instant(text: str) -> datetime:
    return time_forms.parse(text)
