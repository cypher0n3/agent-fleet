"""The event log: an append-only YAML file, written only here, and read back by no tool.

Satisfies R-FMT-002 (each entry is `at`, `event`, `subject`, `actor`, `data`, and an optional `detail`, in that order),
R-FMT-004 (an event name is accepted only from the closed list, and its `data` keys are checked against the entry
of the `event_names` list of closed-lists.yaml), R-FMT-030 (`note` events carry only their `detail`), R-STATE-026
(nothing here reads a value back to decide anything; the log is history), R-FLEET-031 (the file is checked after every append, and a
failed check leaves the previous content), and docs/specs/agent-fleet.md#state (the log is renamed to a
timestamped file when it holds `quartermaster.event_log.max_entries` entries, default 2000, and rotations beyond
`backups.keep`, default 10, are deleted; no entry is carried forward).
The detail is one printable line: each run of line breaks becomes ` / ` with a `folded_breaks` note, and an empty
detail or any other non-printable character is refused (docs/specs/cli-tolerance.md#single-line-text).
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from agent_fleet_lib import envelope, file_kinds, fleet_config, records, time_forms, yaml_subset
from agent_fleet_lib.errors import FleetError
from agent_fleet_lib.locked_file import locked
from agent_fleet_lib.schema_lite import load_schema

from . import event_names, state_paths

KIND = "agent-fleet-event-log"
SCHEMA = load_schema(file_kinds.schema_file(KIND))
DEFAULT_MAX_ENTRIES = 2000
DEFAULT_KEEP = 10
ROTATED = "event_log-{stamp}.yaml"
_BREAKS = re.compile(r"[ \t]*[\r\n]+[ \t\r\n]*")


@dataclass(frozen=True)
class Limits:
    """How long the log grows before it rotates, and how many rotated files stay."""

    max_entries: int = DEFAULT_MAX_ENTRIES
    keep: int = DEFAULT_KEEP


def _positive(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 1


def limits_from_policy(environ: Mapping[str, str], fleet: str, notes: list[dict]) -> Limits:
    """Return the limits of the fleet's policy file, each default where the policy holds none or a bad value.

    The policy tool validates the policy; this reads two keys only and never refuses a call over them, and a value
    it cannot use is reported as a `defaulted` note.
    """
    path = fleet_config.config_folder(environ) / "fleets" / fleet / "policy.yaml"
    try:
        policy = yaml_subset.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    except (OSError, UnicodeDecodeError, yaml_subset.YamlError):
        policy = None
    if not isinstance(policy, dict):
        notes.append(records.note("defaulted", file=str(path)))
        return Limits()
    found = []
    for default, keys in ((DEFAULT_MAX_ENTRIES, ("quartermaster", "event_log", "max_entries")),
                          (DEFAULT_KEEP, ("backups", "keep"))):
        value: object = policy
        for key in keys:
            value = value.get(key) if isinstance(value, dict) else None
        if value is not None and not _positive(value):
            notes.append(records.note("defaulted", switch=".".join(keys), new=default))
        found.append(value if _positive(value) else default)
    return Limits(*found)


def single_line(text: str, switch: str, notes: list[dict]) -> str:
    """Return text as one printable line: line breaks folded to ` / ` (noted), an empty or odd text refused."""
    folded = _BREAKS.sub(" / ", text.strip(" \t\r\n"))
    if folded != text:
        notes.append(records.note("folded_breaks", switch=switch, old=text, new=folded))
    if not folded or not folded.isprintable():
        raise FleetError("validation_failed", f"{switch} must be one line of printable text", subject=switch)
    return folded


def make_entry(at: str, event: str, subject: str, actor: str | None, data: dict, detail: str | None) -> dict:
    """Return one log entry after the name, the data, and the single-line fields are checked."""
    event_names.check_data(event, data)
    if not subject.isprintable():
        raise FleetError("validation_failed", "the subject must be printable text", subject="subject")
    entry = {"at": at, "event": event, "subject": subject, "actor": actor, "data": data}
    if detail is not None:
        entry["detail"] = detail
    elif event == "note":
        raise FleetError("validation_failed", "a note event is only its detail, so the detail is required",
                         subject="detail")
    return entry


def check_events(events: list, path: Path) -> None:
    """Raise `file_invalid` when a stored entry names an event outside the list or holds data it does not allow."""
    for number, entry in enumerate(events, 1):
        try:
            event_names.check_data(entry["event"], entry["data"])
        except FleetError as error:
            raise FleetError("file_invalid", f"{path} entry {number}: {error.message}", subject=str(path),
                             entry=number) from error


def _rotate(real: Path, at: str, keep: int) -> None:
    stamp = time_forms.compact_local(time_forms.parse(at))
    taken = {item.name for item in real.parent.glob(ROTATED.format(stamp="*"))}
    name = ROTATED.format(stamp=stamp)
    number = 1
    while name in taken:
        number += 1
        name = ROTATED.format(stamp=f"{stamp}-{number}")
    real.rename(real.with_name(name))
    old = sorted(real.parent.glob(ROTATED.format(stamp="*")))
    for stale in old[:max(0, len(old) - keep)]:
        stale.unlink()


def append(path: Path, entry: dict, limits: Limits, notes: list[dict]) -> None:
    """Add one entry under the file's lock, rotating a full log first; a failed check changes nothing."""
    state_paths.ensure_folder(path, notes)
    with locked(path) as real:
        if real.exists():
            body = envelope.load(real, SCHEMA, notes)
            check_events(body["events"], real)
            if len(body["events"]) >= limits.max_entries:
                _rotate(real, entry["at"], limits.keep)

        def add(body: dict) -> None:
            body["events"].append(entry)
            check_events(body["events"], real)

        envelope.update(real, SCHEMA, add, lambda: {"events": []}, notes)


def record(environ: Mapping[str, str], fleet: str, moment: datetime, entry: tuple[str, str, str | None],
           data: dict, detail: str | None = None, notes: list[dict] | None = None) -> dict:
    """Append one event to the fleet's log, the one call every tool that writes history makes; return the entry.

    `entry` is the event name, its subject, and the actor. The limits are the policy's, the file is
    `event_log.yaml` in the fleet's state folder, and a refused entry changes nothing.
    """
    found = [] if notes is None else notes
    event, subject, actor = entry
    made = make_entry(time_forms.format_instant(moment), event, subject, actor, data, detail)
    append(state_paths.event_log_file(environ, fleet), made, limits_from_policy(environ, fleet, found), found)
    return made
