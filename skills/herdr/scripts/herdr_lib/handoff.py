"""Handing a kept message to the pane's background deliverer: one deliverer per pane, and its YAML log.

Satisfies R-STATE-014 (the deliverer machine `DELIVERER`: idle until a hand-off, running until nothing waits),
R-STATE-016 (the outcome `queued` when a deliverer takes a refused message), R-FMT-004 and R-FMT-024 (the log is a
checked YAML file of kind `agent-fleet-deliverer-log`), R-OUT-018 (one record for each event of the closed list
`deliverer_events`), R-OUT-013 (a person reads the log; no tool reads a value from it), R-IMPL-003 (a log failure
never stops delivery). The running deliverer holds an exclusive lock on the pane's `deliverer-<pane>.lock` for as
long as it runs; the operating system drops it when the process ends, so a crashed deliverer leaves no stale lock.
"""

from __future__ import annotations

import fcntl
import os
import sys
from pathlib import Path

from agent_fleet_lib import envelope, schema_lite
from agent_fleet_lib.errors import FleetError
from agent_fleet_lib.repair_copy import RepairCopy

from .context import Context
from .pending import Store
from .stamps import instant, seconds_of

LOG_NAME = "deliverer.yaml"
LOG_ROTATE = 500
LOG_KEEP_DAYS = 7
SCHEMA_PATH = Path(__file__).resolve().parents[2] / "assets" / "deliverer-log-schema.yaml"


def log_path(store: Store) -> Path:
    """Return the one deliverer log, `deliverer.yaml` in the send state folder; each record names its pane."""
    return store.root / LOG_NAME


def log(ctx: Context, store: Store, event: str, **detail: object) -> None:
    """Append one record to the pane's log; a failure to log goes to standard error and never stops delivery."""
    path = log_path(store)
    record = {"at": instant(ctx.clock()), "pane": store.pane, "event": event, "detail": detail}
    try:
        store.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        schema = schema_lite.load_schema(SCHEMA_PATH)
        envelope.update(path, schema, lambda body: _append(body, record, ctx.clock()),
                        create=lambda: {"records": []}, copying=RepairCopy("herdr"))
    except (FleetError, OSError) as error:
        sys.stderr.write(f"herdr deliverer log failed: {error}\n")


def _append(body: dict, record: dict, now: float) -> None:
    """Add a record, dropping records past the rotation size when they are older than the keep time."""
    records = body["records"]
    records.append(record)
    if len(records) > LOG_ROTATE:
        body["records"] = [item for item in records[-LOG_ROTATE:]
                           if now - seconds_of(item["at"]) <= LOG_KEEP_DAYS * 86400] or [record]


class PaneLock:
    """The pane's deliverer lock, held by the one running deliverer."""

    def __init__(self, store: Store) -> None:
        self.path = store.lock_file()
        self.descriptor: int | None = None

    def acquire(self) -> bool:
        """Take the lock without blocking; False when another deliverer holds it."""
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        descriptor = os.open(self.path, os.O_WRONLY | os.O_CREAT, 0o600)
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            os.close(descriptor)
            return False
        self.descriptor = descriptor
        return True

    def release(self) -> None:
        """Drop the lock."""
        if self.descriptor is not None:
            fcntl.flock(self.descriptor, fcntl.LOCK_UN)
            os.close(self.descriptor)
            self.descriptor = None


def running(store: Store) -> bool:
    """Return whether a deliverer holds the pane's lock now."""
    lock = PaneLock(store)
    if not lock.acquire():
        return True
    lock.release()
    return False


def start(ctx: Context, store: Store) -> str:
    """Start the pane's deliverer unless one runs; return `running` or `started`. Raises OSError."""
    if running(store):
        return "running"
    ctx.spawn([*ctx.interpreter(), "deliver", store.pane], store.lock_file().with_suffix(".err"))
    log(ctx, store, "started")
    return "started"
