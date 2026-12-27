"""Atomic file writes.

Satisfies R-FMT-024 (a write replaces the whole file or nothing), and the principle that a crash
never loses the user's work.
"""

from __future__ import annotations

import contextlib
import os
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


def write_text_atomic(path: Path, text: str) -> None:
    """Replace path with text in one rename; a failed write leaves the old file and removes the temporary file."""
    temporary = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    try:
        with open(temporary, "w", encoding="utf-8") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        with contextlib.suppress(FileNotFoundError):
            temporary.unlink()
