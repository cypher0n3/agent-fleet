"""Whether a duty wake carries a flag needing action, read from the duties' own result files.

Satisfies docs/specs/agent-fleet.md#acknowledging-wakes (a duty wake is flagged when a duty result it carries reports a
flag, or a due result is missing or stale; the daemon reads the flags from the result files' own fields, never from the
quartermaster's claim, and fails open toward flagged) and docs/specs/agent-fleet.md#fleet-monitor-daemon (a result
file older than the duty's `max_age_minutes` is a missed run).

Result shapes: a budget check-in has `pools`, a list whose entries carry a `flags` list and, when flagged, `flag`; a
hygiene count has repository entries with `over_cap`. The spec names no container key for the repository entries, so
every list of mappings at the top of the file is read for `over_cap`.

The hang-watch evidence is the tick's wake-log entries: a `stall_likely` or `blocked` reason, or a `watch_miss` or
`hang_batched` warning.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

from agent_fleet_lib import yaml_subset

HANG_REASONS = ("stall_likely", "blocked")
HANG_WARNINGS = ("watch_miss", "hang_batched")


@dataclass(frozen=True)
class Duty:
    """One scheduled duty: its name, result file, and the age past which the file is stale."""

    name: str
    result_file: Path
    max_age_minutes: int


def missed(duty: Duty, now: datetime) -> bool:
    """Return True when the duty's result file is absent or older than its `max_age_minutes`."""
    try:
        written = datetime.fromtimestamp(duty.result_file.stat().st_mtime, timezone.utc)
    except OSError:
        return True
    return now - written > timedelta(minutes=duty.max_age_minutes)


def _pool_flagged(pool: object) -> bool:
    if not isinstance(pool, dict):
        return True
    flags = pool.get("flags", [])
    return bool(pool.get("flag")) or not isinstance(flags, list) or bool(flags)


def _repo_flagged(entry: object) -> bool:
    return isinstance(entry, dict) and "over_cap" in entry and entry["over_cap"] is not False


def result_flagged(path: Path) -> bool:
    """Return True when the result file reports a flag; an unreadable or malformed file counts as flagged."""
    try:
        document = yaml_subset.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, yaml_subset.YamlError):
        return True
    if not isinstance(document, dict):
        return True
    pools = document.get("pools", [])
    if not isinstance(pools, list) or any(_pool_flagged(pool) for pool in pools):
        return True
    return any(_repo_flagged(entry) for value in document.values() if isinstance(value, list) for entry in value)


def hang_flagged(entries: Iterable[dict]) -> bool:
    """Return True when a wake-log entry of the tick shows a stalled or missing captain."""
    return any(
        any(reason.get("code") in HANG_REASONS for reason in entry.get("reasons", []))
        or any(warning.get("code") in HANG_WARNINGS for warning in entry.get("warnings", []))
        for entry in entries)


def flagged(duties: Iterable[Duty], now: datetime, entries: Iterable[dict]) -> bool:
    """Return True when any duty result is flagged, missed or stale, or the tick's entries show a hang."""
    return hang_flagged(entries) or any(missed(duty, now) or result_flagged(duty.result_file) for duty in duties)
