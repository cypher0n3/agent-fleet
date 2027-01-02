"""Kind profiles: what each agent draws, read from ``assets/tui-profiles.json``.

Satisfies R-SEND-004 (each profile is pinned by a captured fixture, and a profile may name a signal a draft cannot
fake). A kind with no profile is not in the table; frame detection then uses FALLBACK_FRAME.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

PROFILES_PATH = Path(__file__).resolve().parents[2] / "assets" / "tui-profiles.json"
STEER_METHODS = ("enter", "enter_then_enter", "setting", "none_verified")
FOOTER_PIECES = ("status", "model", "wrap", "shortcuts")
# U+2500 and U+2501, the box-drawing rules a kind with no profile falls back to.
FALLBACK_CHARS = "─━"
# A dialog sign is read only in the last rows, where a kind draws its status row.
DIALOG_ROWS = 3


@dataclass(frozen=True)
class FrameShape:
    """The rule characters, the run, the indent, and the end characters of one kind's frame."""

    rule_chars: str
    left: str
    right: str
    min_run: int
    indent: int

    @property
    def pattern(self) -> re.Pattern[str]:
        """Return the line pattern of this shape: a run of the rule characters, within the indent.

        pre: isinstance(self.rule_chars, str) and bool(self.rule_chars)
        pre: isinstance(self.left, str) and bool(self.left)
        pre: isinstance(self.right, str) and bool(self.right)
        pre: isinstance(self.min_run, int) and not isinstance(self.min_run, bool) and self.min_run >= 1
        pre: isinstance(self.indent, int) and not isinstance(self.indent, bool) and self.indent >= 0
        post: isinstance(__return__, re.Pattern)
        """
        rule = f"[{re.escape(self.rule_chars)}]"
        left, right = f"[{re.escape(self.left)}]", f"[{re.escape(self.right)}]"
        return re.compile(rf"^(?=.*{rule}{{{self.min_run}}}) {{0,{self.indent}}}{left}.*{right}\s*$")


FALLBACK_FRAME = FrameShape(FALLBACK_CHARS, FALLBACK_CHARS, FALLBACK_CHARS, 20, 0)


@dataclass(frozen=True)
class Screen:
    """The shapes one kind draws: its frame or prompt, and what an empty or unsafe pane looks like."""

    frame: FrameShape | None
    prompt: re.Pattern[str] | None
    footer: dict[str, re.Pattern[str]]
    idle: tuple[re.Pattern[str], ...]
    unsafe_submit: tuple[re.Pattern[str], ...]
    dialog: tuple[re.Pattern[str], ...] = ()
    reflow_tail: str | None = None


@dataclass(frozen=True)
class Profile:
    """One kind: how it steers, whether it names a pasted-rule signal, and the screen it draws."""

    name: str
    steer: str
    multi_line: bool
    faint_is_suggestion: bool
    signal: str | None
    screen: Screen

    def names_signal(self) -> bool:
        """Return whether this profile names a signal a draft cannot fake.

        pre: self.signal is None or isinstance(self.signal, str)
        post: __return__ is (self.signal is not None)
        """
        return self.signal is not None


def _text(value: object) -> str:
    """Return `value` when it is non-empty text, or raise ValueError."""
    if not isinstance(value, str) or not value:
        raise ValueError("expected text")
    return value


def _count(value: object, minimum: int) -> int:
    """Return `value` when it is an integer of at least `minimum`, or raise ValueError."""
    if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
        raise ValueError("expected a count")
    return value


def _compile(name: str, text: object) -> re.Pattern[str]:
    """Return the compiled pattern, or raise ValueError naming the profile."""
    if not isinstance(text, str):
        raise ValueError(f"{name}: a pattern is text")
    try:
        return re.compile(text)
    except re.error as error:
        raise ValueError(f"{name}: {error}") from error


def _patterns(name: str, raw: object, label: str) -> tuple[re.Pattern[str], ...]:
    """Return the compiled patterns in `raw`, or an empty tuple when `raw` is absent."""
    if raw is None:
        return ()
    if not isinstance(raw, list):
        raise ValueError(f"{name}: {label} are a list")
    return tuple(_compile(name, item) for item in raw)


def _frame(name: str, raw: object) -> FrameShape:
    """Return the frame shape, or raise ValueError naming the profile and the defect."""
    if not isinstance(raw, dict):
        raise ValueError(f"{name}: the frame is a mapping")
    try:
        return FrameShape(
            _text(raw["rule_chars"]), _text(raw["left"]), _text(raw["right"]),
            _count(raw["min_run"], 1), _count(raw["indent"], 0))
    except (KeyError, ValueError) as error:
        raise ValueError(
            f"{name}: the frame needs characters, a run of 1 or more, and an indent of 0 or more") from error


