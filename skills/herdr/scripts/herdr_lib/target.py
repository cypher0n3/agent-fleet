"""One target of a send: its checks, its tier, and the herdr command that delivers to it.

Satisfies R-SEND-001 (a send passes only after the input box was read as empty, except through the last-resort
tier), R-SEND-009 (a send that failed after typing may have begun is never resent), R-FLEET-016 (three tiers, each
submitting; tier 3 reads the agent state and the screen and refuses a blocked, working, unknown, or not-ready
agent, typed text the profile can identify, and any busy or dialog sign), R-FLEET-005 (a blocked dialog, a changed
state, and a working target under `--disable-working` refuse; a working target otherwise passes).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, replace

from agent_fleet_lib.errors import FleetError
from agent_fleet_lib.input_repair import DICTIONARY, Field, repair_value

from . import detect
from .context import Context
from .outcomes import refuse
from .profiles import Profile, load_profiles, profile_for
from .runner import get_agent
from .stamps import instant
from .targets import PANE_ID, Found, resolve

# The refusals that come from reading the screen; any other leaves the input unchecked.
SCREEN_REASONS = frozenset({"typed_text", "unrecognized_chrome", "no_input_frame", "no_prompt_row", "unsafe_submit",
                            "raw_unsafe"})
KNOWN_STATUSES = ("idle", "done", "working", "blocked", "unknown")
# Visible signs that a pane is working, holds queued input, or shows a dialog. The raw tier cannot prove the box
# empty, so any of them refuses it.
RAW_DANGER = tuple(re.compile(text, re.IGNORECASE) for text in (
    r"esc to interrupt", r"ctrl\+c to stop", r"messages to be submitted", r"queued messages?", r"\bworking\.\.\.",
    r"do you want to", r"\(y/n\)", r"trust (this|the) (workspace|folder|files)", r"workspace trust"))


@dataclass(frozen=True)
class Options:
    """What the caller asked of the send that the checks and the deliverer need again."""

    tui: str | None = None
    disable_working: bool = False
    raw_fallback: bool = False
    expect_tui: str | None = None
    # Set when resolution itself refused for a raw-fallback reason: the agent is not detected, or has no profile.
    undetected: str | None = None


class Target:
    """A resolved target and the latest observation of it."""

    def __init__(self, ctx: Context, requested: str, found: Found, options: Options):
        self.ctx = ctx
        self.requested = requested
        self.found = found
        self.options = options
        self.raw_reason: str | None = None
        self.screen_before: list[str] = []
        self.observed: dict = {"input": "unchecked"}

    @property
    def undetected(self) -> str | None:
        """Why resolution found no usable agent, when it did not."""
        return self.options.undetected

    @property
    def profile(self) -> Profile | None:
        """The profile in force: `--tui`, else the detected kind's."""
        return profile_for(self.found.kind, self.options.tui)

    @property
    def pane(self) -> str:
        """The target's pane id."""
        return self.found.pane

    @property
    def tui(self) -> str:
        """The profile name in force: `--tui`, else the detected kind."""
        return self.options.tui or self.found.kind

    @property
    def tier(self) -> int:
        """The tier of the last passed check: 1 `agent prompt`, 2 `--tui` through `pane run`, 3 the raw fallback."""
        if self.raw_reason:
            return 3
        return 2 if self.options.tui else 1

    @property
    def keeps_line_breaks(self) -> bool:
        """Whether the delivery path sends line breaks as one message: tier 1 to a kind verified for it."""
        return (self.options.tui is None and not self.options.raw_fallback and self.undetected is None
                and self.profile is not None and self.profile.multi_line)

    def describe(self) -> dict:
        """Return the `target` block of a report."""
        return {"requested": self.requested, "pane_id": self.pane, "tui": self.tui}

    def tier_fields(self) -> dict:
        """Return the tier fields of a report."""
        return {"tier": self.tier, "raw_fallback_reason": self.raw_reason}

    def _snapshot(self) -> dict:
        agent = get_agent(self.ctx.runner, self.pane)
        for field in ("state_change_seq", "agent_status"):
            if field not in agent:
                raise refuse("missing_field", f"herdr returned the agent with no {field}; refusing the send")
        self.observed.update(agent_status=agent["agent_status"], interactive_ready=agent.get("interactive_ready"),
                             seq=agent["state_change_seq"],
                             observed_at=instant(self.ctx.clock()))
        return agent

    def _read_screen(self, profile: Profile | None) -> list[str]:
        argv = ["pane", "read", self.pane, "--source", "visible"]
        faint = bool(profile and profile.faint_is_suggestion)
        if faint:
            argv.append("--ansi")
        return detect.screen_lines(self.ctx.runner.read_text(argv), faint)

    def _not_blocked(self, agent: dict) -> None:
        if agent["agent_status"] != "blocked":
            return
        try:
            dialog = self.ctx.runner.read_text(["agent", "read", self.pane, "--source", "recent-unwrapped",
                                                "--lines", "50"]).splitlines()
        except FleetError:
            dialog = []
        raise refuse("blocked", "the agent is blocked by an approval or question dialog", dialog=dialog)

    def _state_allowed(self, agent: dict) -> None:
        status = agent["agent_status"]
        if status not in KNOWN_STATUSES or status == "unknown":
            raise refuse("unknown_state", f"the agent state {status!r} is not known; refusing the send")
        # herdr omits interactive_ready for some panes; only an explicit false refuses, and the screen check
        # still has to prove the box empty.
        if agent.get("interactive_ready") is False:
            raise refuse("not_interactive_ready", "herdr says the agent is not ready for input; refusing the send")
        if status == "working" and self.options.disable_working:
            raise refuse("working", "the agent is working and --disable-working is set; refusing the send")

    def _unchanged(self, expected: int) -> None:
        current = get_agent(self.ctx.runner, self.pane).get("state_change_seq")
        if current != expected:
            raise refuse("state_changed", f"the agent changed state during the checks ({expected} to {current}); "
                                          "refusing the send")

    def check_ready(self) -> None:
        """Run every check once; with `--raw-fallback`, fall back to the raw checks on a profile refusal (tier 3)."""
        self.observed = {"input": "unchecked"}
        self.raw_reason = None
        self.screen_before = []
        if self.undetected:
            self._check_raw(self.undetected)
            return
        try:
            self._check_profile()
        except FleetError as error:
            if not (self.options.raw_fallback and error.code == "unrecognized_chrome"):
                raise
            self._check_raw(error.code)

    def _check_profile(self) -> None:
        agent = self._snapshot()
        self._not_blocked(agent)
        self._state_allowed(agent)
        try:
            self.screen_before = self._read_screen(self.profile)
            detect.classify(self.screen_before, self.profile)
        except FleetError as error:
            self.observed["input"] = error.code if error.code in SCREEN_REASONS else "unchecked"
            raise
        self.observed["input"] = "empty"
        self._unchanged(agent["state_change_seq"])

    def _check_raw(self, reason: str) -> None:
        """Tier 3: no proof of an empty box, so refuse on any state or screen sign of a busy target."""
        agent = None if self.undetected == "target_missing" else self._snapshot()
        if agent is not None:
            self._not_blocked(agent)
            self._raw_state(agent)
        try:
            self.screen_before = self._read_screen(self.profile)
            self._raw_screen()
        except FleetError as error:
            self.observed["input"] = error.code if error.code in SCREEN_REASONS else "unchecked"
            raise
        if agent is not None:
            self._unchanged(agent["state_change_seq"])
        self.observed["input"] = "unverified"
        self.raw_reason = reason

    def _raw_state(self, agent: dict) -> None:
        status = agent["agent_status"]
        if status == "working":
            raise refuse("working", "raw fallback refused: the agent is working; the raw tier sends only to an idle "
                                    "agent")
        if status not in KNOWN_STATUSES or status == "unknown":
            raise refuse("unknown_state", f"raw fallback refused: the agent state {status!r} is not known")
        if agent.get("interactive_ready") is False:
            raise refuse("not_interactive_ready", "raw fallback refused: herdr says the agent is not ready")

    def _raw_screen(self) -> None:
        """Refuse typed text the profile can identify, and any busy or dialog sign (R-FLEET-016)."""
        if self.profile is not None:
            try:
                detect.classify(self.screen_before, self.profile)
            except FleetError as error:
                if error.code in ("typed_text", "unsafe_submit"):
                    raise
        for line in self.screen_before:
            if any(sign.search(line) for sign in RAW_DANGER):
                raise refuse("raw_unsafe", f"raw fallback refused: the screen shows a busy or dialog sign: "
                                           f"{line.strip()!r}")

    def refresh(self) -> None:
        """Read the agent state again after a send, so the report shows the status at return."""
        self.observed["input"] = "submitted"
        if self.undetected != "target_missing":
            try:
                self._snapshot()
            except FleetError as error:
                self.observed["refresh_error"] = error.message

    def send_argv(self) -> list[str]:
        """Return the herdr command start of the delivery: `agent prompt` for tier 1, else `pane run`.

        xorc always uses `pane run`, since herdr has no xorc kind to prompt."""
        if self.tier > 1 or self.tui == "xorc":
            return ["pane", "run", self.pane]
        return ["agent", "prompt", self.pane]


