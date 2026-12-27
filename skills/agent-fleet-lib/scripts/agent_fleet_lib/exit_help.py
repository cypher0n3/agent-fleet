"""The shared `help exit-codes [code|name]` lookup that every tool can expose.

Satisfies R-OUT-015 (the exit codes are data that code and documents read), R-STATE-036 (owner ruling OQ-06).
"""

from __future__ import annotations

from .errors import FleetError
from .exit_codes import TABLE


def lookup(query: str | None = None) -> list[dict]:
    """Return the table rows that match `query`: a code such as `10`, a reason such as `old_format`, or all rows."""
    rows = TABLE["codes"]
    if query is None:
        return [dict(row) for row in rows]
    wanted = query.strip().lower().replace("-", "_")
    found = [dict(row) for row in rows if wanted in (str(row["code"]), row["reason"])]
    if not found:
        raise FleetError("input_unrecognized", f"{query!r} is not an exit code or reason", subject=query,
                         candidates=[f"{row['code']} {row['reason']}" for row in rows], steps_tried=["case_fold"])
    return found


def help_document(query: str | None = None) -> dict:
    """Return the output document of `help exit-codes [code|name]`."""
    return {"exit_codes": lookup(query)}
