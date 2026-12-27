"""Closed vocabularies of the task file and the repair of a value that names one.

Satisfies R-STATE-053 (the task states), R-TODOS-057 as amended by the owner ruling OQ-05 (a value is mapped by case
and by a fixed alias dictionary, never by a guess at a misspelling), R-OUT-011 (each mapping is a note).
"""

from __future__ import annotations

from agent_fleet_lib import closed_lists, input_repair
from agent_fleet_lib.machine_tables import TASK

STATUSES = TASK.states
PRIORITIES = closed_lists.ALL["task_priorities"]
FILE_OPERATIONS = closed_lists.ALL["file_operations"]
TRACKER_TYPES = closed_lists.ALL["tracker_types"]
BUILT_IN_KINDS = closed_lists.ALL["ref_kinds"]

DOMAINS = {"status": ("task_status", STATUSES), "priority": ("task_priority", PRIORITIES),
           "operation": ("file_operation", FILE_OPERATIONS)}


def fold_named(name: str, value: object) -> str | None:
    """Return the choice of the vocabulary `name` (`status`, `priority`, or `operation`) that value names.

    A value is read by case, by separator, and by the alias dictionary of input repair, and never by a guess.
    """
    domain, choices = DOMAINS[name]
    key = input_repair.fold(str(value))
    if key in choices:
        return key
    return input_repair.DICTIONARY["values"][domain].get(key)
