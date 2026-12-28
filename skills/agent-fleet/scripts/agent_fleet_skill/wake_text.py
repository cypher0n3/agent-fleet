"""The text of a wake beyond its first two lines: the pointer, the evidence, and the warnings.

Satisfies docs/specs/agent-fleet.md#fleet-monitor-daemon (a wake body holds a pointer to the standing instructions
in the captain's `AGENTS.md`, then evidence, then warnings; board and pane evidence is inert text, every control
character normalized through `one_line`, and each evidence, notice, and warning line prefixed with ` | ` so no line can
imitate a message header or trigger the wrapper's header-lookalike refusal, on multi-line and folded paths alike).

The module is pure: it turns what the tick found into text, and the sender decides whether the whole body is
sent inline or written to a wake file.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from types import MappingProxyType

from agent_fleet_lib.single_line import one_line

POINTER = 'Standing instructions: your AGENTS.md, "Handling a WAKE".'
PREFIX = " | "
EVIDENCE_LINES = 12
WARNING_FIELDS = ("subject", "count", "limit", "age_seconds", "message")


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


def _pointers(reasons: Sequence[Mapping], has_evidence: bool) -> dict[str, bool]:
    """Return which section pointers of the policy apply to a wake: its evidence, the duties, and the review."""
    codes = {item["code"] for item in reasons}
    routine = "routine_duties" in codes
    return {"evidence_pointer": has_evidence, "duties_pointer": routine or "duty_flagged" in codes,
            "backend_pointer": routine, "review_pointer": routine}


def draft(reasons: Sequence[Mapping], tails: Mapping[str, str], warnings: Sequence[Mapping] = (),
          prompts: Mapping[str, str] = MappingProxyType({})) -> str:
    """Return the wake text after the `WAKE:` and `Wake id:` lines, each line ending in a line feed.

    The policy's `prompts` replace the built-in pointer; a section pointer the policy sets is added when its section
    applies, and a key the policy leaves empty adds nothing.
    """
    lines = [one_line(prompts.get("verify_pointer", POINTER))]
    found = evidence(reasons, tails)
    for name, applies in _pointers(reasons, bool(found)).items():
        if applies and name in prompts:
            lines.append(one_line(prompts[name]))
    lines += _section("Evidence:", found)
    lines += _section("Warnings:", [_inert(_record(item)) for item in warnings])
    return "\n".join(lines) + "\n"