def repaired_options(ctx: Context, options: Options) -> Options:
    """Return the options with `--tui` and `--expect-tui` as profile names (OQ-05, Q-DYM-2): `Claude` becomes
    `claude` with a note, and a value that is no profile name is a retryable refusal that lists the candidates."""
    names = tuple(profile_names())
    changes = {name: repair_value(Field(name.replace("_", "-"), allowed=names), value, DICTIONARY, ctx.notes)
               for name in ("tui", "expect_tui") if (value := getattr(options, name)) is not None}
    return replace(options, **changes)


def build(ctx: Context, requested: str, options: Options, external: bool = False) -> Target:
    """Resolve `requested` and return its Target; with `--raw-fallback`, keep a target that herdr no longer detects
    (only by exact pane id) or that has no profile, for tier 3."""
    options = repaired_options(ctx, options)
    try:
        found = resolve(ctx, requested, options.expect_tui, external)
    except FleetError as error:
        if options.raw_fallback and error.code in ("target_missing", "no_agents_found") and PANE_ID.match(requested):
            return Target(ctx, requested, Found(requested, "", ""), replace(options, undetected="target_missing"))
        raise
    if profile_for(found.kind, options.tui) is not None:
        return Target(ctx, requested, found, options)
    if not options.raw_fallback:
        raise refuse("no_profile", f"no TUI profile for {options.tui or found.kind!r}; cannot prove the input empty "
                                   "(fail closed)", subject=requested)
    return Target(ctx, requested, found, replace(options, undetected="no_profile"))


def profile_names() -> list[str]:
    """Return the names of the profiles, the values `--tui` takes."""
    return list(load_profiles())
