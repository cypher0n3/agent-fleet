"""Refusals of the task tool, built in one place.

Satisfies R-OUT-008 (an error record with a closed code, a subject, candidates, and remedies), R-OUT-009 (a
remedy is a record apart from the reason), and the owner ruling OQ-05 (a refusal caused by bad input is
retryable and names the remedy; only integrity failures and conditions the operator must clear are not).
"""

from __future__ import annotations

from agent_fleet_lib.errors import FleetError


def refuse(code: str, message: str, subject: object = None, remedies: list[dict] | None = None,
           candidates: list | None = None, **details: object) -> FleetError:
    """Return the error of a refused command; the error table says whether a corrected call can succeed."""
    return FleetError(code, message, subject, remedies, candidates, **details)
