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

from .daemon_health import COMPONENT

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


def _pointers(reasons: Sequence[Mapping], has_evidence: bool, has_backend: bool) -> dict[str, bool]:
    """Return which section pointers of the policy apply to a wake: evidence, duties, backends, and review."""
    codes = {item["code"] for item in reasons}
    return {"evidence_pointer": has_evidence, "duties_pointer": "routine_duties" in codes or "duty_flagged" in codes,
            "backend_pointer": has_backend, "review_pointer": "routine_duties" in codes}


def backends(capacity: object, reasons: Sequence[Mapping]) -> tuple[list[str], list[dict]]:
    """Return the `Backends:` lines for a wake that encourages dispatching, and the warnings that go with them.

    Only a wake with a `work_pending` or `routine_duties` reason has the section. A section that cannot be read puts
    the degraded warning in its place (backend-capacity.md#wake-section).
    """
    if capacity is None or not {item["code"] for item in reasons} & {"work_pending", "routine_duties"}:
        return [], []
    lines = capacity.section()
    if lines is None:
        return [], [{"code": "degraded", "subject": COMPONENT, "message": "backend registry unreadable"}]
    return lines, []


def draft(reasons: Sequence[Mapping], tails: Mapping[str, str], warnings: Sequence[Mapping] = (),
          prompts: Mapping[str, str] = MappingProxyType({}), backend: Sequence[str] = ()) -> str:
    """Return the wake text after the `WAKE:` and `Wake id:` lines, each line ending in a line feed.

    The policy's `prompts` replace the built-in pointer; a section pointer the policy sets is added when its section
    applies, and a key the policy leaves empty adds nothing. `backend` holds the lines of the `Backends:` section,
    which go ahead of the warnings.
    """
    lines = [one_line(prompts.get("verify_pointer", POINTER))]
    found = evidence(reasons, tails)
    for name, applies in _pointers(reasons, bool(found), bool(backend)).items():
        if applies and name in prompts:
            lines.append(one_line(prompts[name]))
    lines += _section("Evidence:", found)
    lines += [line[:len(line) - len(line.lstrip())] + one_line(line) for line in backend]
    lines += _section("Warnings:", [_inert(_record(item)) for item in warnings])
    return "\n".join(lines) + "\n"
