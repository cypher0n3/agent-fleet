"""Keep a copy of a stored file that a repair is about to change, in the user's own temporary folder.

Satisfies R-FLEET-094 to R-FLEET-096 and owner ruling OQ-05 (a repair is reported, and the original is not lost).
The copy goes to `${TMPDIR:-/tmp}/agent-tool-repair/<tool>/<compact local time>-<file name>`, never beside the
file, and the note `saved_original` says where.
"""

from __future__ import annotations

import os
import shutil
import tempfile
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from .errors import remedy
from .records import note

FOLDER = "agent-tool-repair"


@dataclass(frozen=True)
class RepairCopy:
    """Where a repaired file's original goes: the tool's folder name, the environment to read `TMPDIR` from, and the
    time that names the copy; the last two default to the process environment and the local time now."""

    tool: str
    env: Mapping[str, str] | None = None
    moment: datetime | None = None


def save_original(path: Path, copying: RepairCopy) -> dict:
    """Copy `path`, unchanged, to the repair folder of the tool and return the `saved_original` note.

    A copy that would take an existing name gets a number after it.
    """
    environment = os.environ if copying.env is None else copying.env
    stamp = (copying.moment or datetime.now().astimezone()).strftime("%Y%m%dT%H%M%S%z")
    folder = Path(environment.get("TMPDIR") or tempfile.gettempdir()) / FOLDER / copying.tool
    for made in (folder.parent, folder):
        made.mkdir(mode=0o700, parents=True, exist_ok=True)
    name, number = f"{stamp}-{path.name}", 0
    copy = folder / name
    while copy.exists():
        number += 1
        copy = folder / f"{name}-{number}"
    copy.touch(mode=0o600)
    shutil.copyfile(path, copy)
    return {**note("saved_original", file=str(copy)), "remedies": [
        remedy("move the copy to a permanent place, since the temporary folder may be cleared")]}
