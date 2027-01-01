"""The shared exit-code table, loaded and checked.

Satisfies R-LIB-024 (one meaning per code across the suite; one table coded by reason, not by tool).
"""

from __future__ import annotations

from .assets import load_asset

FIXED = {0: "success", 1: "general_error", 2: "usage_error", 130: "interrupted", 143: "terminated"}
REASONS = ("refused_retryable", "old_format", "lock_held", "missing_skill", "target_not_ready", "budget_refused",
           "integrity_failure", "approval_required")
FIELDS = ("code", "name", "meaning", "remedy")


def validate(table: dict) -> dict[str, int]:
    """Check a table and return every code by name; raise ValueError naming the first defect.

    Each row has exactly the fields `code`, `name`, `meaning`, `remedy`, a code from 0 to 255, and a name; the
    fixed codes carry their fixed names; every name of the suite is present; no code or name repeats.

    pre: isinstance(table, dict) and isinstance(table.get("codes"), list)
    pre: all(isinstance(row, dict) for row in table["codes"])
    post: len(set(__return__.values())) == len(__return__)
    raises: ValueError
    """
    found: dict[str, int] = {}
    for row in table["codes"]:
        if set(row) != set(FIELDS):
            raise ValueError(f"a row holds {', '.join(FIELDS)}: {row}")
        code, name = row["code"], row["name"]
        if not isinstance(code, int) or isinstance(code, bool) or not 0 <= code <= 255:
            raise ValueError(f"{name}: {code!r} is not an exit status")
        if name in found or code in found.values():
            raise ValueError(f"{name} = {code} repeats a name or a code")
        if code in FIXED and FIXED[code] != name:
            raise ValueError(f"code {code} must be {FIXED[code]}")
        found[name] = code
    missing = [name for name in (*FIXED.values(), *REASONS) if name not in found]
    if missing:
        raise ValueError(f"the table lacks {', '.join(missing)}")
    return found


TABLE = load_asset("exit-codes.yaml")
CODES = validate(TABLE)
