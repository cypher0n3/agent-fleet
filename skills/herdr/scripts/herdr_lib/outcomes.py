"""The result of a send attempt: its reason, its outcome, and the report fields every caller reads.

Satisfies R-STATE-016 to R-STATE-020 (one outcome from a closed list, a closed list of refusal reasons, each with
its outcome, whether a corrected or later call can succeed, and whether the caller must stop), R-STATE-017 (one
exit reason for each reason, from the shared table), R-OUT-012 (outcomes are codes), R-OUT-013 (no caller matches
a message to decide), R-OUT-022 and owner ruling OQ-05 (a refusal caused by bad input is retryable and carries
its remedy). The machine `SEND_OUTCOME` is built in `agent_fleet_lib.machine_tables`; this module is its home.

A refusal is a `FleetError` whose code is a reason of `closed-lists.yaml`; `error-codes.yaml` says whether a
corrected call can succeed and which exit reason it takes, so the table below holds only what they do not.
"""

from __future__ import annotations

from agent_fleet_lib.closed_lists import ALL, ERROR_TABLE
from agent_fleet_lib.errors import FleetError, remedy
from agent_fleet_lib.machine_tables import SEND_OUTCOME

# reason: (outcome, stop). `stop` says the same call can never succeed, so the caller must stop and report.
REASONS: dict[str, tuple[str, bool]] = {
    "typed_text": ("refused_retryable", False),
    "unrecognized_chrome": ("refused_retryable", False),
    "no_input_frame": ("refused_retryable", False),
    "no_prompt_row": ("refused_retryable", False),
    "state_changed": ("refused_retryable", False),
    "unsafe_submit": ("refused_retryable", False),
    "raw_unsafe": ("refused_retryable", False),
    "claimed_elsewhere": ("refused_retryable", False),
    "recheck": ("refused_retryable", False),
    "blocked": ("refused_retryable", False),
    "not_ready": ("refused_retryable", False),
    "working": ("refused_retryable", False),
    "unknown_state": ("refused_retryable", False),
    "not_interactive_ready": ("refused_retryable", False),
    "no_profile": ("refused_permanent", True),
    "missing_field": ("refused_retryable", False),
    "target_missing": ("target_missing", False),
    "no_agents_found": ("target_missing", False),
    "own_pane": ("target_invalid", True),
    "wrong_kind": ("target_invalid", True),
    "ambiguous_target": ("target_invalid", True),
    "agent_owned_run_target": ("target_invalid", True),
    "target_error": ("target_invalid", True),
    "send_failed_after_typing": ("uncertain", False),
    "not_in_herdr": ("not_in_herdr", True),
    "herdr_error": ("herdr_error", False),
    "invalid_input": ("invalid_input", True),
    "missing_header_part": ("invalid_input", True),
    "unreadable_file": ("invalid_input", True),
    "external_caller_misuse": ("usage_error", True),
    "reserved_sender": ("usage_error", True),
    "no_header_not_slash_command": ("usage_error", True),
    "header_lookalike": ("usage_error", True),
}

