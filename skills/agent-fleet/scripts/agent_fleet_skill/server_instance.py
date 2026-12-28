"""The herdr server instance: the process id of the process listening on herdr's socket, joined with its start time.

Satisfies docs/specs/agent-fleet.md#captain-lookup-order (the server instance is `<pid>:<start time>`; herdr 0.9.5
reports neither itself, so the daemon reads them from the operating system, on Linux the socket owner and
`/proc/<pid>/stat`). Where the operating system cannot say, the answer is None and a seat anchor is never trusted.
"""

from __future__ import annotations

import os
from pathlib import Path

LISTENING = 0x10000
PROC = Path("/proc")


def _listening_inodes(proc: Path, socket: str) -> set[str]:
    inodes = set()
    for line in (proc / "net" / "unix").read_text(encoding="utf-8", errors="replace").splitlines()[1:]:
        parts = line.split(None, 7)
        if len(parts) == 8 and parts[7] == socket and int(parts[3], 16) & LISTENING:
            inodes.add(parts[6])
    return inodes


def _owner(proc: Path, inodes: set[str]) -> int | None:
    wanted = {f"socket:[{inode}]" for inode in inodes}
    owners = []
    for folder in proc.glob("[0-9]*/fd"):
        try:
            if any(os.readlink(link) in wanted for link in folder.iterdir()):
                owners.append(int(folder.parent.name))
        except OSError:
            continue
    return min(owners) if owners else None


def _started(proc: Path, pid: int) -> str:
    stat = (proc / str(pid) / "stat").read_text(encoding="utf-8", errors="replace")
    return stat.rpartition(")")[2].split()[19]


def of_socket(socket: str, proc: Path = PROC) -> str | None:
    """Return `<pid>:<start time>` of the process listening on the Unix socket at `socket`, or None."""
    try:
        pid = _owner(proc, _listening_inodes(proc, socket))
        return None if pid is None else f"{pid}:{_started(proc, pid)}"
    except (OSError, ValueError, IndexError):
        return None
