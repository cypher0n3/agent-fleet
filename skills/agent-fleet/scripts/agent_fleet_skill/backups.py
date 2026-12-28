"""Backups of a file a tool is about to change: `<name>.bak-<timestamp>-<tag>` beside it, the last `keep` kept.

Satisfies docs/specs/agent-fleet.md#fleet-monitor-daemon (every edit of the hang watch list copies the old file
first and keeps only the last `backups.keep` backups, 10 by default).
"""

from __future__ import annotations

import shutil
from datetime import datetime
from pathlib import Path

from agent_fleet_lib import time_forms


def make(file: Path, tag: str, moment: datetime, keep: int) -> Path | None:
    """Copy `file` to a backup named by `moment` and `tag`, drop the older backups past `keep`; None when no file."""
    if not file.is_file():
        return None
    stamp = time_forms.compact_local(moment)
    target = file.with_name(f"{file.name}.bak-{stamp}-{tag}")
    number = 1
    while target.exists():
        number += 1
        target = file.with_name(f"{file.name}.bak-{stamp}-{number}-{tag}")
    shutil.copy2(file, target)
    old = sorted(file.parent.glob(f"{file.name}.bak-*"))
    for stale in old[:max(0, len(old) - keep)]:
        stale.unlink()
    return target