def _box(name: str, raw: dict) -> tuple[FrameShape | None, re.Pattern[str] | None]:
    """Return the frame or the prompt pattern; a profile has one of them."""
    frame = _frame(name, raw["frame"]) if "frame" in raw else None
    prompt = _compile(name, raw["prompt_regex"]) if "prompt_regex" in raw else None
    if (frame is None) == (prompt is None):
        raise ValueError(f"{name}: a profile has a prompt row or a frame, not both")
    return frame, prompt


def _footer(name: str, raw: dict) -> dict[str, re.Pattern[str]]:
    """Return the footer pieces, each a pattern anchored to one fixed word."""
    footer = raw.get("footer", {})
    if not isinstance(footer, dict):
        raise ValueError(f"{name}: a footer is a mapping")
    pieces = set(footer)
    if not pieces <= set(FOOTER_PIECES) or (pieces and not {"model", "wrap"} <= pieces):
        raise ValueError(f"{name}: a footer holds a model and a wrap, and only {', '.join(FOOTER_PIECES)}")
    return {piece: _compile(name, footer[piece]) for piece in footer}


def _flag(name: str, raw: dict, key: str) -> bool:
    """Return the boolean `key`, defaulting to false when the profile omits it."""
    value = raw.get(key, False)
    if not isinstance(value, bool):
        raise ValueError(f"{name}: {key} is true or false")
    return value


def _optional_text(name: str, raw: dict, key: str) -> str | None:
    """Return the text of `key`, or None when the profile omits it."""
    if key not in raw or raw[key] is None:
        return None
    value = raw[key]
    if not isinstance(value, str) or not value:
        raise ValueError(f"{name}: {key} is text")
    return value


def _build(name: str, raw: object) -> Profile:
    """Return one profile, or raise ValueError naming the profile and the defect."""
    if not name or not isinstance(raw, dict):
        raise ValueError("a profile needs a name and a mapping")
    steer = raw.get("steer")
    if steer not in STEER_METHODS:
        raise ValueError(f"{name}: the steer method {steer!r} is not one of {', '.join(STEER_METHODS)}")
    idle = _patterns(name, raw.get("idle"), "idle shapes")
    if not idle:
        raise ValueError(f"{name}: a profile needs idle shapes")
    frame, prompt = _box(name, raw)
    screen = Screen(
        frame=frame, prompt=prompt, footer=_footer(name, raw), idle=idle,
        unsafe_submit=_patterns(name, raw.get("unsafe_submit"), "unsafe shapes"),
        dialog=_patterns(name, raw.get("dialog"), "dialog shapes"),
        reflow_tail=_optional_text(name, raw, "reflow_tail"))
    return Profile(
        name=name, steer=steer, multi_line=_flag(name, raw, "multi_line"),
        faint_is_suggestion=_flag(name, raw, "faint_is_suggestion"),
        signal=_optional_text(name, raw, "signal"), screen=screen)


def unsafe_shown(screen: Screen, lines: list[str]) -> bool:
    """Return whether any line of the whole screen matches an unsafe-submit shape.

    pre: isinstance(screen, Screen)
    pre: isinstance(lines, list) and all(isinstance(line, str) for line in lines)
    post: isinstance(__return__, bool)
    """
    return any(shape.match(line) for line in lines for shape in screen.unsafe_submit)


def dialog_shown(screen: Screen, lines: list[str]) -> bool:
    """Return whether a dialog shape matches one of the last DIALOG_ROWS non-blank lines.

    pre: isinstance(screen, Screen)
    pre: isinstance(lines, list) and all(isinstance(line, str) for line in lines)
    post: isinstance(__return__, bool)
    """
    tail = [line for line in lines if line.strip()][-DIALOG_ROWS:]
    return any(shape.match(line) for line in tail for shape in screen.dialog)


def load_profiles(path: Path = PROFILES_PATH) -> dict[str, Profile]:
    """Return every profile in `path`, keyed by kind name.

    pre: isinstance(path, Path) and path.is_file() and path.suffix == ".json"
    post: isinstance(__return__, dict) and all(value.name == key for key, value in __return__.items())
    raises: OSError, ValueError
    """
    if not isinstance(path, Path) or not path.is_file() or path.suffix != ".json":
        raise ValueError("profiles are read from a json file")
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not data:
        raise ValueError("the profiles file holds a mapping of kind names")
    return {name: _build(name, raw) for name, raw in data.items()}


def profile_for(kind: str | None, override: str | None = None) -> Profile | None:
    """Return the profile `override` names, else the one for `kind`, else None.

    pre: kind is None or isinstance(kind, str)
    pre: override is None or isinstance(override, str)
    post: __return__ is None or isinstance(__return__, Profile)
    """
    if kind is not None and not isinstance(kind, str):
        raise ValueError("a kind is text")
    if override is not None and not isinstance(override, str):
        raise ValueError("an override is text")
    name = override or kind or ""
    if not name:
        return None
    return load_profiles().get(name)
