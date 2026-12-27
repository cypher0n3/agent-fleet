"""One lock per file, held across a read-modify-write.

Satisfies R-STATE-001 to R-STATE-004 for the lock machine (`machine_tables.LOCK`; this module uses its
`free` and `held` states) and the error `lock_timeout`.
"""

from __future__ import annotations

import contextlib
import fcntl
import os
import threading
import time
from collections.abc import Iterator
from pathlib import Path

from .errors import FleetError
from .fileio import remove_stale_temporaries

POLL_SECONDS = 0.05


def lock_path(path: Path) -> Path:
    """Return the lock file for path, beside the file path resolves to."""
    real = Path(path).resolve()
    return real.with_name(real.name + ".lock")


_HELD: dict[tuple[Path, int], int] = {}  # (resolved path, thread) to the depth of that thread's holds
_HELD_GUARD = threading.Lock()


@contextlib.contextmanager
def locked(path: Path, timeout: float = 30.0) -> Iterator[Path]:
    """Hold the exclusive lock for path while the block runs; yield the resolved path.

    The lock is re-entrant within a thread: a block that already holds the lock for the same resolved path
    and takes it again goes straight in, so a handler that holds the lock can call `envelope.save`. The
    operating system drops the lock when the holder ends, so no stale lock exists. Temporary files a
    dead writer left beside the file, older than `timeout`, are removed once the lock is held. A caller that
    cannot take the lock within `timeout` seconds gets `lock_timeout` and nothing changes.
    """
    real = Path(path).resolve()
    key = (real, threading.get_ident())
    with _HELD_GUARD:
        nested = key in _HELD
        if nested:
            _HELD[key] += 1
    if nested:
        try:
            yield real
        finally:
            with _HELD_GUARD:
                _HELD[key] -= 1
        return
    with _flock(path, real, timeout):
        with _HELD_GUARD:
            _HELD[key] = 1
        try:
            yield real
        finally:
            with _HELD_GUARD:
                del _HELD[key]


@contextlib.contextmanager
def _flock(path: Path, real: Path, timeout: float) -> Iterator[None]:
    """Take the operating system lock on the sidecar file, waiting up to `timeout` seconds."""
    descriptor = os.open(lock_path(path), os.O_CREAT | os.O_RDWR, 0o666)
    try:
        deadline = time.monotonic() + timeout
        while True:
            try:
                fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError as error:
                if time.monotonic() >= deadline:
                    raise FleetError("lock_timeout", f"timed out waiting for the lock on {path}",
                                     subject=str(path)) from error
                time.sleep(POLL_SECONDS)
        remove_stale_temporaries(real, timeout)
        yield
    finally:
        os.close(descriptor)
