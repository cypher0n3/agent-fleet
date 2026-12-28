"""The TUI profiles: what each supported harness draws, read from `assets/tui-profiles.yaml`.

Satisfies R-SEND-002 (chrome is matched by shape), R-SEND-003 and owner ruling OQ-15 (the frame rule is
the harness's own observed shape, kept in its profile, with the box-drawing rule as the fallback for a TUI
with no profile), R-SEND-007 (idle shapes are exact), R-SEND-010 (one steering method from the closed list),
R-SEND-017 (each profile is pinned by a captured fixture; `tests/herdr` checks that every profile has one).
"""

from __future__ import annotations

import functools
import re
from dataclasses import dataclass
from pathlib import Path

from agent_fleet_lib import yaml_subset
from agent_fleet_lib.closed_lists import ALL

PROFILES_PATH = Path(__file__).resolve().parents[2] / "assets" / "tui-profiles.yaml"
FOOTER_PIECES = ("status", "model", "wrap", "shortcuts")


@dataclass(frozen=True)
class FrameShape:
    """The shape of a frame rule: its characters, its run, its indent, and the characters that may end it."""

    rule_chars: str
    left: str
    right: str
    min_run: int
    indent: int

    @property
    def pattern(self) -> re.Pattern[str]:
        """The compiled pattern of one rule line: an unbroken run somewhere, any label or padding around it."""
        rule = f"[{re.escape(self.rule_chars)}]"
        left, right = f"[{re.escape(self.left)}]", f"[{re.escape(self.right)}]"
        return re.compile(rf"^(?=.*{rule}{{{self.min_run}}}) {{0,{self.indent}}}{left}.*{right}\s*$")


# The shared fallback for a harness with no profile: the box-drawing rule (owner ruling OQ-15).
FALLBACK_FRAME = FrameShape(rule_chars="─━", left="─━", right="─━", min_run=20, indent=0)


@dataclass(frozen=True)
class Layout:
    """How a harness frames its input and how it steers."""

    name: str
    steer: str
    multi_line: bool
    faint_is_suggestion: bool
    frame: FrameShape | None
    prompt: re.Pattern[str] | None
    footer: dict[str, re.Pattern[str]]


@dataclass(frozen=True)
class Profile(Layout):
    """One harness: its layout, and what an idle or unsafe screen looks like."""

    idle: tuple[re.Pattern[str], ...]
    unsafe_submit: tuple[re.Pattern[str], ...]
    reflow_tail: str | None = None

    @property
    def rule(self) -> re.Pattern[str]:
        """The pattern of this harness's frame rule: its own shape, else the shared fallback."""
        return (self.frame or FALLBACK_FRAME).pattern


def _frame(name: str, raw: dict) -> FrameShape:
    shape = FrameShape(str(raw["rule_chars"]), str(raw["left"]), str(raw["right"]), int(raw["min_run"]),
                       int(raw["indent"]))
    if not (shape.rule_chars and shape.left and shape.right and shape.min_run >= 1 and shape.indent >= 0):
        raise ValueError(f"{name}: the frame needs characters, a run of 1 or more, and an indent of 0 or more")
    return shape


def build(name: str, raw: dict) -> Profile:
    """Build one profile from its mapping, or raise ValueError naming the profile and the defect."""
    steer = raw.get("steer")
    if steer not in ALL["steer_methods"]:
        raise ValueError(f"{name}: the steer method {steer!r} is not in the closed list")
    if not raw.get("idle"):
        raise ValueError(f"{name}: a profile needs idle shapes")
    footer = {piece: re.compile(text) for piece, text in raw.get("footer", {}).items()}
    if not set(footer) <= set(FOOTER_PIECES) or footer and not {"model", "wrap"} <= set(footer):
        raise ValueError(f"{name}: a footer holds a model and a wrap, and only {', '.join(FOOTER_PIECES)}")
    prompt = re.compile(raw["prompt_regex"]) if "prompt_regex" in raw else None
    if prompt is not None and "frame" in raw:
        raise ValueError(f"{name}: a profile has a prompt row or a frame, not both")
    return Profile(
        name=name, steer=steer, multi_line=bool(raw.get("multi_line")),
        faint_is_suggestion=bool(raw.get("faint_is_suggestion")),
        frame=_frame(name, raw["frame"]) if "frame" in raw else None, prompt=prompt, footer=footer,
        idle=tuple(re.compile(text) for text in raw["idle"]),
        unsafe_submit=tuple(re.compile(text) for text in raw.get("unsafe_submit", ())),
        reflow_tail=raw.get("reflow_tail"))


@functools.cache
def load_profiles(path: Path = PROFILES_PATH) -> dict[str, Profile]:
    """Read every profile once."""
    data = yaml_subset.loads(path.read_text(encoding="utf-8"))
    return {name: build(name, raw) for name, raw in data.items()}


def profile_for(kind: str | None, override: str | None) -> Profile | None:
    """Return the profile `--tui` names, else the one for the detected kind, else None."""
    return load_profiles().get(override or kind or "")
