"""The closed lists of the suite, read from two data files.

Satisfies R-FMT-026 (kinds), R-FMT-020 (reserved names), R-FMT-034 (built-in types), R-OUT-008 (error
codes, each with its exit reason and whether a corrected call can succeed), R-OUT-003 (outcomes),
R-OUT-011 (note codes and repair steps).
"""

from __future__ import annotations

from .assets import load_asset

_LISTS = load_asset("closed-lists.yaml")
ERROR_TABLE = {entry["code"]: entry for entry in load_asset("error-codes.yaml")["codes"]}

ALL = {name: tuple(values) for name, values in _LISTS.items()}
ALL["error_codes"] = tuple(ERROR_TABLE)
RESERVED_NAMES = frozenset(ALL["reserved_names"])
BUILTIN_TYPES = frozenset(ALL["builtin_types"])
ERROR_CODES = frozenset(ALL["error_codes"])
OUTCOMES = frozenset(ALL["outcomes"])
NOTE_CODES = frozenset(ALL["note_codes"])
REPAIR_STEPS = frozenset(ALL["repair_steps"])
