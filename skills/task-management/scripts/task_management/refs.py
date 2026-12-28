"""Typed refs of a task: parse, resolve, inherit, and match.

Satisfies R-TODOS-088 (a ref is `type`, `id`, optional `tracker` and `url`, and nothing else), R-TODOS-092 (the
short forms `KIND:ID` and `KIND@TRACKER:ID`, and a mapping), R-TODOS-093 and R-TODOS-094 (edit refs, refuse
removing one the task does not hold and name the ancestor that does), R-TODOS-103 and R-TODOS-104 (a subtask
carries its ancestors' refs, and nothing inherited is stored), R-TODOS-105 and R-TODOS-106 (ref filters).
"""

from __future__ import annotations

import json
from dataclasses import dataclass

from .problems import refuse
from .session import Session
from .settings import Settings

REF_KEYS = ("type", "tracker", "id", "url")


def short(ref: dict) -> str:
    """Return the short form of a ref, `KIND[@TRACKER]:ID`."""
    tracker = f"@{ref['tracker']}" if "tracker" in ref else ""
    return f"{ref['type']}{tracker}:{ref['id']}"


def parse(text: str | dict, session: Session) -> dict:
    """Read a ref from a short form, from JSON text that starts `{`, or from a mapping; refuse any other shape."""
    if isinstance(text, str) and text.lstrip().startswith("{"):
        try:
            text = json.loads(text)
        except ValueError as error:
            raise refuse("ref_invalid", f"{text!r} is not a mapping of type, id, tracker, url", subject=text) from error
    if isinstance(text, dict):
        if "kind" in text and "type" not in text:
            text = {("type" if key == "kind" else key): value for key, value in text.items()}
            session.note("repaired", switch="ref", old="kind", new="type")
        extra = set(text) - set(REF_KEYS)
        if extra or not {"type", "id"} <= set(text) or not all(isinstance(text[key], str) and text[key]
                                                               for key in text):
            raise refuse("ref_invalid", "a ref mapping holds type and id, and optionally tracker and url: "
                         f"{text!r}", subject=str(text), candidates=list(REF_KEYS))
        return {key: text[key] for key in REF_KEYS if key in text}
    head, separator, ref_id = text.partition(":")
    kind, _, tracker = head.partition("@")
    if not separator or not kind or not ref_id:
        raise refuse("ref_invalid", f"{text!r} is not a ref; write it as KIND:ID or KIND@TRACKER:ID", subject=text)
    return {"type": kind, **({"tracker": tracker} if tracker else {}), "id": ref_id}


def resolve(ref: dict, settings: Settings, session: Session, infer: bool = True) -> dict:
    """Return the ref with its kind and tracker read as known ones, and an inferred tracker added (R-TODOS-097)."""
    result = {**ref, "type": settings.resolve_kind(ref["type"], session)}
    if "tracker" in ref:
        result["tracker"] = settings.resolve_tracker(ref["tracker"], session)
    elif infer:
        found = settings.infer_tracker(result["type"], ref["id"])
        if found:
            result["tracker"] = found
            session.note("defaulted", switch="ref", old=None, new=found)
    return {key: result[key] for key in REF_KEYS if key in result}


def effective(task: dict, ancestors: tuple) -> list[tuple[dict, str | None]]:
    """Return the task's own refs, then each ancestor's from the nearest up, each with the holder's id or None."""
    found: list[tuple[dict, str | None]] = []
    for ref in task.get("refs", []):
        found.append((ref, None))
    for ancestor in reversed(ancestors):
        for ref in ancestor.get("refs", []):
            if all(ref != seen for seen, _ in found):
                found.append((ref, ancestor["id"]))
    return found


@dataclass(frozen=True)
class Spec:
    """A ref query: a kind, optionally a tracker, and optionally an exact id or an id prefix."""

    kind: str
    tracker: str | None = None
    ref_id: str | None = None
    prefix: bool = False

    def matches(self, ref: dict) -> bool:
        """Return whether the ref satisfies the query (R-TODOS-105)."""
        if ref["type"] != self.kind or (self.tracker and ref.get("tracker") != self.tracker):
            return False
        if self.ref_id is None:
            return True
        return ref["id"].startswith(self.ref_id) if self.prefix else ref["id"] == self.ref_id


def parse_spec(text: str, settings: Settings, session: Session) -> Spec:
    """Read `KIND`, `KIND:ID`, or `KIND:PREFIX*`, each with an optional `@TRACKER` after the kind."""
    head, separator, ref_id = text.partition(":")
    kind, _, tracker = head.partition("@")
    resolved = settings.resolve_kind(kind, session)
    found = settings.resolve_tracker(tracker, session) if tracker else None
    if not separator:
        return Spec(resolved, found)
    prefix = ref_id.endswith("*")
    return Spec(resolved, found, ref_id[:-1] if prefix else ref_id, prefix)


def spec_text(spec: Spec) -> str:
    """Return a query in the form it is written."""
    tracker = f"@{spec.tracker}" if spec.tracker else ""
    tail = "" if spec.ref_id is None else f":{spec.ref_id}{'*' if spec.prefix else ''}"
    return f"{spec.kind}{tracker}{tail}"


def task_matches(task: dict, ancestors: tuple, specs: list[Spec], any_match: bool) -> bool:
    """Return whether the task's effective refs satisfy every spec, or at least one with `any_match`."""
    own = [ref for ref, _ in effective(task, ancestors)]
    hits = [any(spec.matches(ref) for ref in own) for spec in specs]
    return any(hits) if any_match else all(hits)


def remove(task: dict, ancestors: tuple, ref: dict) -> list[dict]:
    """Return the own refs left after removing those that match `ref`; refuse when none matches (R-TODOS-094)."""
    own = task.get("refs", [])
    keep = [item for item in own if not (item["type"] == ref["type"] and item["id"] == ref["id"]
                                         and ref.get("tracker", item.get("tracker")) == item.get("tracker"))]
    if len(keep) == len(own):
        holders = [holder for item, holder in effective(task, ancestors)
                   if holder and item["type"] == ref["type"] and item["id"] == ref["id"]]
        where = f"; it is inherited from {holders[0]!r}, so remove it there" if holders else ""
        raise refuse("ref_invalid", f"task {task['id']!r} holds no ref {short(ref)}{where}", subject=task["id"],
                     holder=holders[0] if holders else None)
    return keep
