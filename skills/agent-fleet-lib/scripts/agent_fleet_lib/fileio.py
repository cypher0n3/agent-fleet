"""Atomic file writes.

Satisfies R-FMT-024 (a write replaces the whole file or nothing), and the principle that a crash
never loses the user's work.
"""

from __future__ import annotations

import contextlib
import os
import secrets
import stat
import time
from pathlib import Path

from .errors import FleetError


def read_text(path: Path) -> str:
    """Return the UTF-8 text of path, or raise `file_missing` or `file_unreadable` naming it."""
    try:
        return path.read_bytes().decode("utf-8-sig")
    except FileNotFoundError as error:
        raise FleetError("file_missing", f"{path} does not exist", subject=str(path)) from error
    except (OSError, UnicodeDecodeError) as error:
        raise FleetError("file_unreadable", f"{path} cannot be read: {error}", subject=str(path)) from error


def temporary_pattern(target: Path) -> str:
    """Return the glob of the temporary files `write_text_atomic` makes beside target."""
    return f".{target.name}.*.tmp"


def remove_stale_temporaries(target: Path, older_than: float = 30.0) -> None:
    """Remove the temporary files a dead writer left beside target, once they are `older_than` seconds old.

    A younger one may be a writer that is still working, so it stays. The caller holds the target's lock.
    """
    cutoff = time.time() - older_than
    for stale in target.parent.glob(temporary_pattern(target)):
        with contextlib.suppress(FileNotFoundError):
            if stale.stat().st_mtime < cutoff:
                stale.unlink()


def write_text_atomic(path: Path, text: str, mode: int | None = None) -> None:
    """Replace the file path names with text in one rename, so a crash leaves the old file or the new one.

    The temporary file is written beside the file the path resolves to, so a symbolic link stays a link and
    its target changes. It is synced, given `mode` or else the permissions of the file it replaces, renamed
    over the target, and the directory is synced. A failed write leaves the old file and removes the
    temporary file. The temporary name is unique to each call, by process and a random token (R-IMPL-003).
    """
    target = Path(path).resolve()
    temporary = target.with_name(f".{target.name}.{os.getpid()}-{secrets.token_hex(4)}.tmp")
    try:
        with open(temporary, "w", encoding="utf-8", newline="") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        if mode is None and target.exists():
            mode = stat.S_IMODE(target.stat().st_mode)
        if mode is not None:
            os.chmod(temporary, mode)
        os.replace(temporary, target)
        descriptor = os.open(target.parent, os.O_RDONLY)
        try:
            os.fsync(descriptor)
        finally:
            os.close(descriptor)
    finally:
        with contextlib.suppress(FileNotFoundError):
            temporary.unlink()
