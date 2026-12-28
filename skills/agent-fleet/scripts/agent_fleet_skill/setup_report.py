"""The items, steps, and error block of the fleet setup check report.

Satisfies R-SETUP-001 and R-SETUP-003 (every finding is an item; one that needs the user carries a step with a why,
a question, lettered options, and the recommended one marked), R-SETUP-004 (the error block ends in the summary line
of docs/specs/meta-repos.md#reporting-every-error, one error for each `missing` or `wrong` item).
"""

from __future__ import annotations

import string
from collections.abc import Iterable

AREAS = ("herdr", "agent-clis", "names", "config", "work-root", "agent-homes", "inboxes", "task-board",
         "decision-log", "work-log", "daemon", "skills-sync", "meta", "envoy")
PROBLEMS = ("missing", "wrong")
STATUSES = ("present", "missing", "wrong", "info")


def item(area: str, item_id: str, status: str, detail: str, ask: dict | None = None, **extra: object) -> dict:
    """Return one report item; `ask`, its step, is attached only to a `missing` or `wrong` item."""
    if area not in AREAS or status not in STATUSES:
        raise ValueError(f"{area!r} or {status!r} is not in the closed list")
    found = {"area": area, "id": item_id, "status": status, "detail": detail, **extra}
    if ask is not None and status in PROBLEMS:
        found["step"] = ask
    return found


def letter(index: int) -> str:
    """Return the option letter: `A` to `Z`, then `AA`, `AB`, and so on."""
    letters = string.ascii_uppercase
    return letters[index] if index < len(letters) else letter(index // len(letters) - 1) + letters[index % len(letters)]


def step(why: str, question: str, options: Iterable[str], recommended: int | None = 0, **extra: object) -> dict:
    """Return a step; the option at index `recommended` gets ` (recommended)`, and none is marked for None."""
    texts = [f"{text} (recommended)" if index == recommended else text for index, text in enumerate(options)]
    return {"why": why, "question": question, "options": {letter(index): text for index, text in enumerate(texts)},
            **extra}


def ordered(items: list[dict]) -> list[dict]:
    """Return the items by area in the fixed order; the order inside an area is the order they were made in."""
    return sorted(items, key=lambda found: AREAS.index(found["area"]))


def split(items: list[dict], show_all: bool) -> tuple[list[dict], dict]:
    """Return the items to list, the problems first, and the count of the fine items by status."""
    problems = [found for found in items if found["status"] in PROBLEMS]
    fine = [found for found in items if found["status"] not in PROBLEMS]
    counts: dict[str, int] = {}
    for found in fine:
        counts[found["status"]] = counts.get(found["status"], 0) + 1
    return problems + (fine if show_all else []), counts


def error_block(items: list[dict]) -> str:
    """Return one `error:` line for each problem and the summary line, which is last."""
    lines: list[str] = []
    areas: set[str] = set()
    for found in items:
        if found["status"] in PROBLEMS:
            areas.add(found["area"])
            first, *more = f"{found['id']}: {found['detail']}".splitlines() or [""]
            lines += [f"error: [{found['area']}] {first}", *(f"  {line}" for line in more)]
    errors = sum(found["status"] in PROBLEMS for found in items)
    lines.append(f"Summary: {errors} errors in {len(areas)} checks; {len(lines)} error lines above")
    return "\n".join(lines) + "\n"
