"""The wake log, kind agent-fleet-wake-log (docs/specs/fleet-monitor.md, Daemon and Policy).

`entries` are newest last. A skip or error entry holds `reason` and `remedy`. A remedy's display text is made
from its code and never stored. `warnings[].code` includes `watch_miss`, `watch_drop`, `seat_ended_early`,
`tail_unreadable`, `hang_batched`, `compacting_unverified`, `heartbeat_stale`, `pool_low`, `seat_name_unrestored`,
`malformed_tags`, `duty_missed`, `degraded`, and `reload_pending`; `degraded` carries the component as `subject`
and the condition as `message`.
"""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from .common import Instant, Record, Text


class ReasonDetail(Record):
    state: Text | None = None
    cause: Text | None = None
    why: Text | None = None
    path: Text | None = None
    exit_code: int | None = None
    send_outcome: Text | None = None
    workspace: Text | None = None


class SkipReason(Record):
    code: Text
    subject: Text | None = None
    detail: ReasonDetail | None = None


class Remedy(Record):
    code: Literal["rename_pane", "restart_agent", "update_captain_name", "trust_agent", "fix_policy"]
    command: list[Text] | None = None


class WakeReason(Record):
    code: Text
    subject: Text | None = None


class WakeWarning(Record):
    code: Text
    subject: Text | None = None
    count: int | None = None
    limit: int | None = None
    age_seconds: int | None = None
    message: Text | None = None


class Alarm(Record):
    code: Literal["under_dispatch"]
    message: Text | None = None


class Entry(Record):
    at: Instant
    captain: Text
    decision: Literal["wake", "skip", "error"]
    result: Text
    reason: SkipReason | None = None
    remedy: Remedy | None = None
    reasons: list[WakeReason] | None = None
    warnings: list[WakeWarning] | None = None
    alarm: Alarm | None = None


class WakeLogFile(Record):
    """The whole file."""

    schema_: Literal[1] = Field(alias="schema")
    kind: Literal["agent-fleet-wake-log"]
    entries: list[Entry]
