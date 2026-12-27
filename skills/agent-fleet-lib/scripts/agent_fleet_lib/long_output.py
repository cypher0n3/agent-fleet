"""Long output goes to a private per-user folder; files older than 30 days are deleted on each save.

Satisfies R-KEEP-004 (a private folder, 30-day pruning on each save, or `AGENT_TOOL_OUTPUT_DAYS`),
R-OUT-006 (the saved-output
record: path and number of lines), R-FMT-035 (the file name starts with the compact local time).
"""

from __future__ import annotations

import os
import stat
import tempfile
import time
from collections.abc import Mapping
from datetime import datetime
from pathlib import Path

from . import time_forms
from .errors import FleetError

LINE_LIMIT = 200
KEEP_DAYS = 30
FOLDER_NAME = "agent-fleet-output"
DAYS_VARIABLE = "AGENT_TOOL_OUTPUT_DAYS"


def private_folder(base: Path | None = None) -> Path:
    """Return the per-user output folder under `base` (default: the system temporary folder), creating it private.

    A folder of ours that is open to others is set back to 0700; one that is a link or is not ours is refused with
    `output_folder_unsafe`.
    """
    folder = (base or Path(tempfile.gettempdir())) / f"{FOLDER_NAME}-{os.getuid()}"
    folder.mkdir(mode=0o700, exist_ok=True)
    info = folder.lstat()
    if stat.S_ISDIR(info.st_mode) and info.st_uid == os.getuid() and info.st_mode & 0o077:
        folder.chmod(0o700)
        info = folder.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise FleetError("output_folder_unsafe", f"{folder} is not a private folder of this user", subject=str(folder))
    return folder


def days_to_keep(environ: Mapping[str, str] | None = None, notes: list[dict] | None = None) -> int:
    """Return the days to keep saved files: `AGENT_TOOL_OUTPUT_DAYS` when it is a whole number of 1 or more.

    Any other value is ignored, the default is used, and a `source_ignored` note is added to `notes`.
    """
    text = (os.environ if environ is None else environ).get(DAYS_VARIABLE, "").strip()
    if text.isdigit() and int(text) >= 1:
        return int(text)
    if text and notes is not None:
        notes.append({"code": "source_ignored", "switch": DAYS_VARIABLE, "from": text, "to": KEEP_DAYS})
    return KEEP_DAYS


def prune(folder: Path, now: float, keep_days: int = KEEP_DAYS) -> int:
    """Delete the saved files in folder last changed more than `keep_days` ago; return how many."""
    cutoff = now - keep_days * 86400
    removed = 0
    for path in folder.iterdir():
        if path.is_file() and not path.is_symlink() and path.stat().st_mtime < cutoff:
            path.unlink()
            removed += 1
    return removed


class _Saved:
    """The set of file stems already saved in a folder, for `time_forms.unique_compact`."""

    def __init__(self, folder: Path, name: str) -> None:
        self.folder = folder
        self.name = name

    def __contains__(self, stamp: object) -> bool:
        return (self.folder / f"{stamp}-{self.name}.yaml").exists()


def save(text: str, *, base: Path | None = None, moment: datetime | None = None, name: str = "output") -> dict:
    """Save text in the private folder after pruning old files; return the saved-output record fields.

    The result is `{path, lines}`, and `notes` when the keep-days variable was invalid.
    """
    notes: list[dict] = []
    folder = private_folder(base)
    prune(folder, time.time(), days_to_keep(notes=notes))
    stamp = time_forms.unique_compact(moment or time_forms.now_datetime(), _Saved(folder, name))
    path = folder / f"{stamp}-{name}.yaml"
    with open(path, "x", encoding="utf-8") as handle:
        handle.write(text)
    saved = {"path": str(path), "lines": text.count("\n")}
    return {**saved, "notes": notes} if notes else saved
