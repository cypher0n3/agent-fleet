"""The closed lists of the suite, read from one data file.

Satisfies R-LIB-024 (the closed lists that code and documents both read: file kinds, reserved names, agent types,
outcomes, note codes, repair steps, reference types, and meter error codes).
"""

from __future__ import annotations

from .assets import load_asset

ALL = {name: tuple(values) for name, values in load_asset("closed-lists.yaml").items()}
KINDS = frozenset(ALL["kinds"])
RESERVED_NAMES = frozenset(ALL["reserved_names"])
AGENT_TYPES = frozenset(ALL["agent_types"])
OUTCOMES = frozenset(ALL["outcomes"])
NOTE_CODES = frozenset(ALL["note_codes"])
REPAIR_STEPS = frozenset(ALL["repair_steps"])
REF_TYPES = frozenset(ALL["ref_types"])
METER_ERROR_CODES = frozenset(ALL["meter_error_codes"])
