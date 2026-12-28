"""Matching items, ranking the hits, and shaping the output of `fleet_search.py`.

Satisfies R-FLEET-247 (a hit holds its fleet, source, file, id, matched lines with context, and whole card, and
ranks by best tier, then score, then date, then a fixed order), R-FLEET-248 (`--limit` has no default and a cut
states how many hits were left out), R-FLEET-249 (`-l` and `-c` cover every hit), and the "Ranking and Output"
section of docs/specs/fleet-search.md.
"""

from __future__ import annotations

from dataclasses import dataclass

from agent_fleet_lib.errors import remedy
from agent_fleet_lib.text_matcher import Matcher

from .search_items import Item

OPEN_BONUS = 2
UNMATCHED_TIER = 99


@dataclass(frozen=True)
class Hit:
    """One chosen item with what matched in it; an item chosen by `-v` has no tier, matches, or lines."""

    fleet: str
    item: Item
    tier: int | None
    matches: int
    matched_in: tuple[str, ...]
    lines: tuple[str, ...]

    @property
    def score(self) -> int:
        """The match count, plus 2 when the item is open."""
        return self.matches + (OPEN_BONUS if self.item.state.open else 0)

    def rank(self) -> tuple:
        """Return the sort key: best tier, higher score, newest first with undated last, then a fixed order."""
        moment = self.item.state.moment
        return (UNMATCHED_TIER if self.tier is None else self.tier, -self.score, moment is None,
                0 if moment is None else -moment.timestamp(), self.fleet, self.item.source, str(self.item.file),
                self.item.id)

    def document(self) -> dict:
        """Return the hit as printed."""
        item = self.item
        return {"fleet": self.fleet, "source": item.source, "file": str(item.file), "id": item.id, **item.extra,
                "matches": self.matches, "matched_in": list(self.matched_in), "matched_lines": list(self.lines),
                "card": item.card}

    def label(self, with_fleet: bool) -> str:
        """Return `source:id`, led by `FLEET/` when more than one fleet was searched."""
        return f"{self.fleet}/{self.item.source}:{self.item.id}" if with_fleet else f"{self.item.source}:{self.item.id}"


def choose(matcher: Matcher, fleet: str, item: Item, context: int) -> Hit | None:
    """Return the hit of an item, or None when the matcher does not choose it."""
    found = [(part, matcher.find(part.text)) for part in item.parts]
    matching = [(part, hits) for part, hits in found if hits]
    if matcher.options.invert:
        return None if matching else Hit(fleet, item, None, 0, (), ())
    if not matching:
        return None
    lines = tuple(f"{part.field}:{line.number}{':' if line.matched else '-'} {line.text}"
                  for part, _ in matching for line in matcher.lines(part.text, context))
    return Hit(fleet, item, min(part.tier for part, _ in matching), sum(len(hits) for _, hits in matching),
               tuple(part.field for part, _ in matching), lines)


def ranked(hits: list[Hit]) -> list[Hit]:
    """Return the hits best first."""
    return sorted(hits, key=Hit.rank)


def summary(total: int, shown: int) -> dict:
    """Return the `summary` record: the hit count, and the number a `--limit` left out."""
    left = total - shown
    counts = {"hits": total, **({"listed": shown, "omitted": left} if left else {})}
    text = "no hits" if not total else f"{total} hits" if not left else \
        f"{shown} of {total} hits listed, {left} left out by --limit"
    return {"text": text, "counts": counts}


def body(hits: list[Hit], sources: list[str], mode: str, limit: int | None, fleets: int) -> dict:
    """Return the `hits` or `counts` part of the document, and `omitted` with its remedy when `--limit` cut hits."""
    if mode == "count":
        return {"counts": {source: sum(hit.item.source == source for hit in hits) for source in sources}}
    if mode == "list":
        return {"hits": [hit.label(fleets > 1) for hit in hits]}
    shown = hits if limit is None else hits[:limit]
    result: dict = {"hits": [hit.document() for hit in shown]}
    if len(shown) < len(hits):
        result["omitted"] = len(hits) - len(shown)
        result["remedies"] = [remedy("rerun the search without --limit to see every hit")]
    return result
