"""Reading the screen: the input box, its chrome, and whether it is empty.

Satisfies R-SEND-001 (a send waits for an input box read as empty), R-SEND-002 (frame rules, footers, and status
lines are matched by shape), R-SEND-003 and owner ruling OQ-15 (the frame rule comes from the harness's profile,
the box-drawing rule is the fallback), R-SEND-004 (the top rule is no wider than the bottom rule and at most 5
columns narrower), R-SEND-005 (a framed box is empty only when it holds exactly one line), R-SEND-006 (a rule
pasted at the first column within 5 columns of the pane width still passes as the top rule: a known gap, not a
complete guard), R-SEND-007 (idle shapes match exactly), R-SEND-008 (an unknown line below an empty prompt row is
refused, never guessed), R-SEND-013 (queued follow-ups refuse the send).
"""

from __future__ import annotations

import re
import unicodedata

from .outcomes import refuse
from .profiles import Profile

FRAME_WIDTH_SLACK = 5
_ESCAPE = re.compile(r"\x1b(?:\[([0-9;:?]*)([@-~])|\][^\x07\x1b]*(?:\x07|\x1b\\)|[@-Z\\-_])")
_COLOR_SELECTORS = ("38", "48", "58")


def _faint_after(params: str, faint: bool) -> bool:
    """Return whether text is faint after one SGR sequence, skipping the arguments of an extended color."""
    codes = params.replace(":", ";").split(";")
    index = 0
    while index < len(codes):
        code = codes[index] or "0"
        if code in _COLOR_SELECTORS:
            index += 5 if codes[index + 1:index + 2] == ["2"] else 3
            continue
        if code in ("0", "22"):
            faint = False
        elif code == "2":
            faint = True
        index += 1
    return faint


def screen_lines(text: str, drop_faint: bool) -> list[str]:
    """Return a screen read as plain lines: escapes removed, and faint text too when `drop_faint` is set.

    A harness that draws a suggested prompt in faint text inside an empty box does not draw typed text faint.
    """
    faint = False
    lines = []
    for line in text.splitlines():
        kept, position = [], 0
        for match in _ESCAPE.finditer(line):
            if not (drop_faint and faint):
                kept.append(line[position:match.start()])
            if match.group(2) == "m":
                faint = _faint_after(match.group(1), faint)
            position = match.end()
        if not (drop_faint and faint):
            kept.append(line[position:])
        lines.append("".join(kept))
    return lines


SHELL_TYPED = re.compile(r"[$#%>❯»] +\S")


def shell_typed(lines: list[str]) -> bool:
    """Return whether the last non-blank line of a shell pane shows text typed after a prompt marker.

    A shell has no profile, so this reads only the one sign every prompt gives: a marker (`$`, `#`, `%`, `>`) and
    then text on the line the cursor is on. A line that merely looks like it is refused too, which only delays a send.
    """
    last = next((line for line in reversed(lines) if line.strip()), "")
    return bool(SHELL_TYPED.search(last))


def display_width(line: str) -> int:
    """Return the columns the line fills: wide characters count two, trailing spaces none (R-SEND-004)."""
    return sum(2 if unicodedata.east_asian_width(char) in "WF" else 1 for char in line.rstrip())


def region_bounds(lines: list[str], profile: Profile) -> tuple[int, int]:
    """Return the first and one-past-last line of the input region.

    A framed profile gives the lines between the last two frame rules; a prompt-row profile gives the last prompt
    row and all below it. Raises the refusal `no_input_frame` or `no_prompt_row` when the screen shows neither.
    """
    if profile.prompt is not None:
        rows = [index for index, line in enumerate(lines) if profile.prompt.match(line)]
        if not rows:
            raise refuse("no_prompt_row", "no input prompt found in the visible screen (pane scrolled or unrecognized "
                                          "TUI); refusing the send")
        return rows[-1], len(lines)
    rule = profile.rule
    rules = [index for index, line in enumerate(lines) if rule.match(line)]
    framed = len(rules) >= 2 and 0 <= display_width(lines[rules[-1]]) - display_width(lines[rules[-2]]) \
        <= FRAME_WIDTH_SLACK
    if not framed or rules[-1] - rules[-2] < 2:
        raise refuse("no_input_frame", "no input frame found in the visible screen (pane scrolled, a pasted rule, or "
                                       "an unrecognized TUI); refusing the send")
    return rules[-2] + 1, rules[-1]


