"""The shared exit-code table, loaded and checked.

Satisfies R-STATE-036 (one meaning per code across the suite; owner ruling OQ-06: one table coded by reason,
not by tool), R-OUT-015 (published as data, each row with its reason, meaning, and remedy), R-STATE-017.
"""

from __future__ import annotations

from .assets import load_asset

FIXED = {0: "success", 1: "general_error", 2: "usage_error", 130: "interrupted", 143: "terminated"}
REASONS = ("refused_retryable", "old_format", "lock_held", "missing_skill", "target_not_ready", "budget_refused",
           "integrity_failure", "approval_required")
FIELDS = ("code", "reason", "meaning", "remedy")


def validate(table: dict) -> dict[str, int]:
    """Check a table and return every code by reason; raise ValueError naming the first defect.

    Each row has a code from 0 to 255, a reason, a meaning, and a remedy; the fixed codes carry their fixed
    reasons; the reasons of OQ-06 are all present; no code or reason is repeated.
    """
    found: dict[str, int] = {}
    for row in table["codes"]:
        if set(row) != set(FIELDS):
            raise ValueError(f"a row holds {', '.join(FIELDS)}: {row}")
        code, reason = row["code"], row["reason"]
        if not isinstance(code, int) or not 0 <= code <= 255:
            raise ValueError(f"{reason}: {code!r} is not an exit status")
        if reason in found or code in found.values():
            raise ValueError(f"{reason} = {code} repeats a reason or a code")
        if code in FIXED and FIXED[code] != reason:
            raise ValueError(f"code {code} must be {FIXED[code]}")
        found[reason] = code
    missing = [reason for reason in (*FIXED.values(), *REASONS) if reason not in found]
    if missing:
        raise ValueError(f"the table lacks {', '.join(missing)}")
    return found


TABLE = load_asset("exit-codes.yaml")
CODES = validate(TABLE)
