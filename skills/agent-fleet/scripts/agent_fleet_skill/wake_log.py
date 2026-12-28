"""The wake log: one entry for each captain assessment, rotated at a limit and renamed when it will not parse.

Satisfies R-FMT-005, R-FMT-006 and R-OUT-009 (an entry of `at`, `captain`, `decision`, `result`, and the optional
`reason`, `remedy`, `reasons`, `warnings`, `alarm` and `send` records, codes from the closed lists of
docs/specs/state-machines-agent-fleet.md#skip-codes and #wake-log-warnings-and-alarms), R-FMT-024 (the file is
checked against its schema), and the daemon's rule that an unparsable log is renamed `wake_log.bad-<compact>.yaml`
and a new one begun, never deleted.
"""

from __future__ import annotations

from pathlib import Path

from agent_fleet_lib import envelope, file_kinds, records, time_forms
from agent_fleet_lib.errors import FleetError
from agent_fleet_lib.locked_file import locked
from agent_fleet_lib.schema_lite import load_schema

from . import state_paths

KIND = "agent-fleet-wake-log"
SCHEMA = load_schema(file_kinds.schema_file(KIND))
NAME = "wake_log.yaml"
ROTATED = "wake_log.1.yaml"
DEFAULT_MAX_ENTRIES = 2000


def log_file(folder: Path) -> Path:
    """Return the wake log's path in the state folder."""
    return folder / NAME


def _set_aside(real: Path, moment: str, notes: list[dict]) -> None:
    stamp = time_forms.compact_local(time_forms.parse(moment))
    target = real.with_name(f"wake_log.bad-{stamp}.yaml")
    number = 1
    while target.exists():
        number += 1
        target = real.with_name(f"wake_log.bad-{stamp}-{number}.yaml")
    real.rename(target)
    notes.append(records.note("repaired", file=str(real), new=target.name, step="renamed_unparsable"))


def append(folder: Path, entry: dict, max_entries: int = DEFAULT_MAX_ENTRIES, notes: list[dict] | None = None) -> None:
    """Add one entry under the file's lock.

    A log that does not parse is renamed aside and a new one begun; a full log is moved to `wake_log.1.yaml`
    (replacing the one before it) first. An entry that fails the schema changes nothing and is refused.
    """
    found = [] if notes is None else notes
    path = log_file(folder)
    state_paths.ensure_folder(path, found)
    with locked(path) as real:
        if real.exists():
            try:
                body = envelope.load(real, SCHEMA, found)
            except FleetError as error:
                if error.code not in ("file_invalid", "input_unrecognized"):
                    raise
                _set_aside(real, entry["at"], found)
            else:
                if len(body["entries"]) >= max_entries:
                    real.replace(real.with_name(ROTATED))

        envelope.update(real, SCHEMA, lambda body: body["entries"].append(entry), lambda: {"entries": []}, found)
