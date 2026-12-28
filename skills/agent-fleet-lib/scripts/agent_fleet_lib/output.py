"""Shaping what a tool prints so an agent reads all of it (docs/specs/cli-tolerance.md#agent-friendly-output).

Satisfies R-OUT-004 (a list holds only items; what was cut is its own field), R-OUT-005 (the summary is a field),
R-OUT-009 (the remedy of rerunning with `--all`), and R-FLEET-178 and R-FLEET-179 (short by default, all on request).
"""

from __future__ import annotations

from collections.abc import Callable

MAX_ITEMS = 20


def cap(items: list, show_all: bool, pointer: str = "") -> dict:
    """Return `items`, and when more than `MAX_ITEMS` are cut: `left_out`, `source` for a pointer, and `remedies`."""
    if show_all or len(items) <= MAX_ITEMS:
        return {"items": list(items)}
    result: dict = {"items": items[:MAX_ITEMS], "left_out": len(items) - MAX_ITEMS}
    if pointer:
        result["source"] = pointer
    result["remedies"] = [{"label": "list every item", "command": ["--all"]}]
    return result


def triage(items: list, is_problem: Callable[[object], bool], status: Callable[[object], str],
           show_all: bool) -> tuple[list, dict[str, int]]:
    """Return the items to show and the count of the fine items by status.

    Every problem is shown, in the order given; the fine items follow only when `show_all` is set. The counts keep
    the order in which each status first appears and are returned either way.
    """
    problems = [found for found in items if is_problem(found)]
    fine = [found for found in items if not is_problem(found)]
    counts: dict[str, int] = {}
    for found in fine:
        counts[status(found)] = counts.get(status(found), 0) + 1
    return problems + (fine if show_all else []), counts


def summary(text: str, counts: dict, hidden: int = 0) -> dict:
    """Return the `summary` record: `text` and `counts` apart, and `hidden` when fine items were not listed."""
    record: dict = {"text": text, "counts": counts}
    if hidden:
        record["hidden"] = hidden
    return record