def input_region(lines: list[str], profile: Profile) -> list[str]:
    """Return the input region of the screen (see `region_bounds`)."""
    start, end = region_bounds(lines, profile)
    return lines[start:end]


def _is_chrome(line: str, profile: Profile) -> bool:
    """Return whether the line is blank or one of the profile's exact idle shapes."""
    return not line.strip() or any(pattern.match(line) for pattern in profile.idle)


def _footer_start(region: list[str], profile: Profile) -> int | None:
    """Return the index where the profile's footer block starts at the end of the region, or None."""
    footer = profile.footer
    end = len(region)
    while end > 1 and not region[end - 1].strip():
        end -= 1
    if "shortcuts" in footer and end > 1 and footer["shortcuts"].match(region[end - 1]):
        end -= 1
    if end <= 1:
        return None
    model, line = end - 1, region[end - 1]
    if end > 2 and footer["wrap"].match(region[end - 1]):
        model, line = end - 2, region[end - 2].rstrip() + " " + region[end - 1].strip()
    if model < 2 or not footer["model"].match(line):
        return None
    if "status" in footer and footer["status"].match(region[model - 1]):
        model -= 1
    return model if model >= 2 and not region[model - 1].strip() else None


def unknown_lines(region: list[str], profile: Profile) -> list[str]:
    """Return the region's lines that are neither blank, an idle shape, nor the profile's trailing footer.

    The footer counts only as the last block of the region, below a blank line and at least two lines below the
    prompt row, each piece anchored to one fixed word, so a draft cannot pass as a footer (R-SEND-002).
    """
    start = _footer_start(region, profile) if profile.footer else None
    kept = region if start is None else region[:start]
    return [line for line in kept if not _is_chrome(line, profile)]


def is_reflow_tail(unknown: list[str], profile: Profile) -> bool:
    """Return whether the unknown lines are only the profile's `reflow_tail` split over two or more rows.

    A harness redraws a follow-up hint for a moment after a width change, leaving it in pieces on rows of their
    own; such a screen is unverified, never empty and never a draft.
    """
    parts = [line.strip() for line in unknown]
    tail = profile.reflow_tail
    return bool(tail) and len(parts) > 1 and all(parts) and "".join(parts).replace(" ", "") == tail.replace(" ", "")


def classify(lines: list[str], profile: Profile) -> None:
    """Return when the input reads as empty; else raise the refusal that says why.

    The refusals are `unsafe_submit` (queued input or a send-now action on the screen, R-SEND-013), `no_input_frame`,
    `no_prompt_row`, `unrecognized_chrome` (an empty prompt row above a line the profile does not know, R-SEND-008),
    and `typed_text` (any other unknown line, or a second line in a framed box, R-SEND-005).
    """
    if any(pattern.match(line) for pattern in profile.unsafe_submit for line in lines):
        raise refuse("unsafe_submit", "the screen shows queued input or a send-now action; refusing Enter, which "
                                      "could interrupt the turn")
    region = input_region(lines, profile)
    unknown = unknown_lines(region, profile)
    if not unknown and (profile.prompt is not None or len(region) == 1):
        return
    if profile.prompt is not None and all(_is_chrome(line, profile) for line in region[:2]):
        raise refuse("unrecognized_chrome", f"the prompt row is empty but the profile does not recognize "
                                            f"{unknown[0].strip()!r}; refusing the send")
    raise refuse("typed_text", "the input box holds unsubmitted text; refusing the send so it never fuses with it")
