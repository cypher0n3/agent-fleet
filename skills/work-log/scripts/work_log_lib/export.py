"""Entries as a Markdown section for people (R-WORKLOG-005)."""

from __future__ import annotations

import re

from agent_fleet_lib import yaml_subset

_SENTENCE = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9\"'`(])")


def markdown(items: list[tuple[str, dict]]) -> str:
    """Return a section with one heading per entry, given as its citation and content."""
    lines = ["## Work Log", ""]
    for citation, entry in items:
        lines += [f"### {citation} {entry['title']}", "", f"- Type: {entry['type']}", f"- Created: {entry['created']}"]
        if "historical" in entry:
            lines.append(f"- Historical: recorded {entry['recorded_at']}")
        for key in ("agent", "task"):
            if key in entry:
                lines.append(f"- {key.capitalize()}: {entry[key]}")
        if "repos" in entry:
            lines.append(f"- Repos: {', '.join(entry['repos'])}")
        if "refs" in entry:
            lines.append(f"- Refs: {', '.join(map(_ref, entry['refs']))}")
        lines.append("")
        if "body" in entry:
            lines += [*_sentences(entry["body"]), ""]
        for item in entry.get("appends", []):
            label = f", {item['type']}" if "type" in item else ""
            first, *rest = _sentences(item["text"])
            lines += [f"- {item['at']}, {item['by']}{label}: {first}", *(f"  {line}".rstrip() for line in rest)]
        if "appends" in entry:
            lines.append("")
    return "\n".join(lines).rstrip("\n") + "\n"


def _ref(ref: dict) -> str:
    tracker = f"@{ref['tracker']}" if "tracker" in ref else ""
    return ref["id"] if ref["kind"] == "other" else f"{ref['kind']}{tracker}:{ref['id']}"


def _sentences(text: str) -> list[str]:
    """Return text with one sentence to a line."""
    return [sentence for line in text.strip().split("\n") for sentence in _SENTENCE.split(line)]


def comment(notes: list[dict]) -> str:
    """Return the notes as a Markdown comment to end the document with, or nothing when there are none."""
    if not notes:
        return ""
    return f"\n<!--\n{yaml_subset.dumps({'notes': notes}).replace('-->', '--&gt;')}-->\n"
