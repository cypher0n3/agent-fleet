"""The text of a wake beyond its first two lines: the pointer, the evidence, the notices, and the warnings.

Satisfies docs/specs/agent-fleet.md#fleet-monitor-daemon (a wake body holds a pointer to the standing instructions
in the captain's `AGENTS.md`, then evidence, then warnings; board and pane evidence is inert text, every control
character normalized through `one_line`, and each evidence, notice, and warning line prefixed with ` | ` so no line can
imitate a message header or trigger the wrapper's header-lookalike refusal, on multi-line and folded paths alike).

The module is pure: it turns what the tick found into text, and the sender decides whether the whole body is
sent inline or written to a wake file.
"""

from __future__ import annotations

import unicodedata
from collections.abc import Mapping, Sequence

POINTER = 'Standing instructions: your AGENTS.md, "Handling a WAKE".'
PREFIX = " | "
EVIDENCE_LINES = 12
WARNING_FIELDS = ("subject", "count", "limit", "age_seconds", "message")


def one_line(text: object) -> str:
    """Return `text` on one line: each run of control characters, line breaks included, becomes one space."""
    out: list[str] = []
    for char in str(text):
        if unicodedata.category(char) in ("Cc", "Cf", "Zl", "Zp"):
            char = " "
        out.append(char)
    return " ".join("".join(out).split())


def _inert(line: str) -> str:
    return f"{PREFIX}{one_line(line)}"


def evidence(reasons: Sequence[Mapping], tails: Mapping[str, str]) -> list[str]:
    """Return the evidence lines of the reasons that have an output tail: the last lines of each agent's pane."""
    lines: list[str] = []
    for reason in reasons:
        tail = tails.get(reason["subject"])
        if tail is None:
            continue
        kept = [line for line in tail.splitlines() if line.strip()][-EVIDENCE_LINES:]
        lines.append(_inert(f"{reason['subject']} ({reason['code']}), last output:"))
        lines.extend(_inert(line) for line in kept)
    return lines


def _record(item: Mapping) -> str:
    fields = [f"{key}={item[key]}" for key in WARNING_FIELDS if key in item]
    return " ".join([str(item["code"]), *fields])


def _section(title: str, lines: list[str]) -> list[str]:
    return [title, *lines] if lines else []


def draft(reasons: Sequence[Mapping], tails: Mapping[str, str], notices: Sequence[Mapping] = (),
          warnings: Sequence[Mapping] = ()) -> str:
    """Return the wake text after the `WAKE:` and `Wake id:` lines, each line ending in a line feed."""
    lines = [POINTER]
    lines += _section("Evidence:", evidence(reasons, tails))
    lines += _section("Notices:", [_inert(_record(item)) for item in notices])
    lines += _section("Warnings:", [_inert(_record(item)) for item in warnings])
    return "\n".join(lines) + "\n"