# What the caller does next, for each reason. A person reads it; no program matches it (R-OUT-013).
NEXT_STEP: dict[str, str] = {
    "typed_text": "someone has unsubmitted text in the input box; never clear or submit it, retry later",
    "unrecognized_chrome": "the prompt row is empty but the profile does not know a line below it; retry with "
                           "--tui KIND, then --raw-fallback",
    "no_input_frame": "no input box is visible (loading, scrolled, or a dialog); read the pane, then retry",
    "no_prompt_row": "no prompt row is visible (loading, scrolled, or a dialog); read the pane, then retry",
    "state_changed": "the target changed state during the checks; retry",
    "unsafe_submit": "queued input owns Enter; wait for it to drain and never press send-now",
    "raw_unsafe": "the raw fallback saw a busy or dialog sign on the screen; read the pane, then retry later",
    "claimed_elsewhere": "another caller is sending this message now; check pending list for the result",
    "recheck": "a send just happened; check again",
    "blocked": "a dialog is open; answer it only with the user's approval, then retry",
    "not_ready": "the target cannot take input now; retry later",
    "working": "the target is working and --disable-working is set; retry later or drop the switch",
    "unknown_state": "herdr cannot classify the target's state; read the pane before retrying",
    "not_interactive_ready": "herdr says the target is not ready for input; retry later",
    "no_profile": "no TUI profile matches this target; pass --tui KIND",
    "missing_field": "herdr returned incomplete agent data; check the herdr version, then retry",
    "target_missing": "no agent has that name or pane id; check herdr agent list",
    "no_agents_found": "herdr lists no agents; check that the server runs, then retry",
    "own_pane": "an agent cannot send to its own pane; name another target",
    "wrong_kind": "the target is not of the expected kind; name the right target",
    "ambiguous_target": "the name matches several agents; use a pane id or NAME@FLEET",
    "agent_owned_run_target": "an agent owns this pane; use prompt, not run",
    "target_error": "check the target name or pane id with herdr agent list",
    "send_failed_after_typing": "herdr may have typed the text; read the pane before sending again",
    "not_in_herdr": "run inside a herdr pane, or pass --external-caller with --from",
    "herdr_error": "herdr failed; check that the server runs, then retry",
    "invalid_input": "fix the message text or file and send again",
    "missing_header_part": "pass --from NAME@FLEET, or run inside a configured agent's folder",
    "unreadable_file": "fix the --file path and send again",
    "external_caller_misuse": "pass --external-caller only outside a herdr pane, with --from",
    "reserved_sender": "pick another sender name; operator names and fleet-monitor are reserved",
    "no_header_not_slash_command": "--no-header takes one slash command line, such as /name builder",
    "header_lookalike": "a later line starts like a message header; reword it, or send one line",
}


def refuse(reason: str, detail: str, subject: object = None, **details: object) -> FleetError:
    """Return the refusal for `reason`: an error record that carries the reason as its code and the next step."""
    if reason not in REASONS:
        raise ValueError(f"{reason!r} is not a refusal reason")
    return FleetError(reason, detail, subject=subject, remedies=[remedy(NEXT_STEP[reason])], **details)


def is_refusal(error: FleetError) -> bool:
    """Return whether the error is one of the send reasons, as opposed to a failure of the shared library."""
    return error.code in REASONS


def outcome_of(reason: str) -> str:
    """Return the outcome a reason ends in, after the machine allows it from `attempt`."""
    outcome = REASONS[reason][0]
    SEND_OUTCOME.check("attempt", outcome, subject=reason)
    return outcome


def fields_of(reason: str) -> dict:
    """Return the report fields of a reason: `outcome`, `reason`, `retryable`, `stop`, and `exit_code`."""
    error = FleetError(reason, "")
    return {"outcome": outcome_of(reason), "reason": reason, "retryable": ERROR_TABLE[reason]["retryable"],
            "stop": REASONS[reason][1], "exit_code": error.exit_code}


def settled_fields(outcome: str, code: str | None = None) -> dict:
    """Return the report fields of an outcome with no refusal reason: `sent` and `queued` (exit 0), or `message_dead`
    (its own error code, which a resend can clear)."""
    SEND_OUTCOME.check("attempt", outcome)
    error = FleetError(code, "") if code else None
    return {"outcome": outcome, "retryable": error.retryable if error else False, "stop": False,
            "exit_code": error.exit_code if error else 0}


def check_closed_lists() -> None:
    """Raise ValueError when the reasons here and the closed list differ, or an outcome is outside its list."""
    if set(REASONS) != set(ALL["send_reasons"]):
        raise ValueError("the reasons of outcomes.REASONS and the closed list send_reasons differ")
    unknown = {outcome for outcome, _ in REASONS.values()} - set(ALL["send_outcomes"])
    if unknown or set(NEXT_STEP) != set(REASONS):
        raise ValueError(f"outcomes {sorted(unknown)} or the next steps do not match the reasons")
