"""Steering a delivered message into the target's running turn, by the profile's steer method.

Satisfies R-SEND-010 (steer methods are a closed list; only `enter_then_enter` ever presses a second Enter, and only
once, never a third), R-SEND-011 (the second Enter waits until the message shows as a queued row, found by its squashed
header and opening, exactly once, and not on the screen before the send), R-SEND-012 (a message already steering is
never pressed on, since another Enter would interrupt the turn), R-SEND-013 (queued input refuses a later send), and
the closed lists `steer_methods`, `steer_results`, and `queued_row_states`.
"""

from __future__ import annotations

import re

from agent_fleet_lib.errors import FleetError

from . import detect
from .context import Context
from .profiles import Profile

CONFIRM_READS = 3
CONFIRM_DELAY_S = 0.5
QUEUED_ROW_WINDOW = 6
FOLLOWUPS_WINDOW = 15
FOLLOWUPS_TOP = "┌─ follow-ups"
FOLLOWUPS_BOTTOM = "└"
FRAME_SIDE = "│"
INTERRUPT_HINT = "enterinterruptandsend"
QUEUED_KEY_CHARS = 24
STEERING_MARK = "·steering"
HEADER = re.compile(r"^\[agent [^\]]+, not operator(, reply wanted)?\] ")
WHITESPACE = re.compile(r"\s+")
QUEUED_GLYPH = re.compile(r"^[•·›>→*○-]\s*")
ALREADY_STEERING = "the message already shows as steering, so no Enter was pressed; another would interrupt the turn"
AMBIGUOUS = ("the queued rows are ambiguous (the message matched more than once, was already on screen before the "
             "send, or sits behind a steering row), so no Enter was pressed")
ABSENT = "the queued message did not show above an empty input box"


def message_key(text: str) -> tuple[str, bool]:
    """Return (key, exact): the squashed header plus the body's opening, and whether that is the whole body."""
    header = HEADER.match(text)
    head = WHITESPACE.sub("", header.group(0)) if header else ""
    body = WHITESPACE.sub("", text[header.end():] if header else text)
    if len(body) < QUEUED_KEY_CHARS:
        return head + body, True
    return head + body[:QUEUED_KEY_CHARS], False


def squash(row: str) -> str:
    """Return a row with its queued glyph and all whitespace removed, for comparing text across a reflow."""
    return WHITESPACE.sub("", QUEUED_GLYPH.sub("", row.strip()))


def followups_box(lines: list[str], prompt_row: int) -> list[str] | None:
    """Return the inner rows of a framed follow-ups box within the window above the prompt row, or None."""
    start = max(0, prompt_row - FOLLOWUPS_WINDOW)
    tops = [i for i in range(start, prompt_row) if lines[i].strip().startswith(FOLLOWUPS_TOP)]
    if not tops:
        return None
    for end in range(tops[-1] + 1, prompt_row):
        if lines[end].strip().startswith(FOLLOWUPS_BOTTOM):
            return lines[tops[-1] + 1:end]
    return None


def queued_rows(lines: list[str], profile: Profile) -> list[str]:
    """Return the rows just above the input region, each squashed; none when the screen has no input region."""
    try:
        start, _ = detect.region_bounds(lines, profile)
    except FleetError:
        return []
    prompt_row = start - 1 if profile.prompt is None else start
    box = followups_box(lines, prompt_row)
    if box is not None:
        return [squash(row.strip().removeprefix(FRAME_SIDE).removesuffix(FRAME_SIDE)) for row in box]
    return [squash(row) for row in lines[max(0, prompt_row - QUEUED_ROW_WINDOW):prompt_row]]


def _starts_here(rows: list[str], start: int, key: str, exact: bool) -> bool:
    if not rows[start]:
        return False
    if not exact:
        return "".join(rows[start:]).startswith(key)
    return any("".join(rows[start:end]).removesuffix(STEERING_MARK) == key for end in range(start + 1, len(rows) + 1))


def matching_rows(rows: list[str], key: str, exact: bool) -> list[int]:
    """Return the rows where the message's block begins; never a match in the middle of a row."""
    return [i for i in range(len(rows)) if _starts_here(rows, i, key, exact)]


def queued_row_state(lines: list[str], profile: Profile, text: str, before: list[str]) -> str:
    """Classify the message's queued block as `queued`, `steering`, `absent`, or `ambiguous` (never press on it)."""
    key, exact = message_key(text)
    rows = queued_rows(lines, profile)
    starts = matching_rows(rows, key, exact)
    if matching_rows(queued_rows(before, profile), key, exact) or len(starts) > 1:
        return "ambiguous"
    if not starts:
        return "absent"
    if any(STEERING_MARK in row for row in rows[:starts[0]]):
        return "ambiguous"
    below = rows[starts[0]:]
    return "steering" if any(STEERING_MARK in row or INTERRUPT_HINT in row for row in below) else "queued"


def _unconfirmed(ctx: Context, pane: str, profile: Profile, text: str,
                 before: list[str]) -> tuple[str | None, str, bool]:
    """Read the screen once; return (why a second Enter is not safe yet, the result if it stays so, read again)."""
    try:
        argv = ["pane", "read", pane, "--source", "visible"] + (["--ansi"] if profile.faint_is_suggestion else [])
        lines = detect.screen_lines(ctx.runner.read_text(argv), profile.faint_is_suggestion)
        detect.classify(lines, profile)
        state = queued_row_state(lines, profile, text, before)
    except FleetError as error:
        return f"screen check failed: {error.message}", "sent_not_steered_check_failed", True
    if state == "steering":
        return ALREADY_STEERING, "already_steering", False
    if state == "ambiguous":
        return AMBIGUOUS, "sent_not_steered_ambiguous", False
    if state == "absent":
        return ABSENT, "sent_not_steered_check_failed", True
    return None, "steered", False


def after_send(ctx: Context, pane: str, profile: Profile | None, text: str, status: str | None,
               before: list[str]) -> dict:
    """Return the report's `steer` block, pressing the second Enter only when it is confirmed safe (R-SEND-010)."""
    method = profile.steer if profile else "none_verified"
    block: dict = {"method": method}
    if profile is None or method != "enter_then_enter":
        return {**block, "result": "agent_handles" if method != "none_verified" else "not_applicable"}
    if status != "working":
        return {**block, "result": "not_needed"}
    detail, result = None, "sent_not_steered_check_failed"
    for read in range(CONFIRM_READS):
        if read:
            ctx.sleep(CONFIRM_DELAY_S)
        detail, result, again = _unconfirmed(ctx, pane, profile, text, before)
        if detail is None:
            try:
                ctx.runner.send(["pane", "send-keys", pane, "enter"])
            except FleetError as error:
                return {**block, "result": "sent_not_steered_check_failed",
                        "detail": f"second Enter failed: {error.message}"}
            return {**block, "result": "steered"}
        if not again:
            break
    return {**block, "result": result, "detail": detail}
