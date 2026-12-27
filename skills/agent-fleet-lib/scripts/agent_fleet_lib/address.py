"""The stored address form `name@fleet` and the name rule, apart from the rest of identity.

Satisfies R-FMT-018 (one stored address form). `identity` re-exports these; `schema_lite` reads them from here so
that file repair and identity records can use each other.
"""

from __future__ import annotations

import re

from .errors import FleetError

NAME_PATTERN = re.compile(r"[a-z][a-z0-9_-]{0,31}")


def check_name(name: object, what: str = "name") -> str:
    """Return `name` when it is a valid agent, fleet, or lane name; else raise `identity_invalid`."""
    if not isinstance(name, str) or not NAME_PATTERN.fullmatch(name):
        raise FleetError("identity_invalid", f"{what} {name!r} must match {NAME_PATTERN.pattern}", subject=name)
    return name


def format_address(name: str, fleet: str) -> str:
    """Return `name@fleet` after checking both parts."""
    return f"{check_name(name)}@{check_name(fleet, 'fleet')}"


def parse_address(text: str) -> tuple[str, str]:
    """Split a stored or typed `name@fleet` into its name and fleet."""
    name, separator, fleet = text.partition("@")
    if not separator:
        raise FleetError("identity_invalid", f"{text!r} is not a name@fleet address", subject=text)
    return check_name(name), check_name(fleet, "fleet")
