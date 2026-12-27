"""The closed lists of the suite, read from one data file.

Satisfies R-FMT-026 (kinds), R-FMT-020 (reserved names), R-FMT-034 (address types), R-OUT-008 (error
codes), R-OUT-003 (outcomes), R-OUT-011 (note codes).
"""

from __future__ import annotations

from .assets import load_asset

_LISTS = load_asset("closed-lists.yaml")

ALL = {name: tuple(values) for name, values in _LISTS.items()}
RESERVED_NAMES = frozenset(ALL["reserved_names"])
ADDRESS_TYPES = frozenset(ALL["address_types"])
ERROR_CODES = frozenset(ALL["error_codes"])
OUTCOMES = frozenset(ALL["outcomes"])
NOTE_CODES = frozenset(ALL["note_codes"])
