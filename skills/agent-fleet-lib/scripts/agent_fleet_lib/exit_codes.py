"""The shared exit-code table, loaded and checked.

Satisfies R-STATE-036 (0, 1, 2 universal; one block per tool), R-OUT-015 (published as data), R-STATE-017
(one meaning per code).
"""

from __future__ import annotations

from .assets import load_asset

UNIVERSAL = {0: "ok", 1: "error", 2: "usage"}


def validate(table: dict) -> dict[str, int]:
    """Check a table and return every code by name; raise ValueError naming the first defect.

    The codes 0, 1, 2 are `ok`, `error`, `usage`; every other code lies inside the block of its tool; blocks
    start above 2 and do not overlap; each name and number appears once.
    """
    blocks = table["blocks"]
    spans = sorted((block["first"], block["last"], tool) for tool, block in blocks.items())
    for first, last, tool in spans:
        if first <= 2 or last < first:
            raise ValueError(f"{tool}: the block {first}-{last} is not a range above 2")
    for (_, last, tool), (first, _, other) in zip(spans, spans[1:]):
        if first <= last:
            raise ValueError(f"the block of {other} overlaps the block of {tool}")
    found: dict[str, int] = {}
    for entry in table["codes"]:
        name, code, tool = entry["name"], entry["code"], entry["tool"]
        if name in found or code in found.values():
            raise ValueError(f"{name} = {code} repeats a name or a number")
        if code in UNIVERSAL:
            if tool != "all" or UNIVERSAL[code] != name:
                raise ValueError(f"code {code} must be {UNIVERSAL[code]}, shared by every tool")
        elif tool not in blocks or not blocks[tool]["first"] <= code <= blocks[tool]["last"]:
            raise ValueError(f"{name} = {code} is outside the block of {tool}")
        found[name] = code
    if sorted(found[name] for name in UNIVERSAL.values() if name in found) != [0, 1, 2]:
        raise ValueError("the table must define ok, error, and usage")
    return found


TABLE = load_asset("exit-codes.yaml")
CODES = validate(TABLE)
